"""Cancellation dialog on the explicitly identified CRM order."""

import re
from browser_manager import value

OPEN = "//button[normalize-space(.)='Cancel'] | //a[normalize-space(.)='Cancel']"
FIELD = "#reason"
CONFIRM = "//button[normalize-space(.)='Cancel Order']"


def fill(w, p):
    w.step(5, "Reason", p["reason"], lambda: w.browser.fill(FIELD, p["reason"]))


def verify(b, p):
    return b.verify(lambda: value(b.one(FIELD)), p["reason"])


def receipt(alerts, ord):
    # Only accept an explicit cancellation receipt for this order.
    return any(
        re.fullmatch(
            r"(?:Order )?"
            + re.escape(ord)
            + r" (?:was |has been )?(?:successfully )?cancell?ed(?: successfully)?[.!]?",
            msg.strip(),
            re.I,
        )
        for msg in alerts
    )
