"""Validation, canonical scheduling values and dispatch text."""

import re
import hashlib
import json
from datetime import datetime
import pytz

CENTRAL = pytz.timezone("America/Chicago")
EDITABLE = {
    "firstName",
    "lastName",
    "address",
    "phone",
    "deviceProblem",
    "tech",
    "email",
    "day",
    "startTime",
    "endTime",
    "sc",
    "note",
    "modelNumber",
}
AVAILABILITY_TECHS = ("Emin Mammad", "George Muradi", "Sharif Aa", "Edem Sary")

LOUISVILLE_OUTLYING_ZIPS = {"40014", "40026", "40031", "40047", "40059", "40065", "40118", "40160", "40165"}


def louisville_zip(zip_code):
    return zip_code in LOUISVILLE_OUTLYING_ZIPS or bool(re.fullmatch(r"402[0-9]{2}", zip_code))


TECH_TO_SLACK_URL = {
    "Emin": "https://app.slack.com/client/T0AKDCN3ZV2/C0AKFFBPB1T",
    "Gudrat": "https://app.slack.com/client/T0AKDCN3ZV2/C0AKFFBPB1T",
    "Sharif": "https://app.slack.com/client/T0AKDCN3ZV2/C0ALBSCTHR9",
    "Edem": "https://app.slack.com/client/T0AKDCN3ZV2/C0ASRKUQ8P3",
    "Edem Sary": "https://app.slack.com/client/T0AKDCN3ZV2/C0ASRKUQ8P3",
}


def get_appliance_service(device_problem):
    text = device_problem.lower() if device_problem else ""
    keyword_map = [
        ("wall oven", "Diagnose and Repair - Wall Oven"),
        ("refrigerator", "Diagnose and Repair - Refrigerator"),
        ("fridge", "Diagnose and Repair - Refrigerator"),
        ("dishwasher", "Diagnose and Repair - Dishwasher"),
        ("dryer", "Diagnose and Repair - Dryer"),
        ("washer", "Diagnose and Repair - Washer"),
        ("washing machine", "Diagnose and Repair - Washer"),
        ("microwave", "Diagnose and Repair - Microwave"),
        ("oven", "Diagnose and Repair - Oven"),
        ("stove", "Diagnose and Repair - Electric Stove/Range"),
        ("range", "Diagnose and Repair - Electric Stove/Range"),
    ]
    for keyword, service in keyword_map:
        if re.search(r"\b" + re.escape(keyword) + r"\b", text):
            return service
    return ""


def detect_brand(device_problem):
    if not device_problem:
        return "None / Other"
    text = device_problem.lower()
    brand_map = [
        ("sub zero", "Sub Zero"),
        ("subzero", "Sub Zero"),
        ("sub-zero", "Sub Zero"),
        ("ge monogram", "GE Monogram"),
        ("dacor", "Dacor"),
        ("hotpoint", "Hotpoint"),
        ("frigidaire", "Frigidaire"),
        ("whirlpool", "Whirlpool"),
        ("kitchenaid", "KitchenAid"),
        ("samsung", "Samsung"),
        ("electrolux", "Electrolux"),
        ("thermador", "Thermador"),
        ("maytag", "Maytag"),
        ("viking", "Viking"),
        ("bosch", "Bosch"),
        ("kenmore", "Kenmore"),
        ("miele", "Miele"),
        ("amana", "Amana"),
        ("wolf", "Wolf"),
    ]
    for keyword, brand in brand_map:
        if keyword in text:
            return brand
    if re.search(r"\bge\b", text):
        return "GE"
    if re.search(r"\blg\b", text):
        return "LG"
    return "None / Other"


class Problem(Exception):
    def __init__(self, code, message, field="", category="SYSTEM", actual=None):
        super().__init__(message)
        self.info = dict(code=code, message=message, field=field, category=category)
        self.actual = actual


def require(value, field, message):
    if not value:
        raise Problem("INVALID_INPUT", message, field, "INPUT")


def digits(value):
    number = re.sub(r"\D", "", value)
    return number[1:] if len(number) == 11 and number.startswith("1") else number


def minutes(value):
    for fmt in ("%I:%M%p", "%H:%M"):
        try:
            t = datetime.strptime(value.upper().replace(" ", ""), fmt)
            return t.hour * 60 + t.minute
        except ValueError:
            continue
    return -1


def check_day(day):
    try:
        parsed = datetime.strptime(day, "%m/%d/%Y")
    except ValueError:
        raise Problem("INVALID_DATE", "Select an absolute date (MM/DD/YYYY).", "day", "INPUT")
    require(parsed.date() >= datetime.now(CENTRAL).date(), "day", "Choose today or a future date.")
    return parsed.strftime("%m/%d/%Y")


def summary(p):
    lines = [
        "@" + p["tech"],
        "Full name: " + p["fullName"],
        "Device/problem: " + p["deviceProblem"],
        "Phone: " + p["phone"],
        "Address: " + p["address"],
    ]
    if p["modelNumber"]:
        lines.append("Model: " + p["modelNumber"])
    lines += [f"Time: {p['day']}, {p['startTime']} to {p['endTime']}", f"sc: {p['sc']}$"]
    if p["note"]:
        lines.append("Note: " + p["note"])
    return "\n".join(lines)


def validate(body, op="run"):
    require(isinstance(body, dict), "", "Expected a JSON object.")
    require(
        all(isinstance(v, (str, bool)) and len(str(v)) <= 6000 for v in body.values()),
        "",
        "Invalid field type or length.",
    )
    allowed = EDITABLE | {"appointment_id", "zip", "mode", "ord", "fullName", "reason"}
    p = {k: v.strip() for k, v in body.items() if k in allowed and isinstance(v, str)}
    aid = p.get("appointment_id", "")
    require(re.fullmatch(r"[\w-]{1,80}", aid), "appointment_id", "Missing appointment identity.")
    if op in ("cancel", "reschedule"):
        number = p.get("ord", "").upper().removeprefix("ORD-")
        require(re.fullmatch("[0-9]{1,16}", number), "ord", "Enter a numeric order number.")
        p["ord"] = "ORD-" + number
        if op == "cancel":
            p["reason"] = p.get("reason") or "."
            return p
    p["day"] = check_day(p.get("day", ""))
    if op == "availability":
        if louisville_zip(p.get("zip", "")):
            p.update(mode="direct", tech="Edem Sary")
        require(p.get("mode") in ("direct", "maps"), "mode", "Choose a lookup mode.")
        require(
            p["mode"] == "direct" or re.fullmatch("[0-9]{5}", p.get("zip", "")), "zip", "Enter a ZIP."
        )
        require(
            p["mode"] != "direct" or p.get("tech") in AVAILABILITY_TECHS,
            "tech", "Choose an active technician."
        )
        return p
    start, end = (minutes(p.get(k, "")) for k in ("startTime", "endTime"))
    require(start >= 0, "startTime", "Select a valid start time.")
    require(end > start, "endTime", "End time must be later than start time.")
    for field, minute in (("startTime", start), ("endTime", end)):
        p[field] = f"{(minute//60)%12 or 12}:{minute%60:02} {'PM' if minute>=720 else 'AM'}"
    if op == "reschedule":
        return p
    for field in EDITABLE:
        p.setdefault(field, "")
    for field, label in (("firstName", "first name"), ("lastName", "last name"), ("address", "address")):
        require(p[field], field, f"Enter a {label}.")
    require(
        len(digits(p["phone"])) == 10 and re.fullmatch(r"[0-9()+ .-]+", p["phone"]),
        "phone",
        "Enter a valid 10-digit phone number.",
    )
    require(
        not p["email"] or re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", p["email"]),
        "email",
        "Check email format.",
    )
    require(re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", p["sc"]), "sc", "Enter a valid service fee.")
    require(
        p["tech"] in TECH_TO_SLACK_URL, "tech", "Select a technician with a configured Slack channel."
    )
    service = get_appliance_service(p["deviceProblem"])
    require(service, "deviceProblem", "Include a recognized appliance in the problem.")
    p.update(
        appliance=service.split(" - ")[1],
        brand=detect_brand(p["deviceProblem"]),
        fullName=p["firstName"] + " " + p["lastName"],
        serviceType="Residential",
        notes=p["deviceProblem"],
        internalNotes=p["note"],
    )
    # Match addressZip in Clipboard. Skip a leading five-digit house number.
    street = re.sub(r"^\d{5}\s+", "", p["address"])
    zips = re.findall(r"\b\d{5}\b", street)
    p["zip"] = zips[-1] if zips else p.get("zip", "")
    if louisville_zip(p["zip"]):
        require(p["tech"] in ("Edem", "Edem Sary"), "tech", "Choose Edem for Louisville.")
    p["summary"] = summary(p)
    return p


def fingerprint(p, op):
    if op in ("run", "housecall"):
        values = (
            digits(p["phone"]),
            re.sub(r"[\W_]", "", p["address"].lower()),
            p["day"],
            minutes(p["startTime"]),
            minutes(p["endTime"]),
            p["appliance"],
        )
    elif op == "availability":
        return p["appointment_id"]
    else:
        values = (
            op,
            p["ord"],
            p.get("day"),
            minutes(p.get("startTime", "")),
            minutes(p.get("endTime", "")),
        )
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()
