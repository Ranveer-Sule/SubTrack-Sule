import calendar
from datetime import date, timedelta

CYCLE_TO_MONTHLY = {"weekly": 52 / 12, "monthly": 1, "quarterly": 1 / 3, "annually": 1 / 12}
CYCLE_MONTHS = {"monthly": 1, "quarterly": 3, "annually": 12}

USAGE_CHECK_DAYS = 14

# Counting has to run this long before a cost per use figure means anything.
MIN_COUNT_DAYS = 30


def parse_date(text):
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def add_months(start, months):
    year = start.year
    month = start.month + months
    while month > 12:
        month = month - 12
        year = year + 1

    # Move the day back if that month is too short, e.g. the 31st in February.
    last_day = calendar.monthrange(year, month)[1]
    day = start.day
    if day > last_day:
        day = last_day
    return date(year, month, day)


# One subscription belonging to a user, built from a row of the subscriptions table.
class Subscription:
    def __init__(self, row):
        self.subID = row["subID"]
        self.name = row["name"]
        self.cost = row["cost"]
        self.billingCycle = row["billingCycle"]
        self.category = row["category"]
        self.startDate = row["startDate"]
        self.status = row["status"]
        self.lastUsed = row["lastUsed"]
        self.previousCost = row["previousCost"]
        self.priceLastChanged = row["priceLastChanged"]
        self.lastPriceConfirmed = row["lastPriceConfirmed"]
        self.renewalDate = row["renewalDate"]
        self.lastChecked = row["lastChecked"]
        self.usageCount = row["usageCount"]
        self.usageCountSince = row["usageCountSince"]
        self.trialEndDate = row["trialEndDate"]

    # Every cycle converted to a monthly figure so costs can be compared fairly.
    def monthly_cost(self):
        return self.cost * CYCLE_TO_MONTHLY.get(self.billingCycle, 1)

    def next_renewal(self, today):
        start = parse_date(self.startDate)
        if start is None:
            return None

        if self.billingCycle == "weekly":
            renewal = start
            while renewal < today:
                renewal = renewal + timedelta(days=7)
            return renewal

        # Counted from the start date each time, so a subscription that starts on the 31st goes back to the 31st after a short month.
        months = CYCLE_MONTHS.get(self.billingCycle, 1)
        renewal = start
        steps = 0
        while renewal < today and steps < 1000:
            steps = steps + 1
            renewal = add_months(start, months * steps)
        return renewal

    def days_since_used(self, today):
        last_used = parse_date(self.lastUsed)
        if last_used is None:
            return None
        return (today - last_used).days

    # When the free period runs out. Older trials saved before this field existed fall back to the old guess of one billing cycle after the start date.
    def trial_ends(self, today):
        ends = parse_date(self.trialEndDate)
        if ends is not None:
            return ends
        return self.next_renewal(today)

    # What each recorded use has actually cost. Returns None while there is not enough real data to divide by, so the figure is never guessed.
    def cost_per_use(self, today):
        if not self.usageCount or self.usageCount < 1:
            return None

        started = parse_date(self.usageCountSince)
        if started is None:
            return None

        days = (today - started).days
        if days < MIN_COUNT_DAYS:
            return None

        paid = self.monthly_cost() * days / 30.4
        return paid / self.usageCount

    def is_due_for_check(self, today):
        if self.status == "cancelled":
            return False
        checked = parse_date(self.lastChecked)
        if checked is None:
            return True
        return (today - checked).days >= USAGE_CHECK_DAYS

    def record_usage(self, used_on):
        self.lastUsed = used_on
        self.lastChecked = used_on


# One warning about one subscription, matching the wasteFlags table.
class WasteFlag:
    def __init__(self, sub_id, flag_type, reason, saving, name=None, flag_id=None):
        self.flagID = flag_id
        self.subID = sub_id
        self.type = flag_type
        self.reason = reason
        self.estimatedSaving = round(saving, 2)
        self.name = name
