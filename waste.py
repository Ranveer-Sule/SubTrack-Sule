import calendar
from datetime import date, timedelta

# Thresholds from the decision tree.
USAGE_CHECK_DAYS = 14
UNUSED_DAYS = 60
LOW_USE_DAYS = 30
TRIAL_WARNING_DAYS = 7
HIGH_COST_PER_USE = 15.0
RENEWAL_WINDOW_DAYS = 30

CYCLE_TO_MONTHLY = {"weekly": 52 / 12, "monthly": 1, "quarterly": 1 / 3, "annually": 1 / 12}
CYCLE_MONTHS = {"monthly": 1, "quarterly": 3, "annually": 12}


def monthly_cost(subscription):
    return subscription["cost"] * CYCLE_TO_MONTHLY.get(subscription["billingCycle"], 1)


def parse_date(text):
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def money(amount):
    return "$" + format(amount, ".2f")


def add_months(start, months):
    month = start.month - 1 + months
    year = start.year + month // 12
    month = month % 12 + 1
    # Clamp the day so adding a month to the 31st does not fall off the end.
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def next_renewal(subscription, today):
    start = parse_date(subscription["startDate"])
    if start is None:
        return None

    cycle = subscription["billingCycle"]
    if cycle == "weekly":
        renewal = start
        while renewal < today:
            renewal = renewal + timedelta(days=7)
        return renewal

    # Counted from the start date each time, so a subscription that starts on
    # the 31st goes back to the 31st after a short month.
    months = CYCLE_MONTHS.get(cycle, 1)
    renewal = start
    steps = 0
    while renewal < today and steps < 1000:
        steps += 1
        renewal = add_months(start, months * steps)
    return renewal


def make_flag(subscription, flag_type, reason, saving):
    return {"subID": subscription["subID"], "type": flag_type,
            "reason": reason, "estimatedSaving": round(saving, 2)}


# Subscriptions the user has not been asked about for a fortnight.
def due_for_check(subscriptions, today):
    due = []
    for subscription in subscriptions:
        if subscription["status"] == "cancelled":
            continue
        checked = parse_date(subscription["lastChecked"])
        if checked is None or (today - checked).days >= USAGE_CHECK_DAYS:
            due.append(subscription)
    return due


# Branch 1: paying for something that has not been opened in a long time.
def unused_flag(subscription, today):
    last_used = parse_date(subscription["lastUsed"])
    never_used = last_used is None

    if never_used:
        # Never once marked as used. Only judge it if the user has actually
        # been asked, and measure from when the subscription started.
        if subscription["lastChecked"] is None:
            return None
        last_used = parse_date(subscription["startDate"])
        if last_used is None:
            return None

    days = (today - last_used).days
    if days < UNUSED_DAYS:
        return None

    if never_used:
        reason = ("You have never marked " + subscription["name"] + " as used, and"
                  " you have been paying " + money(monthly_cost(subscription))
                  + " a month for it since " + subscription["startDate"] + ".")
    else:
        reason = ("You have not used " + subscription["name"] + " for " + str(days)
                  + " days, but you are still paying "
                  + money(monthly_cost(subscription)) + " a month for it.")
    return make_flag(subscription, "unused", reason, monthly_cost(subscription))


# Branch 2: the price has gone up since it was last confirmed.
def price_rise_flag(subscription, today):
    previous = subscription["previousCost"]
    if previous is None or previous <= 0 or subscription["cost"] <= previous:
        return None

    rise = subscription["cost"] - previous
    monthly_rise = rise * CYCLE_TO_MONTHLY.get(subscription["billingCycle"], 1)
    percent = round(rise / previous * 100)
    reason = (subscription["name"] + " went up from " + money(previous) + " to "
              + money(subscription["cost"]) + ", a rise of " + str(percent)
              + "%. You are paying " + money(monthly_rise) + " a month more than before.")
    return make_flag(subscription, "price rise", reason, monthly_rise)


# Branch 3: a free trial is about to turn into a paid subscription.
def trial_flag(subscription, today):
    if subscription["status"] != "trial":
        return None

    renewal = next_renewal(subscription, today)
    if renewal is None:
        return None

    days = (renewal - today).days
    if days < 0 or days > TRIAL_WARNING_DAYS:
        return None

    if days == 0:
        when = "today"
    elif days == 1:
        when = "tomorrow"
    else:
        when = "in " + str(days) + " days"
    reason = ("Your free trial of " + subscription["name"] + " ends " + when
              + ", after which you will be charged " + money(subscription["cost"])
              + " " + subscription["billingCycle"] + ".")
    return make_flag(subscription, "trial ending", reason, monthly_cost(subscription))


# Branch 4: used so rarely that each use is expensive.
def cost_per_use_flag(subscription, today):
    last_used = parse_date(subscription["lastUsed"])
    if last_used is None:
        return None

    days = (today - last_used).days
    # 60 days or more is already reported as unused, so don't repeat it.
    if days < LOW_USE_DAYS or days >= UNUSED_DAYS:
        return None

    cost_since = monthly_cost(subscription) * days / 30.4
    if cost_since < HIGH_COST_PER_USE:
        return None

    reason = ("You have used " + subscription["name"] + " once in the last "
              + str(days) + " days, so that one use has cost you about "
              + money(cost_since) + ".")
    return make_flag(subscription, "high cost per use", reason,
                     monthly_cost(subscription))


# Branch 5: more than one subscription doing the same job.
def duplicate_flags(subscriptions):
    by_category = {}
    for subscription in subscriptions:
        category = subscription["category"]
        if category not in by_category:
            by_category[category] = []
        by_category[category].append(subscription)

    flags = []
    for category in by_category:
        group = by_category[category]
        if len(group) < 2:
            continue
        names = ", ".join(item["name"] for item in group)
        for subscription in group:
            reason = ("You pay for " + str(len(group)) + " " + category
                      + " subscriptions (" + names + "). Cancelling "
                      + subscription["name"] + " would save "
                      + money(monthly_cost(subscription)) + " a month.")
            flags.append(make_flag(subscription, "duplicate", reason,
                                   monthly_cost(subscription)))
    return flags


def generate_flags(subscriptions, today):
    active = []
    for subscription in subscriptions:
        if subscription["status"] != "cancelled":
            active.append(subscription)

    flags = []
    for subscription in active:
        for flag in [unused_flag(subscription, today),
                     price_rise_flag(subscription, today),
                     trial_flag(subscription, today),
                     cost_per_use_flag(subscription, today)]:
            if flag is not None:
                flags.append(flag)

    flags.extend(duplicate_flags(active))
    flags.sort(key=lambda flag: flag["estimatedSaving"], reverse=True)
    return flags


def upcoming_renewals(subscriptions, today):
    upcoming = []
    for subscription in subscriptions:
        if subscription["status"] == "cancelled":
            continue
        renewal = next_renewal(subscription, today)
        if renewal is None:
            continue
        days = (renewal - today).days
        if days < 0 or days > RENEWAL_WINDOW_DAYS:
            continue
        upcoming.append({"name": subscription["name"],
                         "cost": subscription["cost"],
                         "renewalDate": renewal.isoformat(),
                         "days": days})

    upcoming.sort(key=lambda renewal: renewal["days"])
    return upcoming
