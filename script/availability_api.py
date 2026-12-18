"""Read only the selected technician's explicit, fresh Smart Assign results."""

import json
import re
import time
from datetime import datetime
from selenium.common.exceptions import TimeoutException, NoSuchWindowException, WebDriverException
from appointment import AVAILABILITY_TECHS, CENTRAL, Problem, minutes
from browser_manager import CRM, value
from script import fill_date, same_date

SMART_ASSIGN_URL = CRM + "/smart-assign"

# Local wall-clock hours, ordered by start time. No other windows are bookable via Fetch.
AVAILABLE_TIMEFRAMES = (
    (9, 12), (10, 13), (11, 14), (12, 15), (13, 16),
    (14, 17), (15, 18), (16, 19), (17, 19), (18, 20),
)


def inject_picker_and_wait(b):
    driver = b.driver
    js = """
    (function() {
        const old = document.getElementById('tech-picker-panel');
        if (old) old.remove();
        const techs = __TECHS__;

        const p = document.createElement('div');
        p.id = 'tech-picker-panel';
        p.style.cssText = 'position:fixed;top:20px;right:20px;background:#111827;border:2px solid #60a5fa;border-radius:12px;padding:12px;z-index:2147483647;box-shadow:0 10px 30px rgba(0,0,0,0.6);font-family:Arial,sans-serif;min-width:240px;';

        const t = document.createElement('div');
        t.innerText = 'Pick a technician  (press 1-' + techs.length + ')';
        t.style.cssText = 'color:#94a3b8;font-size:11px;text-transform:uppercase;letter-spacing:0.1em;margin-bottom:8px;';
        p.appendChild(t);

        techs.forEach((name, idx) => {
            const b = document.createElement('button');
            b.innerHTML = '<span style="display:inline-block;width:22px;color:#60a5fa;font-weight:900;">' + (idx + 1) + '</span> ' + name;
            b.style.cssText = 'display:block;width:100%;margin-bottom:6px;padding:10px 14px;background:#1e293b;color:#e2e8f0;border:1px solid rgba(148,163,184,0.25);border-radius:8px;font-size:14px;font-weight:700;cursor:pointer;text-align:left;';
            b.onmouseover = () => { b.style.background = '#2563eb'; b.style.color = '#fff'; };
            b.onmouseout  = () => { b.style.background = '#1e293b'; b.style.color = '#e2e8f0'; };
            b.onclick = () => { window.__selectedTech = name; cleanup(); };
            p.appendChild(b);
        });

        document.body.appendChild(p);
        window.__selectedTech = null;

        function blurActive() {
            const el = document.activeElement;
            if (!el) return;
            const tag = el.tagName ? el.tagName.toLowerCase() : '';
            if (tag === 'input' || tag === 'textarea' || el.isContentEditable) {
                if (!p.contains(el)) el.blur();
            }
        }
        const blurTimer = setInterval(blurActive, 200);

        function onKey(e) {
            if (e.ctrlKey || e.altKey || e.metaKey) return;
            const n = parseInt(e.key, 10);
            if (n >= 1 && n <= techs.length) {
                window.__selectedTech = techs[n - 1];
                e.preventDefault();
                e.stopPropagation();
                if (e.stopImmediatePropagation) e.stopImmediatePropagation();
                cleanup();
            } else if (e.key === 'Escape') {
                cleanup();
            }
        }

        function cleanup() {
            clearInterval(blurTimer);
            window.removeEventListener('keydown', onKey, true);
            document.removeEventListener('keydown', onKey, true);
            const el = document.getElementById('tech-picker-panel');
            if (el) el.remove();
        }

        window.addEventListener('keydown', onKey, true);
        document.addEventListener('keydown', onKey, true);
    })();
    """.replace(
        "__TECHS__", json.dumps(AVAILABILITY_TECHS)
    )

    driver.execute_script(js)

    def chosen():
        b.w.boundary()
        result = driver.execute_script("return window.__selectedTech || null")
        if not result and not b.visible("#tech-picker-panel"):
            raise Problem("PICKER_CLOSED", "Technician picker closed.", category="CONTEXT")
        return result if result in AVAILABILITY_TECHS else False

    try:
        b.show_picker()
        return b.wait(chosen, 90)
    except TimeoutException:
        raise Problem("PICKER_TIMEOUT", "Choose a technician within 90 seconds.", category="CONTEXT")
    finally:
        b.show_clipboard()


def click_technician(b, tech):
    if tech not in AVAILABILITY_TECHS:
        return False
    try:
        def selected(click=False):
            return b.driver.execute_script("""
                const labels=[...document.querySelectorAll('span.font-medium')]
                    .filter(el=>el.getClientRects().length && el.innerText.trim()===arguments[0]);
                if(labels.length!==1) return false;
                const card=labels[0].closest('button.w-full.rounded-lg');
                if(!card || card.disabled) return false;
                if(card.matches('.border-sky-700.border-2')) return true;
                if(arguments[1]) card.click();
                return false;
            """,tech,click)
        b.one("//span[contains(@class,'font-medium') and normalize-space(text())='" + tech + "']")
        selected(True)
        return b.verify(selected,True,seconds=3)
    except TimeoutException:
        return False


def parse_windows(text):
    if re.search(r"^(?:error(?:$|:)|failed to load|unable to load)", text, re.I | re.M):
        raise Problem("SCRAPE_FAILED", "Smart Assign reported an error.")
    if re.search(r"\b(loading|please wait|fetching)\b", text, re.I):
        return None
    data = {"busy": [], "free": []}
    mode = None
    for line in text.splitlines():
        line = line.strip()
        header = re.fullmatch(r"(busy|free) windows?", line, re.I)
        if header:
            mode = header[1].lower()
        elif mode and re.fullmatch(
            r"\d{1,2}(?::\d\d)?\s*(?:am|pm)\s*[-–]\s*\d{1,2}(?::\d\d)?\s*(?:am|pm)", line, re.I
        ):
            start, end = (
                minutes(re.sub(r"^(\d{1,2})(?=\s*[aApP])", r"\1:00", x.strip()))
                for x in re.split("[-–]", line)
            )
            if not 0 <= start < end:
                raise Problem("BAD_WINDOW", "Unrecognized schedule time.")
            data[mode].append((start, end))
    if not data["busy"] and not data["free"]:
        return None
    if set(data["busy"]) & set(data["free"]):
        raise Problem("CONFLICT", "Conflicting availability results.")
    return data


def scrape_busy_windows(b, tech, day, timeout=12):
    stable = None
    start = time.monotonic()
    seen = False

    def read():
        nonlocal stable, start, seen
        if b.handle not in b.driver.window_handles:
            raise Problem("TAB_MISSING", "Availability tab closed.", category="CONTEXT")
        if b.login():
            raise Problem("LOGIN", "Sign in to Smart Assign.", category="LOGIN")
        if not b.driver.current_url.startswith(SMART_ASSIGN_URL):
            raise Problem("UNRECOGNIZED_PAGE", "Smart Assign is not open.", category="CONTEXT")
        # The page repeats appointments below the schedule. Read only the two
        # cards under the selected technician, never the unrelated job notes.
        snapshot = b.driver.execute_script(r"""
            const tech = arguments[0];
            const labels = [...document.querySelectorAll('span.font-medium')]
                .filter(el=>el.getClientRects().length && el.textContent.trim()===tech);
            const selected = labels.some(el=>el.closest('.border-sky-700.border-2'));
            const heads = [...document.querySelectorAll('body *')].filter(el=>
                !el.children.length && /^(busy|free) windows?$/i.test(el.textContent.trim())
                && el.getClientRects().length);
            if (heads.length!==2) return null;
            const busy=heads.find(e=>/^busy/i.test(e.textContent.trim()));
            const free=heads.find(e=>/^free/i.test(e.textContent.trim()));
            if (!busy || !free) return null;
            const before=document.body.innerText.split(/BUSY WINDOWS/i)[0].trim().split('\n');
            const owner=before.slice(-4).some(s=>s.trim()===tech);
            return {selected:selected && owner, text:[busy,free].map(e=>e.parentElement.innerText).join('\n')};
        """,tech)
        if not snapshot:
            stable=None
            return False
        seen=True
        if not snapshot["selected"]:
            stable=None
            return False
        rows=parse_windows(snapshot["text"])
        if rows != stable:
            stable, start = rows, time.monotonic()
        if rows and time.monotonic() - start >= 0.45:
            if not same_date(value(b.one("#smartAssignDate")), day):
                raise Problem("DATE_CHANGED", "Smart Assign date changed.")
            return rows

    try:
        return b.wait(read, timeout)
    except NoSuchWindowException:
        raise Problem("TAB_MISSING", "Availability tab closed.", category="CONTEXT")
    except TimeoutException:
        raise Problem(
            "LOADING_TIMEOUT" if seen else "UNRECOGNIZED_PAGE",
            "No complete Smart Assign results. Try again.",
        )
    except WebDriverException:
        raise Problem("SCRAPE_FAILED", "Could not read Smart Assign.")


def display(pair):
    return " - ".join(f"{(n//60)%12 or 12}:{n%60:02} {'PM' if n>=720 else 'AM'}" for n in pair)


def available_slots(rows, cutoff, tech, day):
    """Intersect the selected day's dispatch rules with verified Smart Assign hours."""
    if tech not in AVAILABILITY_TECHS:
        raise Problem("TECH_NOT_FOUND", "Choose an active technician.")
    weekday = datetime.strptime(day, "%m/%d/%Y").weekday()
    earliest = 11 if tech in ("George Muradi", "Sharif Aa") else 9
    latest = 15 if tech == "Emin Mammad" and weekday < 4 else 18
    slots = []
    for start_hour, end_hour in AVAILABLE_TIMEFRAMES:
        if not earliest <= start_hour <= latest:
            continue
        start, end = start_hour * 60, end_hour * 60
        if start < cutoff:
            continue
        # Adjacent bookings are allowed, even a partial overlap is not.
        if any(start < finish and end > begin for begin, finish in rows["busy"]):
            continue
        if any(begin <= start and end <= finish for begin, finish in rows["free"]):
            slots.append(display((start, end)))
    return slots


def run(w, p):
    b = w.browser
    tech = p.get("tech")
    if p["mode"] == "maps":
        url = "https://www.google.com/maps?q=" + p["zip"] + "&z=12&hl=en"
        w.step(2, "Open Maps", "Maps", lambda: b.open(url))
        tech = w.step(
            3, "Pick technician on Maps", "Selected technician", lambda: inject_picker_and_wait(b), 1
        )
    w.step(2, "Open Smart Assign", SMART_ASSIGN_URL, lambda: b.open(SMART_ASSIGN_URL))
    w.step(5,"Load schedule","Ready",lambda: "Ready" if b.one("#smartAssignDate",15) else None,1)
    w.step(5, "Availability date", p["day"], lambda: fill_date(b, "#smartAssignDate", p["day"]))

    def select():
        if not click_technician(b, tech):
            raise Problem("TECH_NOT_FOUND", "Could not select the requested technician.")
        return tech

    w.step(5, "Select technician", tech, select)
    rows = w.step(
        6,
        "Read available windows",
        "Explicit results",
        lambda: scrape_busy_windows(b, tech, p["day"]),
        1,
    )
    today = datetime.now(CENTRAL)
    cutoff = today.hour * 60 + today.minute if p["day"] == today.strftime("%m/%d/%Y") else -1
    free = available_slots(rows, cutoff, tech, p["day"])
    with w.edit() as j:
        j["checks"]["availability"] = dict(
            request=w.id,
            tech=tech,
            zip=p.get("zip", ""),
            day=p["day"],
            free_windows=free,
            busy_display=[display(x) for x in rows["busy"]],
        )
