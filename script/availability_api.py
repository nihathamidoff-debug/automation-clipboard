"""
availability_api.py — triggered by the Fetch Availability button.
SPEED OPTIMIZED v3: fastest polling, aggressive timings, self-cleaning tabs.
"""

import os
import sys
import time
import json
from datetime import datetime

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait, Select
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException,
    NoSuchElementException,
    StaleElementReferenceException,
)


DEBUGGER_ADDRESS = "127.0.0.1:9222"
WAIT_TIMEOUT     = 10
FAST_POLL        = 0.02        # ⚡ 0.03 → 0.02 (ultra-fast)
GOOGLE_MAPS_URL  = "https://www.google.com/maps"
SMART_ASSIGN_URL = "https://saas.solutionappliancesrepair.com/smart-assign"
LAUNCHER_DIR = os.path.dirname(os.path.abspath(__file__))
FREE_WINDOWS_FILE = os.path.join(LAUNCHER_DIR, "free_windows.json")

WAIT_IGNORED_EXCEPTIONS = (
    NoSuchElementException,
    StaleElementReferenceException,
    AttributeError,
)

AVAILABLE_TIMEFRAMES = [
    "9-12", "10-1", "11-2", "12-3", "1-4", "2-5",
    "3-5", "4-7", "5-8", "6-8", "7-9"
]

TECHNICIANS = [
    "Emin Mammad",
    "George Muradi",
    "Sharif Aa",
    "Edem Sary",
]

ENV_ZIP      = os.environ.get("SMART_ZIP", "").strip()
ENV_DATE     = os.environ.get("SMART_DATE", "").strip()
ENV_MODE     = os.environ.get("SMART_MODE", "maps").strip().lower()
ENV_TECH     = os.environ.get("SMART_TECH", "").strip()
ENV_IS_TODAY = os.environ.get("SMART_IS_TODAY", "false").strip().lower() == "true"


# ---------- tab helpers ----------
def switch_to_tab_with_id(driver, element_id):
    for handle in driver.window_handles:
        driver.switch_to.window(handle)
        try:
            driver.find_element(By.ID, element_id)
            return handle
        except NoSuchElementException:
            continue
    return None


def bring_to_front(driver, handle):
    try:
        driver.switch_to.window(handle)
        driver.execute_cdp_cmd("Page.bringToFront", {})
    except Exception:
        pass


def open_new_tab(driver, url):
    try:
        driver.switch_to.new_window('tab')
    except Exception:
        old = set(driver.window_handles)
        driver.execute_script("window.open('about:blank', '_blank');")
        new = set(driver.window_handles) - old
        if not new:
            return None
        driver.switch_to.window(new.pop())

    handle = driver.current_window_handle
    if url:
        driver.get(url)
    return handle


# ---------- read inputs ----------
def get_inputs(driver):
    if ENV_MODE == "direct" and ENV_TECH:
        date_val = ENV_DATE or datetime.now().strftime("%m/%d/%Y")
        print(f"✓ Direct tech mode: tech={ENV_TECH}, date={date_val}")
        return ENV_ZIP, date_val, "direct", ENV_TECH

    if ENV_ZIP:
        print(f"✓ Zip from env: {ENV_ZIP}")
        return ENV_ZIP, ENV_DATE, ENV_MODE, ENV_TECH

    print("⚠ No env vars — reading clipboard DOM")
    handle = switch_to_tab_with_id(driver, "firstName")
    if handle is None:
        print("✗ Clipboard tab not found")
        sys.exit(1)
    driver.switch_to.window(handle)

    try:
        box = WebDriverWait(driver, 5, poll_frequency=FAST_POLL, ignored_exceptions=WAIT_IGNORED_EXCEPTIONS).until(
            EC.presence_of_element_located((By.ID, "mapsSearchInput"))
        )
        zip_val = (box.get_attribute("value") or "").strip()
    except TimeoutException:
        zip_val = driver.find_element(By.ID, "address").get_attribute("value").strip()

    if not zip_val:
        print("✗ Zip is empty")
        sys.exit(1)

    today = datetime.now().strftime("%m/%d/%Y")
    return zip_val, today, "maps", ""


# ---------- maps (FAST) ----------
def open_maps_and_search(driver, query, zoom_level=12):
    from urllib.parse import quote_plus

    print(f"\n--- Opening Google Maps for: {query} (zoom={zoom_level}) ---")
    url = f"https://www.google.com/maps?q={quote_plus(query)}&z={zoom_level}&hl=en"
    handle = open_new_tab(driver, url)
    if not handle:
        print("✗ Could not open new tab")
        sys.exit(1)

    # ⚡ 1.5s max — just enough for the canvas to exist
    try:
        WebDriverWait(driver, 1.5, poll_frequency=FAST_POLL, ignored_exceptions=WAIT_IGNORED_EXCEPTIONS).until(
            lambda d: d.find_elements(By.ID, "scene") or d.find_elements(By.TAG_NAME, "canvas")
        )
    except TimeoutException:
        pass

    # ⚡ Consent — try direct click, ignore if fails
    for xp in [
        "//button[.//span[contains(text(),'Accept all')]]",
        "//button[contains(.,'Accept all')]",
    ]:
        try:
            els = driver.find_elements(By.XPATH, xp)
            if els:
                els[0].click()
                break
        except Exception:
            pass

    return handle


# ---------- pick tech ----------
def inject_picker_and_wait(driver, handle):
    print("\n--- Injecting tech picker (press 1-5) ---")
    try:
        bring_to_front(driver, handle)
    except Exception:
        pass

    # ⚡ Wait for body to exist before injecting
    try:
        WebDriverWait(driver, 3, poll_frequency=FAST_POLL, ignored_exceptions=WAIT_IGNORED_EXCEPTIONS).until(
            lambda d: d.execute_script("return !!(document.body && document.body.children.length)")
        )
    except TimeoutException:
        pass

    js = """
    (function() {
        const old = document.getElementById('tech-picker-panel');
        if (old) old.remove();
        const techs = __TECHS__;

        const p = document.createElement('div');
        p.id = 'tech-picker-panel';
        p.style.cssText = 'position:fixed;top:20px;right:20px;background:#111827;border:2px solid #60a5fa;border-radius:12px;padding:12px;z-index:2147483647;box-shadow:0 10px 30px rgba(0,0,0,0.6);font-family:Arial,sans-serif;min-width:240px;';

        const t = document.createElement('div');
        t.innerText = 'Pick a technician  (press 1-5)';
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
    """.replace("__TECHS__", json.dumps(TECHNICIANS))

    driver.execute_script(js)
    print("✓ Picker injected — press 1-5…")

    # ⚡ Poll every 20ms for max responsiveness
    selected = None
    while selected is None:
        try:
            selected = driver.execute_script("return window.__selectedTech || null;")
            if not selected:
                panel_exists = driver.execute_script("return !!document.getElementById('tech-picker-panel');")
                if not panel_exists:
                    driver.execute_script(js)
        except Exception:
            selected = None
        if selected is None:
            time.sleep(0.02)

    print(f"✓ You picked: {selected}")
    return selected


# ---------- date ----------
def fill_smart_assign_date(driver, date_str):
    parts = date_str.split("/") if date_str else []
    if len(parts) == 3:
        try:
            mm, dd, yyyy = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            now = datetime.now()
            mm, dd, yyyy = now.month, now.day, now.year
    else:
        now = datetime.now()
        mm, dd, yyyy = now.month, now.day, now.year

    mdy = f"{mm:02d}/{dd:02d}/{yyyy}"

    print(f"\n--- Setting #smartAssignDate = {mdy} ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=FAST_POLL, ignored_exceptions=WAIT_IGNORED_EXCEPTIONS)
    field = wait.until(EC.element_to_be_clickable((By.ID, "smartAssignDate")))
    driver.execute_script("arguments[0].scrollIntoView({block:'center'});", field)

    input_type = (field.get_attribute("type") or "").lower()

    if input_type == "date":
        driver.execute_script("""
            const el = arguments[0];
            el.valueAsDate = new Date(Date.UTC(arguments[1], arguments[2] - 1, arguments[3]));
            el.dispatchEvent(new Event('input',  { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
            el.dispatchEvent(new Event('blur',   { bubbles: true }));
        """, field, yyyy, mm, dd)
        print(f"✓ Date set (native)")
    else:
        field.click()
        ActionChains(driver).key_down(Keys.CONTROL).send_keys("a").key_up(Keys.CONTROL).perform()
        field.send_keys(Keys.DELETE)
        field.send_keys(mdy)
        field.send_keys(Keys.TAB)
        print(f"✓ Date set (text input)")

    driver.execute_script("document.body.click();")


# ---------- click technician (FAST) ----------
def click_technician(driver, tech_name):
    print(f"\n--- Clicking tech '{tech_name}' ---")

    # ⚡ Combined XPath, 1.0s timeout
    full_xpath = (
        f"//*[normalize-space(text())='{tech_name}' or "
        f"contains(normalize-space(text()), '{tech_name}')]"
    )
    try:
        el = WebDriverWait(driver, 1.0, poll_frequency=FAST_POLL, ignored_exceptions=WAIT_IGNORED_EXCEPTIONS).until(
            EC.element_to_be_clickable((By.XPATH, full_xpath))
        )
        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
        try: el.click()
        except Exception: driver.execute_script("arguments[0].click();", el)
        print(f"✓ Clicked '{tech_name}'")
        return True
    except TimeoutException:
        pass

    # Fallback: first word only
    first = tech_name.split()[0]
    fallback_xpath = (
        f"//*[normalize-space(text())='{first}' or "
        f"contains(normalize-space(text()), '{first}')]"
    )
    try:
        el = WebDriverWait(driver, 1.0, poll_frequency=FAST_POLL, ignored_exceptions=WAIT_IGNORED_EXCEPTIONS).until(
            EC.element_to_be_clickable((By.XPATH, fallback_xpath))
        )
        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
        try: el.click()
        except Exception: driver.execute_script("arguments[0].click();", el)
        print(f"✓ Clicked '{first}' (fallback)")
        return True
    except TimeoutException:
        pass

    print(f"✗ Tech not found")
    return False


# ---------- parsing ----------
def normalize_window(s):
    import re
    m = re.match(
        r"(\d{1,2}):?\d*\s*(AM|PM)?\s*-\s*(\d{1,2}):?\d*\s*(AM|PM)?",
        s.strip(), re.IGNORECASE
    )
    if not m:
        return None
    return f"{int(m.group(1))}-{int(m.group(3))}"


def fmt_display(tf):
    a, b = tf.split("-")
    a_h, b_h = int(a), int(b)
    if 1 <= a_h <= 7: a_ampm = "PM"
    elif a_h == 12:   a_ampm = "PM"
    else:             a_ampm = "AM"
    b_ampm = "PM"
    return f"{a_h}:00 {a_ampm} - {b_h}:00 {b_ampm}"


def timeframe_start_hour(tf):
    a = int(tf.split("-")[0])
    if 1 <= a <= 7:
        return a + 12
    return a


def filter_future_windows(timeframes, now_hour):
    return [tf for tf in timeframes if timeframe_start_hour(tf) >= now_hour]


# ---------- SCRAPE (FAST — 0.10s poll, 15 retries → max 1.5s) ----------
def scrape_busy_windows(driver, target_handle, max_retries=15, poll_interval=0.10):
    """
    Poll for busy windows — reads ONLY from the specific tab handle
    that we just navigated to. No global search.
    """
    import re
    timeRe = re.compile(
        r'^\d{1,2}(?::\d{2})?\s*(?:AM|PM)\s*-\s*\d{1,2}(?::\d{2})?\s*(?:AM|PM)$',
        re.I
    )

    try:
        driver.switch_to.window(target_handle)
    except Exception:
        print("  ⚠ Target tab no longer exists")
        return []

    for attempt in range(max_retries):
        try:
            txt = driver.execute_script(
                "return (document.body && document.body.innerText) ? document.body.innerText : '';"
            ) or ""
        except Exception:
            time.sleep(poll_interval)
            continue

        if len(txt) >= 50:
            lines = [l.strip() for l in txt.split("\n") if l.strip()]
            mode = None
            busy = []
            free = []

            for line in lines:
                low = line.lower()
                if low in ("busy windows", "busy window"):
                    mode = "busy"
                    continue
                if low in ("free windows", "free window"):
                    mode = "free"
                    continue
                if timeRe.match(line):
                    if mode == "busy":
                        busy.append(line)
                    elif mode == "free":
                        free.append(line)

            if busy:
                print(f"  [scrape {attempt+1}] ✓ BUSY: {busy}")
                return busy

            if free and attempt >= 2:
                print(f"  [scrape {attempt+1}] ✓ Day fully free")
                return []

        time.sleep(poll_interval)

    print("  ⚠ Could not scrape busy windows")
    return []


# ---------- write result ----------
def write_free_windows(busy_raw, tech_name):
    busy_norm = set()
    for w in busy_raw:
        n = normalize_window(w)
        if n:
            busy_norm.add(n)

    free_norm = [tf for tf in AVAILABLE_TIMEFRAMES if tf not in busy_norm]

    if ENV_IS_TODAY:
        now_hour = datetime.now().hour
        before = len(free_norm)
        free_norm = filter_future_windows(free_norm, now_hour)
        print(f"  [today-filter] now={now_hour:02d}:xx  kept {len(free_norm)}/{before}")

    free_display = [fmt_display(tf) for tf in free_norm]
    busy_sorted  = sorted(busy_norm, key=timeframe_start_hour)
    busy_display = [fmt_display(tf) for tf in busy_sorted]

    payload = {
        "status": "ready",
        "tech": tech_name,
        "is_today": ENV_IS_TODAY,
        "busy_windows": busy_sorted,
        "busy_display": busy_display,
        "free_windows": free_display,
        "free_raw": free_norm,
    }

    try:
        with open(FREE_WINDOWS_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        print(f"✓ Wrote {FREE_WINDOWS_FILE}")
    except Exception as e:
        print(f"✗ Failed to write: {e}")


# ---------- main ----------
def main():
    print("=" * 60)
    print("Availability / Smart Assign flow (FAST v3)")
    print("=" * 60)

    try:
        if os.path.exists(FREE_WINDOWS_FILE):
            os.remove(FREE_WINDOWS_FILE)
    except Exception:
        pass

    opts = webdriver.ChromeOptions()
    opts.add_experimental_option("debuggerAddress", DEBUGGER_ADDRESS)

    driver = None
    try:
        driver = webdriver.Chrome(options=opts)
        # ⚡ Hard timeouts so nothing hangs forever
        try:
            driver.set_page_load_timeout(12)
            driver.set_script_timeout(15)
        except Exception:
            pass
        print("✓ Connected to Chrome\n")

        # ⚡ Close any leftover smart-assign tabs from previous runs
        try:
            original_handle = driver.current_window_handle
            to_close = []
            for h in driver.window_handles:
                try:
                    driver.switch_to.window(h)
                    u = driver.current_url or ""
                    if "smart-assign" in u:
                        to_close.append(h)
                except Exception:
                    continue
            for h in to_close:
                try:
                    driver.switch_to.window(h)
                    driver.close()
                    print("✓ Closed leftover smart-assign tab")
                except Exception:
                    pass
            driver.switch_to.window(original_handle)
        except Exception:
            pass

        # ── 1. Find clipboard tab ──
        clipboard_handle = switch_to_tab_with_id(driver, "firstName")

        # ── 2. Read inputs ──
        zip_val, date_val, mode, tech_val = get_inputs(driver)

        # ── 3 & 4. Direct Tech Mode vs Google Maps Mode ──
        if mode == "direct" and tech_val:
            chosen = tech_val
            print(f"\n--- Direct mode: skipping Google Maps, opening Smart Assign for '{chosen}' ---")
            maps_handle = open_new_tab(driver, None)
            if not maps_handle:
                print("✗ Could not open new tab for Smart Assign")
                sys.exit(1)
        else:
            maps_handle = open_maps_and_search(driver, zip_val)
            chosen = inject_picker_and_wait(driver, maps_handle)

        # ── 5. Return user to clipboard ──
        if clipboard_handle:
            try:
                bring_to_front(driver, clipboard_handle)
                print("✓ User returned to clipboard")
            except Exception:
                pass

        # ── 6. Background: navigate to /smart-assign (non-blocking) ──
        print("\n--- Background: navigating to /smart-assign ---")
        try:
            driver.switch_to.window(maps_handle)
        except Exception:
            pass

        try:
            driver.get(SMART_ASSIGN_URL)
        except Exception:
            # Some page transitions can outlive the page-load timeout.
            try:
                driver.execute_script(
                    f"window.location.replace('{SMART_ASSIGN_URL}');"
                )
            except Exception as navigation_error:
                raise RuntimeError(
                    f"Could not navigate to Smart Assign: {navigation_error}"
                )

        try:
            WebDriverWait(
                driver,
                WAIT_TIMEOUT,
                poll_frequency=FAST_POLL,
                ignored_exceptions=WAIT_IGNORED_EXCEPTIONS,
            ).until(
                lambda d: "smart-assign" in (d.current_url or "").lower()
            )
        except TimeoutException:
            raise RuntimeError(
                f"Smart Assign did not load. Current URL: {driver.current_url}"
            )

        # ── 7. Fill date ──
        fill_smart_assign_date(driver, date_val)

        # ── 8. Click technician ──
        click_technician(driver, chosen)

        # ── 9. Scrape busy windows ──
        print("\n--- Reading busy windows (background) ---")
        busy_raw = scrape_busy_windows(driver, maps_handle, max_retries=15, poll_interval=0.10)
        print(f"  Busy raw: {busy_raw}")
        write_free_windows(busy_raw, chosen)

        # ── 10. Return to clipboard ──
        if clipboard_handle:
            try:
                bring_to_front(driver, clipboard_handle)
            except Exception:
                pass

        print("\n" + "=" * 60)
        print("✅ DONE")
        print("=" * 60)

    except Exception as e:
        import traceback
        print(f"\n❌ Error: {e}")
        traceback.print_exc()
        try:
            with open(FREE_WINDOWS_FILE, "w", encoding="utf-8") as f:
                json.dump({"status": "error", "message": str(e)}, f)
        except Exception:
            pass
    finally:
        print("\nScript finished.")


if __name__ == "__main__":
    main()
