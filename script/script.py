"""Verified CRM and Slack flows. Run only via worker.py with a durable job."""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.keys import Keys

from appointment import Problem, digits, get_appliance_service, detect_brand, TECH_TO_SLACK_URL
from browser_manager import CRM, SLACK, value, write, norm, equal, same_time

NEW = CRM + "/orders/new"
CUSTOMER = "//*[contains(text(),'Create New Customer')]"
ADDRESS = "//input[@placeholder='Search for an address...']"
SWITCH = "//button[@role='switch' and contains(@aria-label,'Toggle automatic review')]"
TAG = "//input[contains(@placeholder,'Add tag')]"
NEXT = "//button[normalize-space(.)='Next']"
RESIDENTIAL = ("Residential", "Residential Services", "Residentails Services")
TYPE = "//*[contains(@placeholder,'Select service type')] | //button[contains(.,'Select service type') or normalize-space(.)='Residential' or normalize-space(.)='Residential Services' or normalize-space(.)='Residentails Services']"
SERVICE = "//*[@placeholder='Select service'] | //button[normalize-space(.)='Select service' or contains(.,'Diagnose and Repair - ')]"
BRAND = "//label[text()='Brand']/following-sibling::button[@role='combobox']"
PRICE = "//label[contains(.,'Item Price ($)')]/following::input[1]"
TECH = "//label[contains(text(),'Tech')]/following::button[@role='combobox'][1] | //button[@role='combobox' and contains(@aria-label,'Tech')]"
SEARCH = 'input[placeholder="Search technicians..."]'
CREATE = "//button[normalize-space(.)='Create Order']"
TECH_NAMES = {
    "Gudrat": ("George", "George Muradi"),
    "Emin": ("Emin", "Emin Mammad"),
    "Edem": ("Edem Sary",),
    "Edem Sary": ("Edem Sary",),
    "Sharif": ("Sharif", "Sharif Aa"),
    "Fuad": ("Frank",),
}


def same_date(a, b):
    try:
        return (
            datetime.strptime(a, "%Y-%m-%d" if "-" in a else "%m/%d/%Y").date()
            == datetime.strptime(b, "%m/%d/%Y").date()
        )
    except ValueError:
        return False


def same_price(a, b):
    try:
        return Decimal(a.replace("$", "").replace(",", "")) == Decimal(b)
    except InvalidOperation:
        return False


def same_phone(a, b):
    return digits(a) == digits(b)


def same_address(a, b):
    def clean(t):
        t = re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()
        return re.sub(
            r"\b(street|road|avenue|drive|lane|boulevard|court|apartment|parkway|highway)\b",
            lambda m: dict(
                street="st",
                road="rd",
                avenue="ave",
                drive="dr",
                lane="ln",
                boulevard="blvd",
                court="ct",
                apartment="apt",
                parkway="pkwy",
                highway="hwy",
            )[m[1]],
            t,
        ).removesuffix(" usa")

    return bool(a) and clean(a) == clean(b)


def fill_date(b, sel, date):
    if b.one(sel).get_attribute("type") == "date":
        iso = datetime.strptime(date, "%m/%d/%Y").date().isoformat()
        b.driver.execute_script(
            """
            const el=arguments[0];
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,arguments[1]);
            for(const t of ['input','change','blur']) el.dispatchEvent(new Event(t,{bubbles:true}));
        """,
            b.one(sel),
            iso,
        )
        return b.verify(lambda: value(b.one(sel)), date, same_date)
    return b.fill(sel, date, same_date)


def address(b, sel, target, suggestions=".pac-item:first-child", match=same_address):
    write(b.one(sel), target)
    b.one(suggestions).click()
    b.wait(lambda: not b.visible(suggestions))
    return b.verify(lambda: value(b.one(sel)), target, match)


def require_form(b):
    b.check_origin()
    if b.driver.current_url.split("?")[0].rstrip("/") != NEW:
        raise Problem("CONTEXT", "Expected the new order form.", category="CONTEXT")


def check_values(b, fields):
    results = {}
    for name, (sel, expected, match) in fields.items():
        actual = value(b.one(sel))
        if not match(actual, expected):
            raise Problem("VALUE_MISMATCH", name + " changed. Check the form.", actual=actual)
        results[name] = actual
    return results


def rejection(text):
    if re.search(
        r"(phone|customer|number).{0,60}(already|exists|in use|duplicate)|duplicate (phone|customer)",
        text,
        re.I,
    ):
        return Problem(
            "CUSTOMER_CONFLICT",
            "Phone or customer already exists. Check the customer before editing.",
            "phone",
            "INPUT",
        )
    if re.search(r"invalid|required|must be|not valid", text, re.I):
        field = next(
            (
                key
                for label, key in (
                    ("phone", "phone"),
                    ("email", "email"),
                    ("address", "address"),
                    ("time", "startTime"),
                    ("date", "day"),
                    ("name", "firstName"),
                )
                if label in text.lower()
            ),
            "",
        )
        return Problem(
            "VALIDATION", "The CRM rejected a field. Check the highlighted value.", field, "INPUT"
        )
    if re.search(r"\b(error|failed|unable|could not|failure|denied)\b", text, re.I):
        return Problem(
            "CRM_ERROR", "CRM reported an error. Check the automation tab.", category="CONTEXT"
        )


NOTICES = '[role="alert"],[role="status"],[class*="toast"],[class*="error"],[class*="notification"],[aria-invalid="true"]'


def observe(b):
    # Capture only changes after arming. Do not inspect arbitrary order lists.
    b.driver.execute_script(
        r"""
        window.__dispatchObserver?.disconnect();
        const seen=new WeakMap(), sel=arguments[0], messages=window.__dispatchNotices=[];
        function scan(initial) {
          for(const e of document.querySelectorAll(sel)) {
            const t=e.getClientRects().length ? (e.innerText ||
              (e.getAttribute('aria-invalid')==='true'?'invalid field':'' )).trim() : '';
            if(!initial && t && t!==seen.get(e)) {
              messages.push(t.slice(0,600));
              // A link scoped to this new success notice can identify the created order.
              if (/^order (was )?(successfully created|created successfully)[.!]?$/i.test(t.split('\n')[0])) {
                for(const a of e.querySelectorAll('a[href]')) {
                  if(a.origin===location.origin && /^\/orders\/ORD-\d+$/.test(a.pathname))
                    messages.push('Order successfully created '+a.pathname.split('/').pop());
                }
              }
            }
            seen.set(e,t);
          }
        }
        scan(true);
        window.__dispatchObserver=new MutationObserver(()=>scan(false));
        window.__dispatchObserver.observe(document.body,{subtree:true,childList:true,characterData:true,
          attributes:true,attributeFilter:['class','aria-invalid','style']});
    """,
        NOTICES,
    )


def notices(b):
    return b.driver.execute_script("return window.__dispatchNotices || []")


def preflight(b):
    require_form(b)
    for el in b.visible(NOTICES):
        err = rejection(el.text or "invalid field")
        if err:
            raise err


def step3_click_create_new_customer(b):
    require_form(b)
    if not b.visible("#customerFirstName"):
        b.one(CUSTOMER).click()
    b.one("#customerFirstName")
    return "Customer form"


def step4_fill_customer_info(w, p):
    b = w.browser
    fields = {
        "First name": ("#customerFirstName", p["firstName"], equal),
        "Last name": ("#customerLastName", p["lastName"], equal),
        "Phone": ("#customerPhone", p["phone"], same_phone),
    }
    if p["email"] or "email" in w.job.get("changed", []):
        fields["Email"] = ("#customerEmail", p["email"], equal)
    for name, (sel, target, match) in fields.items():
        w.step(3, name, target, lambda: b.fill(sel, target, match))
    w.step(3, "Address", p["address"], lambda: address(b, ADDRESS, p["address"]))
    fields["Address"] = (ADDRESS, p["address"], same_address)
    return fields


def step6_disable_automatic_review(b):
    el = b.one(SWITCH)
    if el.get_attribute("aria-checked") == "true":
        el.click()
    return b.verify(lambda: b.one(SWITCH).get_attribute("aria-checked"), "false")


def step8_add_tag(b):
    el = b.one(TAG)

    def present():
        return b.driver.execute_script(
            """
          const parent=arguments[0].parentElement.parentElement;
          return parent.innerText.split(/\\s+/).includes('nate');
        """,
            el,
        )

    if not present():
        write(el, "nate")
        el.send_keys(Keys.ENTER)
    b.wait(present)
    return "nate"


def step9_click_next(b):
    if not b.visible(TYPE):
        preflight(b)
        b.one(NEXT).click()

    def loaded():
        preflight(b)
        return b.visible(TYPE)

    b.wait(loaded, 10)
    return "Service form"


def customer(w, p):
    b = w.browser
    w.step(3, "Open customer", "Customer form", lambda: step3_click_create_new_customer(b))
    fields = step4_fill_customer_info(w, p)
    lead = (
        "Google Local Columbus"
        if p["tech"] == "Sharif"
        else (
            "Google Louisville Local Ads"
            if p["tech"] in ("Edem", "Edem Sary")
            else "Google Local Dallas Ads"
        )
    )
    w.step(3, "Lead source", lead, lambda: b.choose("#sourceId", lead))
    fields["Lead source"] = ("#sourceId", lead, equal)
    w.step(3, "Automatic review", "false", lambda: step6_disable_automatic_review(b))
    for key, sel, label in (
        ("notes", "#notes", "Problem"),
        ("internalNotes", "#internalNotes", "Internal notes"),
    ):
        if p[key] or (key == "internalNotes" and "note" in w.job.get("changed", [])):
            w.step(3, label, p[key], lambda: b.fill(sel, p[key]))
            fields[label] = (sel, p[key], equal)
    w.step(3, "Tag", "nate", lambda: step8_add_tag(b))
    w.step(3, "Check customer", {k: v[1] for k, v in fields.items()}, lambda: check_values(b, fields))
    w.step(3, "Next", "Service form", lambda: step9_click_next(b))


def service_fields(p):
    names = TECH_NAMES[p["tech"]]
    return {
        "Service type": (TYPE, "Residential", lambda a, b: norm(a) in map(norm, RESIDENTIAL)),
        "Appliance": (SERVICE, get_appliance_service(p["deviceProblem"]), equal),
        "Brand": (BRAND, p["brand"], equal),
        "Price": (PRICE, p["sc"], same_price),
        "Date": ("#scheduledDate", p["day"], same_date),
        "Start": ("#scheduledTimeStart", p["startTime"], same_time),
        "End": ("#scheduledTimeEnd", p["endTime"], same_time),
        "Technician": (TECH, names[0], lambda a, b: norm(a) in map(norm, names)),
    }


def step17b_review_and_next(b, fields):
    preflight(b)
    try:
        actual = check_values(b, fields)
    except Problem as err:
        if err.info["code"] != "VALUE_MISMATCH":
            raise
        # A dependent React control reset. Reapply only fields that drifted.
        for name, (sel, target, match) in fields.items():
            if not match(value(b.one(sel)), target):
                set_field(b, name, sel, target, match)
        raise
    if not b.visible(CREATE):
        b.one(NEXT).click()
    b.one(CREATE, 10)
    preflight(b)
    return actual


def set_field(b, name, sel, target, match):
    if name == "Price":
        return b.fill(sel, target, match)
    if name == "Date":
        return fill_date(b, sel, target)
    return b.choose(sel, target, match, SEARCH if name == "Technician" else None)


def run(w, p):
    b = w.browser
    # Reuse a verified customer page only in this job's own tab.
    j = w.job
    later = set(j.get("changed", [])) <= {"day", "startTime", "endTime", "sc"}
    same_form = b.driver.current_url == NEW and b.owns_form()
    if same_form:
        b.origin = CRM
    resume_service = same_form and later and j.get("customer_tab") == b.handle and b.visible(TYPE)
    if not resume_service:
        if not same_form or not b.visible("#customerFirstName"):
            w.step(2, "Open CRM", NEW, lambda: b.open(NEW))
            require_form(b)
            b.mark_form()
        customer(w, p)
        b.mark_form()
        with w.edit() as job:
            job.update(customer_tab=b.handle, changed=[])
    fields = service_fields(p)
    for name, (sel, target, match) in fields.items():
        action = lambda: set_field(b, name, sel, target, match)
        w.step(5 if name in ("Date", "Start", "End", "Technician") else 4, name, target, action)
    w.step(
        6,
        "Read back CRM",
        {k: v[1] for k, v in fields.items()},
        lambda: step17b_review_and_next(b, fields),
    )
    w.step(7, "Submit order", "Creation confirmation", lambda: step18_click_create_order(w), 1)
    w.step(8, "Identify new order", "Verified ORD", lambda: step18b_find_order_number(w), 1)


CREATED = re.compile(
    r"\border (?:ORD-\d+ )?(?:was )?(?:successfully created|created successfully)\b", re.I
)


def creation_evidence(url, messages):
    path = urlsplit(url).path.rstrip("/")
    if not url.startswith(CRM + "/"):
        raise Problem("NAVIGATION", "Unexpected redirect after submission.", category="UNCERTAIN")
    positive = [text for text in messages if CREATED.match(text.strip())]
    for text in messages:
        err = rejection(text)
        if err:
            if positive or path != "/orders/new" or err.info["category"] != "INPUT":
                raise Problem(
                    "SUBMIT_ERROR",
                    "Conflicting or unclear CRM result. Check Orders.",
                    category="UNCERTAIN",
                )
            raise err
    detail = re.fullmatch(r"/orders/(ORD-[0-9]+)", path)
    if path not in ("/orders", "/orders/new") and not detail:
        raise Problem("REDIRECT", "Unexpected CRM page. Check Orders.", category="UNCERTAIN")
    if positive and (path == "/orders" or detail):
        numbers = set()
        for msg in positive:
            for line in msg.splitlines():
                if re.fullmatch(
                    r"Order (?:ORD-\d+ )?(?:was )?(?:successfully created|created successfully)[.!:]?(?:\s*ORD-\d+)?[.!]?",
                    line.strip(),
                    re.I,
                ):
                    numbers.update(re.findall(r"\bORD-[0-9]+\b", line))
        if detail:
            numbers.add(detail[1])
        return {"ord": next(iter(numbers)) if len(numbers) == 1 else ""}
    return False


def step18_click_create_order(w):
    b = w.browser
    preflight(b)
    if not b.owns_form():
        raise Problem("CONTEXT", "The CRM form changed. Check the automation tab.", category="CONTEXT")
    btn = b.one(CREATE)
    if b.visible("#scheduledDate"):
        check_values(b, service_fields(w.job["p"]))
    observe(b)
    w.intent("crm")
    btn.click()

    def outcome():
        if b.login():
            raise Problem(
                "LOGIN_AFTER_CLICK",
                "Check Orders after login. Submission may have succeeded.",
                category="UNCERTAIN",
            )
        return creation_evidence(b.driver.current_url, notices(b))

    try:
        evidence = b.wait(outcome, 18)
    except Problem as exc:
        if exc.info["category"] == "INPUT":
            with w.edit() as j:
                j["pending"] = ""
        raise
    except TimeoutException:
        raise Problem(
            "NO_RECEIPT",
            "No clear creation receipt. Inspect Orders before taking action.",
            category="UNCERTAIN",
        )
    with w.edit() as j:
        j["creation_receipt"] = evidence
    if evidence["ord"]:
        w.confirm("crm", evidence["ord"])
    return "Creation confirmation"


def step18b_find_order_number(w):
    # No historical search: the existing list has no known job-specific correlation key.
    number = w.job["creation_receipt"]["ord"]
    if not re.fullmatch(r"ORD-[0-9]+", number):
        raise Problem(
            "NO_ORD",
            "Creation notice received without a unique linked ORD. Check Orders; do not resubmit.",
            category="UNCERTAIN",
        )
    if w.job["ord"] != number or w.job["checks"].get("crm", {}).get("value") != number:
        raise Problem("ORD_CHECK", "Stored creation receipt does not match.", category="UNCERTAIN")
    return number


COMPOSERS = [
    "div[data-qa='message_input'][contenteditable='true']",
    "div.ql-editor[contenteditable='true']",
    "div[role='textbox'][contenteditable='true']",
]
MESSAGES = "[data-qa='message_content'], .c-message_kit__blocks, .c-message__body"


def message_text(s):
    return s.replace("\xa0", " ").replace("\r\n", "\n").strip()


def destination(b, url):
    b.check_origin()
    return b.driver.current_url.split("?")[0].rstrip("/") == url.rstrip("/")


def composer(b):
    for selector in COMPOSERS:
        boxes = b.visible(selector)
        if len(boxes) == 1:
            return boxes[0]


def matches(b, text):
    return [
        el
        for el in b.visible(MESSAGES)
        if message_text(el.get_property("innerText") or "") == message_text(text)
    ]


def prepare_slack(b, url, text):
    b.open(url)
    b.wait(lambda: destination(b, url), 12)
    box = b.wait(lambda: composer(b), 15)
    if matches(b, text):
        raise Problem(
            "PRIOR_MESSAGE",
            "A matching Slack message already exists. Inspect the channel.",
            category="UNCERTAIN",
        )
    existing = message_text(box.get_property("innerText") or "")
    if existing and existing != message_text(text):
        raise Problem(
            "DRAFT",
            "Slack already has a different draft. Preserve it before retrying.",
            category="CONTEXT",
        )
    if not existing:
        b.driver.execute_script(
            "arguments[0].focus(); document.execCommand('insertText', false, arguments[1]);", box, text
        )
    b.verify(
        lambda: message_text(box.get_property("innerText") or ""),
        message_text(text),
        lambda a, b: a == b,
    )
    return "Matched destination and draft"


def send_once(w, url, text):
    b = w.browser
    box = composer(b)
    if (
        not destination(b, url)
        or not box
        or message_text(box.get_property("innerText") or "") != message_text(text)
    ):
        raise Problem("DRAFT_CHANGED", "Channel or draft changed before sending.")
    if matches(b, text):
        raise Problem("PRIOR_MESSAGE", "Inspect possible prior Slack delivery.", category="UNCERTAIN")
    previous = {x.id for x in b.visible(MESSAGES)}
    w.intent("slack")
    box.send_keys(Keys.ENTER)

    def posted():
        if not destination(b, url):
            return False
        return any(el.id not in previous for el in matches(b, text))

    try:
        b.verify(posted, True, lambda a, b: a is True, 15)
    except TimeoutException:
        raise Problem(
            "SLACK_UNKNOWN",
            "No new matching message confirmed. Inspect Slack before sending again.",
            category="UNCERTAIN",
        )
    # An optimistic local echo can disappear after server rejection. Reopen
    # the channel once for an independent persisted read; never send twice.
    b.driver.refresh()
    b.wait(lambda: destination(b, url) and composer(b) and matches(b, text), 18)
    w.confirm("slack")
    return "New matching message"


def step20_send_slack_message(w):
    j = w.job
    url, text = j["destination"], j["message"]
    if (
        not url
        or url != TECH_TO_SLACK_URL.get(j["p"]["tech"])
        or not j["ord"]
        or text != j["p"]["summary"] + ", " + j["ord"]
    ):
        raise Problem("SLACK_DATA", "Check the stored Slack destination and order.")
    w.step(
        9,
        "Check Slack draft",
        "Matched destination and draft",
        lambda: prepare_slack(w.browser, url, text),
    )
    return w.step(9, "Post to Slack", "New matching message", lambda: send_once(w, url, text), 1)
