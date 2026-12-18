"""Housecall uses the same immutable snapshot and worker as the subsequent CRM flow."""

import re
from appointment import Problem
from browser_manager import HOUSE, value, write, same_time, equal
from script import (
    address,
    same_date,
    same_address,
    same_price,
    same_phone,
    check_values,
    observe,
    notices,
    rejection,
)

HOUSECALL_NEW_JOB_URL = HOUSE + "/app/jobs/new"

# Known appliance brands ordered longest-first so multi-word brands match first.
KNOWN_BRANDS = [
    "GE Monogram",
    "GE Profile",
    "GE Cafe",
    "Sub-Zero",
    "Sub Zero",
    "Jenn-Air",
    "JennAir",
    "Speed Queen",
    "Fisher & Paykel",
    "Fisher Paykel",
    "Magic Chef",
    "KitchenAid",
    "Frigidaire",
    "Whirlpool",
    "Electrolux",
    "Thermador",
    "Samsung",
    "Kenmore",
    "Hotpoint",
    "Maytag",
    "Viking",
    "Siemens",
    "Gaggenau",
    "Admiral",
    "Crosley",
    "Bosch",
    "Miele",
    "Amana",
    "Haier",
    "Roper",
    "Dacor",
    "Wolf",
    "Beko",
    "Asko",
    "GE",
    "LG",
]

# Known appliance keywords mapped to pure single-word service names (no spaces, no brands).
APPLIANCE_PATTERNS = [
    (r"\bwashing\s+machine\b", "Washer"),
    (r"\bwasher\b", "Washer"),
    (r"\bdryer\b", "Dryer"),
    (r"\brefrigerator\b", "Refrigerator"),
    (r"\bfridge\b", "Refrigerator"),
    (r"\bdishwasher\b", "Dishwasher"),
    (r"\boven\b", "Oven"),
    (r"\bstove\b", "Stove"),
    (r"\bcooktop\b", "Cooktop"),
    (r"\brange\b", "Range"),
    (r"\bicemaker\b", "Icemaker"),
    (r"\bice\s+maker\b", "Icemaker"),
    (r"\bice\s+machine\b", "Icemaker"),
    (r"\bmicrowave\b", "Microwave"),
    (r"\bfreezer\b", "Freezer"),
    (r"\bgarbage\s+disposal\b", "Disposal"),
    (r"\bdisposal\b", "Disposal"),
]

DEFAULT_DESCRIPTION_TEMPLATE = (
    "Technician will quote on site based on the issue, If the customer decides to proceed with the repair, "
    "the service call fee will be applied toward the total cost of the repair.\n"
    "Explanation of the issue:\n"
    "Make and type:\n"
    "Model #:\n"
    "Serial #:\n"
    "Description for the work done:\n"
    "Deposit for Special-Order Parts \u2013 Non-Refundable After Ordering\n"
    "Warranty description:"
)


def parse_brand_appliance_issue(device_problem):
    """
    Separate brand, pure appliance type, and issue explanation (without brand)
    from the clipboard's deviceProblem string.

    Rules:
    - Brand is detected anywhere in the text (not blindly assumed to be the first word).
    - Pure appliance type contains no brand name and no spaces (e.g. 'Washer', 'Refrigerator').
    - Issue text has the brand removed cleanly so the brand is never duplicated in
      'Explanation of the issue:'.
    """
    raw = (device_problem or "").strip()
    if not raw:
        return "", "", ""

    detected_brand = ""
    issue_without_brand = raw

    # 1. Find brand match (preferring match near the start if multiple exist, otherwise anywhere)
    best_match = None
    for brand in KNOWN_BRANDS:
        pattern = re.compile(r"\b" + re.escape(brand) + r"\b", re.IGNORECASE)
        match = pattern.search(raw)
        if match:
            if best_match is None or match.start() < best_match[0].start():
                best_match = (match, brand)

    if best_match is not None:
        match_obj, canonical_brand = best_match
        detected_brand = match_obj.group(0).strip()
        before = raw[: match_obj.start()].strip(" ,-:/")
        after = raw[match_obj.end() :].strip(" ,-:/")
        if before and after:
            issue_without_brand = f"{before} {after}"
        else:
            issue_without_brand = before or after
        issue_without_brand = re.sub(r"\s{2,}", " ", issue_without_brand).strip()

    # 2. Detect pure appliance type (pick the earliest occurring appliance keyword in the text)
    detected_appliance = ""
    earliest_pos = None
    for regex_str, pure_appliance in APPLIANCE_PATTERNS:
        m = re.search(regex_str, raw, re.IGNORECASE)
        if m:
            if earliest_pos is None or m.start() < earliest_pos:
                earliest_pos = m.start()
                detected_appliance = pure_appliance

    return detected_brand, detected_appliance, issue_without_brand


def build_updated_description(existing_text, issue_without_brand, brand):
    """
    Update the structured description template inside id="pan-field-76" without
    destroying any of the other lines.
    - Explanation of the issue: <issue_without_brand>
    - Make and type: <brand>
    """
    template = (existing_text or "").strip()
    if "Explanation of the issue:" not in template or "Make and type:" not in template:
        template = DEFAULT_DESCRIPTION_TEMPLATE

    issue_clean = (issue_without_brand or "").strip()
    brand_clean = (brand or "").strip()

    lines = template.splitlines()
    updated_lines = []
    for line in lines:
        if re.match(r"^\s*Explanation of the issue\s*:", line, re.IGNORECASE):
            updated_lines.append(
                f"Explanation of the issue: {issue_clean}"
                if issue_clean
                else "Explanation of the issue:"
            )
        elif re.match(r"^\s*Make and type\s*:", line, re.IGNORECASE):
            updated_lines.append(f"Make and type: {brand_clean}" if brand_clean else "Make and type:")
        else:
            updated_lines.append(line)

    return "\n".join(updated_lines)


NEW_CUSTOMER = (
    "//button[contains(.,'New customer')] | //*[@role='button' and contains(.,'New customer')]"
)
FIRST = "#customer-dialog-first-name"
LAST = "//input[@id='customer-dialog-last-name' or @name='last_name' or @placeholder='Last name']"
PHONE = "//input[@id='customer-dialog-mobile-number' or @name='mobile_number' or @type='tel']"
EMAIL = "//input[@id='customer-dialog-email' or @type='email']"
STREET = "//input[contains(@id,'streetAutoComplete')]"
CUSTOMER_SAVE = (
    "//div[@role='dialog']//button[contains(.,'Create') or contains(.,'Save') or @type='submit']"
)
ADD_SERVICE = '[data-dd-action-name="line-items-add-service-row"]'
SERVICE_NAME = "//input[contains(@placeholder,'Service name') or starts-with(@id,'line-item-name')]"
SERVICE_PRICE = 'input[id^="line-item-unit-price-"]'
SAVE = "//button[normalize-space(.)='Save' or normalize-space(.)='Save job']"


def customer(w, p):
    b = w.browser

    def open_customer():
        if not b.visible(FIRST):
            b.one(NEW_CUSTOMER).click()
        b.one(FIRST)
        return "Open"

    w.step(3, "Housecall customer", "Open", open_customer)
    fields = {
        "First": (FIRST, p["firstName"], equal),
        "Last": (LAST, p["lastName"], equal),
        "Mobile": (PHONE, p["phone"], same_phone),
    }
    if p["email"]:
        fields["Email"] = (EMAIL, p["email"], equal)
    for name, (sel, target, match) in fields.items():
        w.step(3, name, target, lambda: b.fill(sel, target, match))

    def street_matches(actual, expected):
        return same_address(actual, expected) or same_address(actual, expected.split(",")[0])

    w.step(
        3,
        "Street address",
        p["address"],
        lambda: address(
            b,
            STREET,
            p["address"],
            ".pac-container .pac-item:first-child,ul[role='listbox'] li:first-child",
            street_matches,
        ),
    )
    fields["Street"] = (STREET, p["address"], street_matches)

    def save():
        check_values(b, fields)
        btn = b.one(CUSTOMER_SAVE)
        observe(b)
        w.intent("house_customer")
        btn.click()

        def attached():
            for text in notices(b):
                err = rejection(text)
                if err:
                    raise err
            return not b.visible(FIRST) and b.visible("#input-date") and identity(b, p)

        b.wait(attached, 12)
        w.confirm("house_customer")
        return "Customer attached"

    w.step(3, "Attach Housecall customer", "Customer attached", save, 1)


def identity(b, p):
    # Match the displayed full name as a whole line. No guessed assignment control.
    return b.driver.execute_script(
        """
        return document.body.innerText.split('\\n').some(s=>s.trim().toLowerCase()===arguments[0].toLowerCase())
    """,
        p["fullName"],
    )


def select_housecall_time_field(b, sel, target):
    el = b.one(sel)
    if el.tag_name == "select":
        return b.choose(sel, target, same_time)
    if not same_time(value(el), target):
        el.click()

        def option():
            matches = [
                x
                for x in b.visible("ul[role=listbox] li,[role=option],div.MuiPaper-root li")
                if same_time(x.text, target)
            ]
            return matches[0] if len(matches) == 1 else False

        b.wait(option).click()
    return b.verify(lambda: value(b.one(sel)), target, same_time)


def schedule_fields(p):
    return {
        "Date": ("#input-date", p["day"], same_date),
        "Start": ("#newStartDate", p["startTime"], same_time),
        "End": ("#newEndDate", p["endTime"], same_time),
    }


def schedule(w, p):
    b = w.browser
    fields = schedule_fields(p)
    for name, (sel, target, match) in fields.items():
        w.step(
            5,
            "Housecall " + name,
            target,
            lambda: (
                b.fill(sel, target, match)
                if name == "Date"
                else select_housecall_time_field(b, sel, target)
            ),
        )
    return check_values(b, fields)


def select_service(b, appliance):
    if not b.visible(SERVICE_NAME):
        b.one(ADD_SERVICE).click()
    el = b.one(SERVICE_NAME)
    write(el, appliance)

    def match():
        options = [
            e
            for e in b.visible('[data-testid="react-autowhatever-1-options"] li,[role=option]')
            if equal(e.text.splitlines()[0] if e.text else "", appliance)
        ]
        return options[0] if len(options) == 1 else False

    b.wait(match).click()
    return b.verify(lambda: value(b.one(SERVICE_NAME)), appliance)


def job_receipt(messages):
    ids = set()
    for msg in messages:
        err = rejection(msg)
        if err:
            raise err
        m = re.fullmatch(
            r"Job #?([0-9]+) (?:was )?(?:successfully created|created successfully)[.!]?",
            msg.strip(),
            re.I,
        )
        if m:
            ids.add(m[1])
    return next(iter(ids)) if len(ids) == 1 else False


def run(w, p):
    b = w.browser
    if "house_customer" in w.job["checks"]:
        b.origin = HOUSE
        if b.driver.current_url != HOUSECALL_NEW_JOB_URL or not b.owns_form() or not identity(b, p):
            raise Problem(
                "CUSTOMER_CONTEXT",
                "Customer was already submitted. Verify the Housecall draft manually.",
                category="UNCERTAIN",
            )
    else:
        w.step(2, "Open Housecall", HOUSECALL_NEW_JOB_URL, lambda: b.open(HOUSECALL_NEW_JOB_URL))
        customer(w, p)
        b.mark_form()
    brand, appliance, issue = parse_brand_appliance_issue(p["deviceProblem"])
    if not appliance:
        raise Problem("APPLIANCE", "Cannot match a Housecall service.", "deviceProblem", "INPUT")
    schedule(w, p)
    w.step(4, "Housecall service", appliance, lambda: select_service(b, appliance))
    w.step(4, "Housecall price", p["sc"], lambda: b.fill(SERVICE_PRICE, p["sc"], same_price))
    description = build_updated_description(value(b.one("#pan-field-76")), issue, brand)
    w.step(4, "Housecall description", description, lambda: b.fill("#pan-field-76", description))
    if p["note"]:
        w.step(4, "Housecall note", p["note"], lambda: b.fill("#pan-field-73", p["note"]))

    def readback():
        if not b.owns_form() or not identity(b, p):
            raise Problem("IDENTITY", "Customer no longer visible.")
        fields = schedule_fields(p)
        fields.update(
            Service=(SERVICE_NAME, appliance, equal),
            Price=(SERVICE_PRICE, p["sc"], same_price),
            Description=("#pan-field-76", description, equal),
        )
        if p["note"]:
            fields["Note"] = ("#pan-field-73", p["note"], equal)
        try:
            return check_values(b, fields)
        except Problem:
            # Service controls can reset previously accepted wall-clock fields.
            for name, (sel, target, match) in schedule_fields(p).items():
                if not match(value(b.one(sel)), target):
                    if name == "Date":
                        b.fill(sel, target, match)
                    else:
                        select_housecall_time_field(b, sel, target)
            raise

    w.step(6, "Verify Housecall", "Customer, service and schedule", readback)

    def save():
        btn = b.one(SAVE)
        readback()
        observe(b)
        w.intent("housecall")
        btn.click()
        job_id = b.wait(lambda: job_receipt(notices(b)), 18)
        w.confirm("housecall", job_id)
        return job_id

    w.step(7, "Save Housecall", "Job creation receipt", save, 1)
