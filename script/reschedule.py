"""Exact scheduling controls, reused to read the saved order after reload."""

from browser_manager import value, same_time
from script import same_date, fill_date

OPEN = "//button[normalize-space(.)='Reschedule'] | //a[normalize-space(.)='Reschedule']"
FIELD = "#reschedule-date"
CONFIRM = "//button[normalize-space(.)='Confirm Reschedule']"
TIMES = (("#reschedule-start", "startTime"), ("#reschedule-end", "endTime"))


def select_time_element(b, sel, target):
    el = b.one(sel)
    if el.tag_name == "input" and not el.get_attribute("readonly"):
        if el.get_attribute("type") == "time":
            from datetime import datetime

            target = datetime.strptime(target, "%I:%M %p").strftime("%H:%M")
        return b.fill(sel, target, same_time)
    return b.choose(sel, target, same_time)


def fill(w, p):
    b = w.browser
    w.step(5, "New date", p["day"], lambda: fill_date(b, FIELD, p["day"]))
    for sel, key in TIMES:
        w.step(5, key, p[key], lambda: select_time_element(b, sel, p[key]))


def verify(b, p):
    b.verify(lambda: value(b.one(FIELD)), p["day"], same_date)
    for sel, key in TIMES:
        b.verify(lambda: value(b.one(sel)), p[key], same_time)


def receipt(alerts, ord):
    # Dialog closure permits a fresh read. Only the persisted read-back confirms.
    return True
