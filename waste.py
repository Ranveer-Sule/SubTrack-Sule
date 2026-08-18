from models import WasteFlag, parse_date, CYCLE_TO_MONTHLY

# Thresholds from the decision tree.
UNUSED_DAYS = 60
TRIAL_WARNING_DAYS = 7
REMINDER_DAYS = 7
HIGH_COST_PER_USE = 15.0
RENEWAL_WINDOW_DAYS = 30


def money(amount):
    return "$" + format(amount, ".2f")


def days_word(days):
    if days == 0:
        return "today"
    if days == 1:
        return "tomorrow"
    return "in " + str(days) + " days"


# Subscriptions the user has not been asked about for a fortnight.
def due_for_check(subscriptions, today):
    due = []
    for subscription in subscriptions:
        if subscription.is_due_for_check(today):
            due.append(subscription)
    return due


# Branch 1: paying for something that has not been opened in a long time.
def unused_flag(subscription, today):
    days = subscription.days_since_used(today)
    never_used = days is None

    if never_used:
        # Never once marked as used. Only judge it if the user has actually been asked, and measure from when the subscription started.
        if subscription.lastChecked is None:
            return None
        started = parse_date(subscription.startDate)
        if started is None:
            return None
        days = (today - started).days

    if days < UNUSED_DAYS:
        return None

    if never_used:
        reason = ("You have never marked " + subscription.name + " as used, and"
                  " you have been paying " + money(subscription.monthly_cost())
                  + " a month for it since " + subscription.startDate + ".")
    else:
        reason = ("You have not used " + subscription.name + " for " + str(days)
                  + " days, but you are still paying "
                  + money(subscription.monthly_cost()) + " a month for it.")
    return WasteFlag(subscription.subID, "unused", reason,
                     subscription.monthly_cost())


# Branch 2: the price has gone up since it was last confirmed.
def price_rise_flag(subscription, today):
    previous = subscription.previousCost
    if previous is None or previous <= 0 or subscription.cost <= previous:
        return None

    # Stop reporting a rise the user has already seen and accepted.
    confirmed = parse_date(subscription.lastPriceConfirmed)
    changed = parse_date(subscription.priceLastChanged)
    if confirmed is not None and (changed is None or confirmed >= changed):
        return None

    rise = subscription.cost - previous
    monthly_rise = rise * CYCLE_TO_MONTHLY.get(subscription.billingCycle, 1)
    percent = round(rise / previous * 100)
    reason = (subscription.name + " went up from " + money(previous) + " to "
              + money(subscription.cost) + ", a rise of " + str(percent)
              + "%. You are paying " + money(monthly_rise) + " a month more than before.")
    return WasteFlag(subscription.subID, "price rise", reason, monthly_rise)


# Branch 3: a free trial is about to turn into a paid subscription.
def trial_flag(subscription, today):
    if subscription.status != "trial":
        return None

    ends = subscription.trial_ends(today)
    if ends is None:
        return None

    days = (ends - today).days
    if days < 0 or days > TRIAL_WARNING_DAYS:
        return None

    reason = ("Your free trial of " + subscription.name + " ends " + days_word(days)
              + ", after which you will be charged " + money(subscription.cost)
              + " " + subscription.billingCycle + ".")
    return WasteFlag(subscription.subID, "trial ending", reason,
                     subscription.monthly_cost())


# Branch 4: used so rarely that each use is expensive.
def cost_per_use_flag(subscription, today):
    each = subscription.cost_per_use(today)
    if each is None or each < HIGH_COST_PER_USE:
        return None

    times = subscription.usageCount
    paid = each * times
    reason = ("You have used " + subscription.name + " " + str(times) + " time"
              + ("" if times == 1 else "s") + " since " + subscription.usageCountSince
              + ", and paid about " + money(paid) + " in that time, which is "
              + money(each) + " each time.")
    return WasteFlag(subscription.subID, "high cost per use", reason,
                     subscription.monthly_cost())


# Branch 5: more than one subscription doing the same job.
def duplicate_flags(subscriptions):
    by_category = {}
    for subscription in subscriptions:
        category = subscription.category
        if category not in by_category:
            by_category[category] = []
        by_category[category].append(subscription)

    flags = []
    for category in by_category:
        group = by_category[category]
        if len(group) < 2:
            continue

        names = []
        for item in group:
            names.append(item.name)
        name_list = ", ".join(names)

        for subscription in group:
            reason = ("You pay for " + str(len(group)) + " " + category
                      + " subscriptions (" + name_list + "). Cancelling "
                      + subscription.name + " would save "
                      + money(subscription.monthly_cost()) + " a month.")
            flags.append(WasteFlag(subscription.subID, "duplicate", reason,
                                   subscription.monthly_cost()))
    return flags


def flag_saving(flag):
    return flag.estimatedSaving


def generate_flags(subscriptions, today):
    active = []
    for subscription in subscriptions:
        if subscription.status != "cancelled":
            active.append(subscription)

    flags = []
    for subscription in active:
        flag = unused_flag(subscription, today)
        if flag is not None:
            flags.append(flag)

        flag = price_rise_flag(subscription, today)
        if flag is not None:
            flags.append(flag)

        flag = trial_flag(subscription, today)
        if flag is not None:
            flags.append(flag)

        flag = cost_per_use_flag(subscription, today)
        if flag is not None:
            flags.append(flag)

    for flag in duplicate_flags(active):
        flags.append(flag)

    flags.sort(key=flag_saving, reverse=True)
    return flags


# Each reminder carries a key that identifies the exact thing being reminded about, so dismissing one stops it coming back on the next dashboard load.
def generate_reminders(subscriptions, flags, today):
    reminders = []
    for subscription in subscriptions:
        if subscription.status == "cancelled":
            continue

        # A trial is dated by when the free period ends, everything else by its next charge.
        if subscription.status == "trial":
            renewal = subscription.trial_ends(today)
        else:
            renewal = subscription.next_renewal(today)
        if renewal is None:
            continue
        days = (renewal - today).days
        if days < 0 or days > REMINDER_DAYS:
            continue

        when = days_word(days)
        if subscription.status == "trial":
            message = (subscription.name + " stops being a free trial " + when
                       + " on " + renewal.isoformat() + " and will start charging "
                       + money(subscription.cost) + " "
                       + subscription.billingCycle + ".")
            reminders.append({"reminderKey": "trial-" + str(subscription.subID)
                              + "-" + renewal.isoformat(),
                              "type": "trial ending", "message": message,
                              "subID": subscription.subID})
        else:
            message = (subscription.name + " renews " + when + " on "
                       + renewal.isoformat() + " for "
                       + money(subscription.cost) + ".")
            reminders.append({"reminderKey": "renewal-" + str(subscription.subID)
                              + "-" + renewal.isoformat(),
                              "type": "renewal", "message": message,
                              "subID": subscription.subID})

    for flag in flags:
        # A trial ending already has its own reminder above, so don't say it twice.
        if flag.type == "trial ending":
            continue
        reminders.append({"reminderKey": "flag-" + str(flag.subID) + "-" + flag.type,
                          "type": flag.type, "message": flag.reason,
                          "subID": flag.subID})
    return reminders


def renewal_days(renewal):
    return renewal["days"]


def upcoming_renewals(subscriptions, today):
    upcoming = []
    for subscription in subscriptions:
        if subscription.status == "cancelled":
            continue
        renewal = subscription.next_renewal(today)
        if renewal is None:
            continue
        days = (renewal - today).days
        if days < 0 or days > RENEWAL_WINDOW_DAYS:
            continue
        upcoming.append({"name": subscription.name,
                         "cost": subscription.cost,
                         "renewalDate": renewal.isoformat(),
                         "days": days})

    upcoming.sort(key=renewal_days)
    return upcoming
