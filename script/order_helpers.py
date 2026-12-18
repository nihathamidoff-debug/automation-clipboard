"""Order actions always use the confirmed snapshot and their own tab."""

from appointment import Problem
from browser_manager import CRM
from script import observe, notices, rejection


def check_order(b, ord):
    if b.driver.current_url.split("?")[0].rstrip("/") != CRM + "/orders/" + ord:
        raise Problem("WRONG_ORDER", "Could not verify the exact order page.", category="CONTEXT")
    return ord


def open_dialog(b, ord, module):
    check_order(b, ord)
    if not b.visible(module.FIELD):
        b.one(module.OPEN).click()
    b.one(module.FIELD)
    return "Dialog open"


def run(w, p, op):
    import cancel, reschedule

    module = cancel if op == "cancel" else reschedule
    b = w.browser
    ord = p["ord"]
    url = CRM + "/orders/" + ord
    w.step(2, "Open " + ord, url, lambda: b.open(url))
    w.step(3, "Check order", ord, lambda: check_order(b, ord))
    w.step(4, "Open " + op, "Dialog open", lambda: open_dialog(b, ord, module))
    module.fill(w, p)

    def submit():
        check_order(b, ord)
        module.verify(b, p)
        button = b.one(module.CONFIRM)
        observe(b)
        w.intent(op)
        button.click()

        def receipt():
            check_order(b, ord)
            alerts = notices(b)
            for msg in alerts:
                err = rejection(msg)
                if err:
                    raise err
            return not b.visible(module.FIELD) and module.receipt(alerts, ord)

        b.wait(receipt, 15)
        if op == "reschedule":
            b.open(url)
            open_dialog(b, ord, module)
            module.verify(b, p)
        w.confirm(op, ord)
        return ord

    w.step(7, "Confirm and verify " + op, ord, submit, 1)
