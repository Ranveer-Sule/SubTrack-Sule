import csv
import io
from datetime import datetime

# Date styles different banks use in their CSV exports.
DATE_FORMATS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y",
                "%d-%m-%Y", "%m/%d/%Y", "%d %b %Y", "%d %B %Y"]

# Words banks add around the real merchant name, removed before matching.
NOISE_WORDS = ["CARD", "PAYMENT", "PAYMENTS", "PURCHASE", "DIRECT", "DEBIT",
               "POS", "VISA", "MASTERCARD", "EFTPOS", "TRANSACTION", "RECURRING",
               "SUBSCRIPTION", "MONTHLY", "AUS", "AUD", "USD", "COM", "AU", "US",
               "PTY", "LTD", "LIMITED", "INC", "HTTP", "HTTPS", "WWW", "PAYPAL",
               "SQ", "SP", "TO", "FROM", "THE"]

# Typical days between charges, and how far a real charge may drift from that.
CYCLE_DAYS = {"weekly": 7, "monthly": 30.4, "quarterly": 91.3, "annually": 365}
CYCLE_TOLERANCE = {"weekly": 3, "monthly": 7, "quarterly": 20, "annually": 45}


def parse_date(text):
    text = text.strip()
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            continue
    return None


def parse_amount(text):
    text = text.strip().replace("$", "").replace(",", "")
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    try:
        return float(text)
    except ValueError:
        return None


def clean_words(description):
    text = description.upper()
    for character in "*-_./\\#,+:;'\"()":
        text = text.replace(character, " ")

    words = []
    for word in text.split():
        clean = ""
        for character in word:
            if character.isalnum():
                clean += character
        if not clean or clean.isdigit() or clean in NOISE_WORDS:
            continue
        words.append(clean)
    return words


# One line of the bank statement. Never saved - it only exists while the file is being read.
class Transaction:
    def __init__(self, date, description, amount):
        self.date = date
        self.description = description
        self.amount = amount
        self.normalisedMerchant = ""
        self.normalise()

    # Strips the bank's wording so "NETFLIX.COM" and "CARD PAYMENT NETFLIX" match.
    def normalise(self):
        self.normalisedMerchant = "".join(clean_words(self.description))
        return self.normalisedMerchant


def display_name(description):
    words = []
    for word in clean_words(description):
        words.append(word.title())
    return " ".join(words)


def find_columns(headers):
    date_col = None
    desc_col = None
    amount_col = None
    for header in headers:
        low = header.lower()
        if "date" in low:
            # Prefer the date the payment cleared if the file has both.
            if date_col is None or "completed" in low:
                date_col = header
        if desc_col is None:
            if ("description" in low or "details" in low or "merchant" in low
                    or "narrative" in low or "reference" in low):
                desc_col = header
        if amount_col is None and "amount" in low and "fee" not in low:
            amount_col = header
    if amount_col is None:
        for header in headers:
            if "debit" in header.lower():
                amount_col = header
    return date_col, desc_col, amount_col


def read_transactions(file_text):
    reader = csv.DictReader(io.StringIO(file_text))
    if not reader.fieldnames:
        return [], "That file has no column headings."

    date_col, desc_col, amount_col = find_columns(reader.fieldnames)
    if date_col is None or desc_col is None or amount_col is None:
        return [], "The file needs a date, a description and an amount column."

    transactions = []
    for row in reader:
        date = parse_date(row.get(date_col) or "")
        amount = parse_amount(row.get(amount_col) or "")
        description = (row.get(desc_col) or "").strip()
        if date is None or amount is None or not description:
            continue
        transactions.append(Transaction(date, description, amount))
    return transactions, None


def spending_only(transactions):
    # Some banks write spending as a negative amount, others use a debit column.
    has_negative = False
    for transaction in transactions:
        if transaction.amount < 0:
            has_negative = True

    spending = []
    for transaction in transactions:
        if has_negative and transaction.amount < 0:
            spending.append(Transaction(transaction.date, transaction.description,
                                        -transaction.amount))
        elif not has_negative and transaction.amount > 0:
            spending.append(transaction)
    return spending


def match_merchant(key, merchants):
    for merchant in merchants:
        if merchant["merchantKey"] in key:
            return merchant
    return None


def amounts_similar(amounts):
    lowest = min(amounts)
    highest = max(amounts)
    if lowest <= 0:
        return False
    # Allow a small drift for exchange rates and modest price rises.
    allowed = lowest * 0.15
    if allowed < 2.0:
        allowed = 2.0
    return (highest - lowest) <= allowed


def cycle_from_gap(days):
    for cycle in CYCLE_DAYS:
        if abs(days - CYCLE_DAYS[cycle]) <= CYCLE_TOLERANCE[cycle]:
            return cycle
    return None


def group_transactions(transactions, merchants):
    groups = {}
    for transaction in transactions:
        key = transaction.normalisedMerchant
        if not key:
            continue

        label = display_name(transaction.description)
        merchant = match_merchant(key, merchants)
        if merchant:
            key = merchant["merchantKey"]
            label = merchant["serviceName"]

        if key not in groups:
            groups[key] = {"label": label, "merchant": merchant, "charges": []}
        groups[key]["charges"].append(transaction)
    return groups


# Looks back for the last charge at a different amount, so a price rise already visible in the statement is kept instead of thrown away.
def find_price_change(charges):
    latest = charges[-1].amount
    index = len(charges) - 1
    while index >= 0:
        if abs(charges[index].amount - latest) > 0.005:
            old_cost = charges[index].amount
            changed_on = charges[index + 1].date.isoformat()
            return old_cost, changed_on
        index = index - 1
    return None, None


def charge_date(charge):
    return charge.date


def candidate_name(candidate):
    return candidate["name"]


def detect_recurring(transactions, merchants):
    groups = group_transactions(transactions, merchants)

    candidates = []
    for key in groups:
        group = groups[key]
        charges = sorted(group["charges"], key=charge_date)

        # A subscription needs at least two charges of a similar amount.
        if len(charges) < 2:
            continue

        amounts = []
        for charge in charges:
            amounts.append(charge.amount)
        if not amounts_similar(amounts):
            continue

        gaps = []
        for i in range(1, len(charges)):
            gaps.append((charges[i].date - charges[i - 1].date).days)
        average_gap = sum(gaps) / len(gaps)

        cycle = cycle_from_gap(average_gap)
        if cycle is None:
            continue

        # Irregular gaps mean repeat shopping at one place, not a subscription.
        regular = True
        for gap in gaps:
            if abs(gap - average_gap) > CYCLE_TOLERANCE[cycle]:
                regular = False
        if not regular:
            continue

        category = "Uncategorised"
        if group["merchant"]:
            category = group["merchant"]["category"]

        previous_cost, price_changed = find_price_change(charges)
        if previous_cost is not None:
            previous_cost = round(previous_cost, 2)

        candidates.append({
            "name": group["label"],
            "cost": round(charges[-1].amount, 2),
            "cycle": cycle,
            "category": category,
            "start_date": charges[0].date.isoformat(),
            "last_date": charges[-1].date.isoformat(),
            "times_seen": len(charges),
            "known": group["merchant"] is not None,
            "previous_cost": previous_cost,
            "price_changed": price_changed,
        })

    candidates.sort(key=candidate_name)
    return candidates
