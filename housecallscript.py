import re
import time
import sys
from datetime import datetime, timedelta
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait, Select
from selenium.webdriver.support import expected_conditions as EC


HOUSECALL_NEW_JOB_URL = "https://pro.housecallpro.com/app/jobs/new"

# Toggle flags:
# Set SAVE_HOUSECALL_JOB = True when you want it to click the Save button in Housecall Pro.
SAVE_HOUSECALL_JOB = False
# Set CONTINUE_TO_CLIPBOARD_AND_RUN = True to return to Clipboard -> History -> restore -> click RUN.
CONTINUE_TO_CLIPBOARD_AND_RUN = True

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


def show_toast(driver, message, duration=3000):
    """Display a temporary, non-intercepting notification toast on the active page."""
    try:
        driver.execute_script(
            f"""
            var toast = document.createElement('div');
            toast.textContent = {repr(message)};
            toast.style.position = 'fixed';
            toast.style.bottom = '20px';
            toast.style.left = '50%';
            toast.style.transform = 'translateX(-50%)';
            toast.style.backgroundColor = '#333';
            toast.style.color = '#fff';
            toast.style.padding = '10px 24px';
            toast.style.borderRadius = '8px';
            toast.style.zIndex = '10000';
            toast.style.fontSize = '16px';
            toast.style.fontFamily = 'Arial, sans-serif';
            toast.style.boxShadow = '0 4px 12px rgba(0,0,0,0.3)';
            toast.style.pointerEvents = 'none';
            document.body.appendChild(toast);
            setTimeout(function() {{
                if (toast && toast.parentNode) {{
                    toast.parentNode.removeChild(toast);
                }}
            }}, {int(duration)});
            """
        )
    except Exception:
        pass


def mask_sensitive(val):
    """Mask phone/email values so full sensitive strings are not printed to logs."""
    s = (val or "").strip()
    if not s:
        return "(empty)"
    if len(s) <= 4:
        return "***"
    return f"{s[:2]}***{s[-2:]}"


def calculate_target_date(day_selection):
    """Convert clipboard day selection ('Today', 'Tomorrow', 'Monday', etc.) into MM/DD/YYYY."""
    today = datetime.now()
    selection = (day_selection or "").strip()

    if selection.lower() == "today" or not selection:
        target = today
    elif selection.lower() == "tomorrow":
        target = today + timedelta(days=1)
    else:
        days_of_week = {
            "monday": 0,
            "tuesday": 1,
            "wednesday": 2,
            "thursday": 3,
            "friday": 4,
            "saturday": 5,
            "sunday": 6,
        }
        target_weekday = days_of_week.get(selection.lower())
        if target_weekday is not None:
            current_weekday = today.weekday()
            days_ahead = target_weekday - current_weekday
            if days_ahead <= 0:
                days_ahead += 7
            target = today + timedelta(days=days_ahead)
        else:
            target = today

    return target.strftime("%m/%d/%Y")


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


def step1_read_clipboard(driver):
    """
    Switch to the Service Clipboard tab, extract all relevant fields
    using the exact same clipboard DOM structure as script.py, and quick-save
    the appointment into History so it can be restored later.
    """
    print("\n" + "=" * 60)
    print("STEP 1: Reading data from Service Clipboard...")
    print("=" * 60)

    clipboard_Found = False
    for handle in driver.window_handles:
        driver.switch_to.window(handle)
        try:
            if len(driver.find_elements(By.ID, "firstName")) > 0:
                clipboard_Found = True
                break
        except Exception:
            continue

    if not clipboard_Found:
        print("ERROR: Could not find the Service Clipboard tab in Chrome!")
        sys.exit(1)

    show_toast(driver, "Reading data for Housecall Pro...")

    data = {}
    data["clipboardHandle"] = driver.current_window_handle
    data["clipboardUrl"] = driver.current_url
    data["firstName"] = (driver.find_element(By.ID, "firstName").get_attribute("value") or "").strip()
    data["lastName"] = (driver.find_element(By.ID, "lastName").get_attribute("value") or "").strip()
    data["fullName"] = f"{data['firstName']} {data['lastName']}".strip()
    data["email"] = (driver.find_element(By.ID, "emailInput").get_attribute("value") or "").strip()
    data["phone"] = (driver.find_element(By.ID, "phoneInput").get_attribute("value") or "").strip()
    data["address"] = (driver.find_element(By.ID, "address").get_attribute("value") or "").strip()
    data["deviceProblem"] = (driver.find_element(By.ID, "deviceProblem").get_attribute("value") or "").strip()
    data["note"] = (driver.find_element(By.ID, "note").get_attribute("value") or "").strip()
    data["serviceType"] = (driver.find_element(By.ID, "serviceType").get_attribute("value") or "").strip()
    data["sc"] = (driver.find_element(By.ID, "sc").get_attribute("value") or "").strip()

    try:
        tech_val = driver.execute_script(
            "return typeof window.getTechForSelenium === 'function' ? window.getTechForSelenium() : document.getElementById('techSelect').value;"
        )
        data["tech"] = (tech_val or "").strip()
    except Exception:
        data["tech"] = (driver.find_element(By.ID, "techSelect").get_attribute("value") or "").strip()

    data["startTime"] = (driver.find_element(By.ID, "startTime").get_attribute("value") or "").strip()
    data["endTime"] = (driver.find_element(By.ID, "endTime").get_attribute("value") or "").strip()

    day_select_val = "Today"
    try:
        day_el = driver.find_element(By.ID, "daySelect")
        day_select_val = (day_el.get_attribute("value") or "Today").strip()
    except Exception:
        pass

    data["daySelectRaw"] = day_select_val
    data["scheduledDate"] = calculate_target_date(day_select_val)

    brand, appliance, issue_without_brand = parse_brand_appliance_issue(data["deviceProblem"])
    data["brand"] = brand
    data["appliance"] = appliance
    data["issueWithoutBrand"] = issue_without_brand

    print(f"  First Name     : {data['firstName']}")
    print(f"  Last Name      : {data['lastName']}")
    print(f"  Phone          : {mask_sensitive(data['phone'])}")
    print(f"  Email          : {mask_sensitive(data['email'])}")
    print(f"  Address        : {data['address']}")
    print(f"  Scheduled Date : {data['scheduledDate']} ({data['daySelectRaw']})")
    print(f"  Time Window    : {data['startTime']} - {data['endTime']}")
    print(f"  Brand          : {data['brand']}")
    print(f"  Pure Appliance : {data['appliance']}")
    print(f"  Issue (no brd) : {data['issueWithoutBrand']}")
    print(f"  Service Price  : {data['sc']}")
    print(f"  Additional Note: {'Yes' if data['note'] else 'None'}")

    # Perform Quick Save + Copy All + Clear on the clipboard (same as script.py)
    # so the appointment is saved as the first item in History.
    try:
        save_btn = driver.find_element(By.ID, "quickSaveBtn")
        driver.execute_script("arguments[0].click();", save_btn)
        print("  ✓ quickSaveBtn clicked (saved to History).")
    except Exception as e:
        print(f"  ⚠ quickSaveBtn warning: {e}")

    try:
        copy_all_btn = driver.find_element(By.ID, "copyAllBtn")
        driver.execute_script("arguments[0].click();", copy_all_btn)
        print("  ✓ copyAllBtn clicked.")
    except Exception as e:
        print(f"  ⚠ copyAllBtn warning: {e}")

    try:
        clear_btn = driver.find_element(By.ID, "clearOnlyBtn")
        driver.execute_script("arguments[0].click();", clear_btn)
        print("  ✓ clearOnlyBtn clicked.")
    except Exception as e:
        print(f"  ⚠ clearOnlyBtn warning: {e}")

    time.sleep(0.3)
    return data


def set_react_value(driver, element, value):
    """
    Reliably set the value of a React controlled input or textarea and dispatch
    'input' and 'change' events so React state updates immediately.
    """
    driver.execute_script(
        """
        const el = arguments[0];
        const val = arguments[1];
        const tag = (el.tagName || '').toUpperCase();
        const proto = tag === 'TEXTAREA'
            ? window.HTMLTextAreaElement.prototype
            : window.HTMLInputElement.prototype;
        const nativeSetter = Object.getOwnPropertyDescriptor(proto, 'value');
        if (nativeSetter && nativeSetter.set) {
            nativeSetter.set.call(el, val);
        } else {
            el.value = val;
        }
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
        """,
        element,
        value,
    )


def clear_and_type(driver, element, text, use_send_keys=True):
    """Focus element, clear any existing content thoroughly, and enter text."""
    try:
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
    except Exception:
        pass
    try:
        element.click()
    except Exception:
        driver.execute_script("arguments[0].click();", element)
    time.sleep(0.1)

    try:
        element.send_keys(Keys.CONTROL + "a")
        element.send_keys(Keys.BACK_SPACE)
    except Exception:
        pass

    try:
        element.clear()
    except Exception:
        pass

    if use_send_keys:
        set_react_value(driver, element, "")
        element.send_keys(text)
        driver.execute_script(
            "arguments[0].dispatchEvent(new Event('input', { bubbles: true }));"
            "arguments[0].dispatchEvent(new Event('change', { bubbles: true }));",
            element,
        )
    else:
        set_react_value(driver, element, text)


def find_element_with_fallbacks(driver, locators, timeout=8):
    """
    Try the primary locator first; if not found within a short wait, try fallback locators.
    Returns the first visible/interactable WebElement found.
    """
    end_time = time.time() + timeout
    while time.time() < end_time:
        for by, selector in locators:
            try:
                elements = driver.find_elements(by, selector)
                for el in elements:
                    if el.is_displayed():
                        return el
            except Exception:
                continue
        time.sleep(0.25)
    raise TimeoutError(f"Could not locate element using any of: {locators}")


def step2_open_housecall_new_job(driver, clipboard_handle=None):
    """
    Navigate to https://pro.housecallpro.com/app/jobs/new in a Housecall Pro tab
    (or a new tab so the Service Clipboard tab stays open).
    """
    print("\n" + "=" * 60)
    print(f"STEP 2: Opening {HOUSECALL_NEW_JOB_URL} ...")
    print("=" * 60)

    target_handle = None
    for handle in driver.window_handles:
        if clipboard_handle and handle == clipboard_handle:
            continue
        driver.switch_to.window(handle)
        try:
            if "pro.housecallpro.com" in (driver.current_url or ""):
                target_handle = handle
                break
        except Exception:
            continue

    if target_handle:
        driver.switch_to.window(target_handle)
        driver.get(HOUSECALL_NEW_JOB_URL)
    else:
        driver.switch_to.new_window("tab")
        driver.get(HOUSECALL_NEW_JOB_URL)

    WebDriverWait(driver, 25).until(
        lambda d: d.execute_script("return document.readyState") == "complete"
    )
    time.sleep(2.0)
    print(f"  Loaded URL: {driver.current_url}")


def step3_click_new_customer(driver):
    """Wait for the New Job page to settle and click the '+ New customer' button."""
    print("\n" + "=" * 60)
    print("STEP 3: Clicking 'New customer'...")
    print("=" * 60)

    new_customer_locators = [
        (By.XPATH, "//button[contains(., 'New customer')]"),
        (By.XPATH, "//*[@role='button' and contains(., 'New customer')]"),
        (By.XPATH, "//*[contains(text(), 'New customer')]/ancestor-or-self::button[1]"),
        (By.XPATH, "//*[contains(text(), 'New customer')]"),
    ]

    btn = find_element_with_fallbacks(driver, new_customer_locators, timeout=15)
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", btn)
    time.sleep(0.3)
    try:
        btn.click()
    except Exception:
        driver.execute_script("arguments[0].click();", btn)

    # Wait until the customer dialog First Name input is visible
    WebDriverWait(driver, 12).until(
        EC.visibility_of_element_located((By.ID, "customer-dialog-first-name"))
    )
    time.sleep(0.4)
    print("  ✓ 'New customer' dialog opened.")


def step4_fill_customer_info(driver, data):
    """
    Fill First Name, Last Name, Phone Number, Email (optional), and Street Address
    inside the New Customer dialog.
    """
    print("\n" + "=" * 60)
    print("STEP 4: Filling Customer Information...")
    print("=" * 60)

    # 1. First name -> id="customer-dialog-first-name"
    first_name_el = find_element_with_fallbacks(
        driver,
        [(By.ID, "customer-dialog-first-name")],
        timeout=8,
    )
    clear_and_type(driver, first_name_el, data["firstName"])
    print("  ✓ First name entered.")
    time.sleep(0.2)

    # 2. Last name -> id=":rg6:" (with fallback for dynamic MUI IDs)
    last_name_el = find_element_with_fallbacks(
        driver,
        [
            (By.ID, ":rg6:"),
            (By.ID, "customer-dialog-last-name"),
            (By.XPATH, "//div[@role='dialog']//input[@name='last_name' or @placeholder='Last name' or contains(@id, 'last-name')]"),
            (By.XPATH, "//div[@role='dialog']//label[contains(., 'Last name')]/following::input[1]"),
            (By.XPATH, "//input[@name='last_name' or @placeholder='Last name']"),
        ],
        timeout=8,
    )
    clear_and_type(driver, last_name_el, data["lastName"])
    print("  ✓ Last name entered.")
    time.sleep(0.2)

    # 3. Phone number -> id=":rg8:" (with fallback for dynamic MUI IDs)
    phone_el = find_element_with_fallbacks(
        driver,
        [
            (By.ID, ":rg8:"),
            (By.ID, "customer-dialog-mobile-number"),
            (By.XPATH, "//div[@role='dialog']//input[@name='mobile_number' or @name='phone' or @type='tel' or contains(@placeholder, 'Mobile') or contains(@placeholder, 'Phone')]"),
            (By.XPATH, "//div[@role='dialog']//label[contains(., 'Mobile') or contains(., 'Phone')]/following::input[1]"),
            (By.XPATH, "//input[@name='mobile_number' or @type='tel']"),
        ],
        timeout=8,
    )
    clear_and_type(driver, phone_el, data["phone"])
    print(f"  ✓ Phone number entered ({mask_sensitive(data['phone'])}).")
    time.sleep(0.2)

    # 4. Email (optional) -> id=":rgb:" (skip cleanly if empty)
    if data.get("email"):
        try:
            email_el = find_element_with_fallbacks(
                driver,
                [
                    (By.ID, ":rgb:"),
                    (By.ID, "customer-dialog-email"),
                    (By.XPATH, "//div[@role='dialog']//input[@name='email' or @type='email' or contains(@placeholder, 'Email')]"),
                    (By.XPATH, "//div[@role='dialog']//label[contains(., 'Email')]/following::input[1]"),
                    (By.XPATH, "//input[@name='email' or @type='email']"),
                ],
                timeout=6,
            )
            clear_and_type(driver, email_el, data["email"])
            print(f"  ✓ Email entered ({mask_sensitive(data['email'])}).")
            time.sleep(0.2)
        except Exception as e:
            print(f"  ⚠ Could not fill optional email field: {e}")
    else:
        print("  - Email is empty in clipboard; skipping email field.")

    # 5. Street Address -> id="service_addresses[0].streetAutoComplete"
    addr_el = find_element_with_fallbacks(
        driver,
        [
            (By.ID, "service_addresses[0].streetAutoComplete"),
            (By.XPATH, "//input[contains(@id, 'streetAutoComplete') or contains(@name, 'streetAutoComplete')]"),
            (By.XPATH, "//div[@role='dialog']//label[contains(., 'Street') or contains(., 'Address')]/following::input[1]"),
        ],
        timeout=8,
    )
    clear_and_type(driver, addr_el, data["address"])
    print("  ✓ Street address typed; checking for autocomplete suggestions...")
    time.sleep(1.2)

    # Select first address autocomplete option if dropdown appears
    suggestion_clicked = False
    suggestion_locators = [
        (By.CSS_SELECTOR, ".pac-container .pac-item:first-child"),
        (By.XPATH, "//ul[@role='listbox']//li[1]"),
        (By.XPATH, "//*[@role='listbox']//*[@role='option'][1]"),
        (By.XPATH, "//div[contains(@class, 'autocomplete') or contains(@class, ' menu')]//li[1]"),
    ]
    for by, sel in suggestion_locators:
        try:
            items = driver.find_elements(by, sel)
            for item in items:
                if item.is_displayed():
                    try:
                        item.click()
                    except Exception:
                        driver.execute_script("arguments[0].click();", item)
                    suggestion_clicked = True
                    print("  ✓ Selected first address autocomplete suggestion.")
                    break
            if suggestion_clicked:
                break
        except Exception:
            continue

    if not suggestion_clicked:
        try:
            addr_el.send_keys(Keys.ARROW_DOWN)
            time.sleep(0.2)
            addr_el.send_keys(Keys.ENTER)
            print("  ✓ Confirmed address via keyboard (ArrowDown + Enter).")
        except Exception:
            pass

    time.sleep(0.6)

    # If the New Customer form is inside a modal dialog that has a 'Create' / 'Save' button
    # which must be clicked to return to the job creation page, click it now.
    try:
        dialog_submit_buttons = driver.find_elements(
            By.XPATH,
            "//div[@role='dialog']//button[contains(., 'Create') or contains(., 'Save') or @type='submit']",
        )
        for btn in dialog_submit_buttons:
            if btn.is_displayed() and btn.is_enabled():
                btn_text = (btn.text or "").strip()
                if btn_text.lower() not in ("cancel", "close"):
                    print(f"  Clicking customer dialog confirmation button: '{btn_text}'...")
                    try:
                        btn.click()
                    except Exception:
                        driver.execute_script("arguments[0].click();", btn)
                    time.sleep(1.0)
                    break
    except Exception:
        pass


def step5_select_appointment_date(driver, scheduled_date_str):
    """
    Open id="input-date" and select the exact appointment date from the clipboard.
    scheduled_date_str is in MM/DD/YYYY format (e.g. '11/14/2026').
    """
    print("\n" + "=" * 60)
    print(f"STEP 5: Selecting Appointment Date ({scheduled_date_str})...")
    print("=" * 60)

    target_dt = datetime.strptime(scheduled_date_str, "%m/%d/%Y")
    target_day = str(target_dt.day)
    target_month_name = target_dt.strftime("%B")  # e.g. 'November'
    target_month_short = target_dt.strftime("%b")  # e.g. 'Nov'

    date_input = find_element_with_fallbacks(
        driver,
        [
            (By.ID, "input-date"),
            (By.XPATH, "//input[@id='input-date' or contains(@placeholder, 'Date') or contains(@aria-label, 'Date')]"),
        ],
        timeout=12,
    )
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", date_input)
    time.sleep(0.2)
    try:
        date_input.click()
    except Exception:
        driver.execute_script("arguments[0].click();", date_input)
    time.sleep(0.5)

    # Check if a calendar picker popover/grid opened
    calendar_clicked = False
    try:
        for _ in range(3):
            headers = driver.find_elements(
                By.XPATH,
                "//*[contains(@class, 'MuiPickersCalendarHeader-label') or contains(@class, 'DayPicker-Caption') or contains(@class, 'react-datepicker__current-month')]",
            )
            visible_header_text = ""
            for h in headers:
                if h.is_displayed():
                    visible_header_text = (h.text or "").strip()
                    break
            if visible_header_text and (
                target_month_name.lower() not in visible_header_text.lower()
                and target_month_short.lower() not in visible_header_text.lower()
            ):
                next_btns = driver.find_elements(
                    By.XPATH,
                    "//button[@title='Next month' or @aria-label='Next month' or contains(@class, 'DayPicker-NavButton--next') or contains(@class, 'react-datepicker__navigation--next')]",
                )
                clicked_next = False
                for nb in next_btns:
                    if nb.is_displayed():
                        nb.click()
                        clicked_next = True
                        time.sleep(0.3)
                        break
                if not clicked_next:
                    break
            else:
                break

        day_xpaths = [
            f"//button[@role='gridcell' and not(@disabled) and not(contains(@class, 'outside')) and normalize-space(.)='{target_day}']",
            f"//div[@role='gridcell' and not(@aria-disabled='true') and not(contains(@class, 'outside')) and normalize-space(.)='{target_day}']",
            f"//*[contains(@class, 'MuiPickersDay-root') and not(contains(@class, 'Mui-disabled')) and not(contains(@class, 'MuiPickersDay-dayOutsideMonth')) and normalize-space(.)='{target_day}']",
        ]
        for xp in day_xpaths:
            day_els = driver.find_elements(By.XPATH, xp)
            for d_el in day_els:
                if d_el.is_displayed():
                    try:
                        d_el.click()
                    except Exception:
                        driver.execute_script("arguments[0].click();", d_el)
                    calendar_clicked = True
                    print(f"  ✓ Clicked day '{target_day}' in calendar picker.")
                    break
            if calendar_clicked:
                break
    except Exception:
        pass

    if not calendar_clicked:
        clear_and_type(driver, date_input, scheduled_date_str)
        try:
            date_input.send_keys(Keys.ENTER)
        except Exception:
            pass
        print(f"  ✓ Typed date '{scheduled_date_str}' into #input-date.")

    time.sleep(0.4)
    current_val = date_input.get_attribute("value") or ""
    print(f"  #input-date current value: {current_val}")


def normalize_time_str(t_str):
    """Normalize a time string like '09:00 AM' or '9:00 am' to '9:00am' for comparison."""
    s = (t_str or "").strip().lower().replace(" ", "")
    if s.startswith("0"):
        s = s[1:]
    return s


def select_housecall_time_field(driver, field_id, target_time_str, step_label):
    """
    Open a Housecall Pro time field (id="newStartDate" or id="newEndDate")
    and select the exact time from the clipboard.
    """
    print("\n" + "=" * 60)
    print(f"{step_label}: Selecting '{target_time_str}' in #{field_id}...")
    print("=" * 60)

    el = find_element_with_fallbacks(
        driver,
        [(By.ID, field_id)],
        timeout=10,
    )
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", el)
    time.sleep(0.2)

    tag_name = (el.tagName if hasattr(el, "tagName") else el.tag_name or "").lower()

    if tag_name == "select":
        sel = Select(el)
        target_norm = normalize_time_str(target_time_str)
        for opt in sel.options:
            if normalize_time_str(opt.text) == target_norm or normalize_time_str(opt.get_attribute("value")) == target_norm:
                sel.select_by_visible_text(opt.text)
                print(f"  ✓ Selected '{opt.text}' in native <select> #{field_id}.")
                return

    try:
        el.click()
    except Exception:
        driver.execute_script("arguments[0].click();", el)
    time.sleep(0.5)

    target_norm = normalize_time_str(target_time_str)

    option_xpaths = [
        "//ul[@role='listbox']//li",
        "//*[@role='listbox']//*[@role='option']",
        "//*[@role='option']",
        "//div[contains(@class, 'MuiPaper-root')]//li",
        "//div[contains(@class, 'menu')]//div[contains(@class, 'option')]",
    ]
    for xp in option_xpaths:
        try:
            opts = driver.find_elements(By.XPATH, xp)
            for opt in opts:
                if not opt.is_displayed():
                    continue
                opt_text = (opt.text or "").strip()
                if normalize_time_str(opt_text) == target_norm or (
                    target_norm and target_norm in normalize_time_str(opt_text)
                ):
                    driver.execute_script("arguments[0].scrollIntoView({block: 'nearest'});", opt)
                    try:
                        opt.click()
                    except Exception:
                        driver.execute_script("arguments[0].click();", opt)
                    print(f"  ✓ Clicked time option '{opt_text}' for #{field_id}.")
                    time.sleep(0.3)
                    return
        except Exception:
            continue

    try:
        clear_and_type(driver, el, target_time_str)
        el.send_keys(Keys.ENTER)
        print(f"  ✓ Typed time '{target_time_str}' into #{field_id}.")
    except Exception as e:
        print(f"  ⚠ Time field #{field_id} fallback warning: {e}")
    time.sleep(0.3)


def step8_add_service_and_select_appliance(driver, pure_appliance):
    """
    Click 'Add service' ([data-dd-action-name="line-items-add-service-row"] or text 'Add service'),
    then type ONLY the pure appliance type into the Service name field and click the first option.
    """
    print("\n" + "=" * 60)
    print(f"STEP 8: Adding Service & searching pure appliance '{pure_appliance}'...")
    print("=" * 60)

    add_service_locators = [
        (By.CSS_SELECTOR, '[data-dd-action-name="line-items-add-service-row"]'),
        (By.XPATH, "//*[@data-dd-action-name='line-items-add-service-row']"),
        (By.XPATH, "//button[contains(., 'Add service')]"),
        (By.XPATH, "//*[@role='button' and contains(., 'Add service')]"),
        (By.XPATH, "//*[normalize-space(text())='Add service']"),
    ]

    try:
        add_btn = find_element_with_fallbacks(driver, add_service_locators, timeout=10)
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", add_btn)
        time.sleep(0.2)
        try:
            add_btn.click()
        except Exception:
            driver.execute_script("arguments[0].click();", add_btn)
        print("  ✓ Clicked 'Add service'.")
        time.sleep(0.6)
    except Exception as e:
        print(f"  ℹ 'Add service' button not clicked (service row may already be open): {e}")

    service_input_locators = [
        (By.XPATH, "//*[@data-testid='react-autowhatever-1-options']//input"),
        (By.XPATH, "//input[@placeholder='Service name' or contains(@placeholder, 'Service name')]"),
        (By.XPATH, "//label[contains(., 'Service name')]/following::input[1]"),
        (By.XPATH, "//div[contains(@id, 'react-autowhatever')]/preceding-sibling::input[1]"),
        (By.XPATH, "//input[contains(@id, 'line-item-name') or contains(@name, 'name')]"),
    ]

    service_input = find_element_with_fallbacks(driver, service_input_locators, timeout=10)
    search_term = (pure_appliance or "").strip().replace(" ", "")
    if not search_term:
        print("  ⚠ No pure appliance type detected from clipboard; skipping service name typing.")
        return

    clear_and_type(driver, service_input, search_term)
    print(f"  ✓ Typed pure appliance name: '{search_term}'")
    time.sleep(1.2)

    option_locators = [
        (By.CSS_SELECTOR, '[data-testid="react-autowhatever-1-options"] li:first-child'),
        (By.CSS_SELECTOR, '[data-testid="react-autowhatever-1-options"] [role="option"]:first-child'),
        (By.XPATH, "//*[@data-testid='react-autowhatever-1-options']//li[1]"),
        (By.XPATH, "//*[contains(@id, 'react-autowhatever')]//li[1]"),
        (By.XPATH, "//ul[@role='listbox']//li[1]"),
        (By.XPATH, "//*[@role='option'][1]"),
    ]

    option_clicked = False
    for by, sel in option_locators:
        try:
            opts = driver.find_elements(by, sel)
            for opt in opts:
                if opt.is_displayed():
                    opt_label = (opt.text or "").strip().splitlines()[0] if opt.text else ""
                    try:
                        opt.click()
                    except Exception:
                        driver.execute_script("arguments[0].click();", opt)
                    option_clicked = True
                    print(f"  ✓ Clicked first service option: '{opt_label}'")
                    break
            if option_clicked:
                break
        except Exception:
            continue

    if not option_clicked:
        try:
            service_input.send_keys(Keys.ARROW_DOWN)
            time.sleep(0.2)
            service_input.send_keys(Keys.ENTER)
            print("  ✓ Selected first service option via ArrowDown + Enter.")
        except Exception:
            pass

    time.sleep(0.5)


def step9_enter_service_price(driver, price_str):
    """
    Click the line item unit price input:
      id="line-item-unit-price-a046a372-709b-40f7-a8e9-f56e0bdd94bd"
      (with prefix fallback [id^="line-item-unit-price-"] for dynamic UUIDs),
    clear any existing value completely, and enter the price from clipboard.
    """
    print("\n" + "=" * 60)
    print(f"STEP 9: Entering Service Price ({price_str})...")
    print("=" * 60)

    price_locators = [
        (By.ID, "line-item-unit-price-a046a372-709b-40f7-a8e9-f56e0bdd94bd"),
        (By.CSS_SELECTOR, 'input[id^="line-item-unit-price-"]'),
        (By.XPATH, "//input[starts-with(@id, 'line-item-unit-price-')]"),
        (By.XPATH, "//input[@placeholder='Unit price' or contains(@aria-label, 'Unit price')]"),
    ]

    price_el = find_element_with_fallbacks(driver, price_locators, timeout=10)
    clean_price = re.sub(r"[^\d.]", "", str(price_str or "").strip()) or str(price_str or "").strip()

    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", price_el)
    time.sleep(0.2)
    try:
        price_el.click()
    except Exception:
        driver.execute_script("arguments[0].click();", price_el)
    time.sleep(0.15)

    try:
        price_el.send_keys(Keys.CONTROL + "a")
        price_el.send_keys(Keys.BACK_SPACE)
    except Exception:
        pass
    set_react_value(driver, price_el, "")
    time.sleep(0.1)

    price_el.send_keys(clean_price)
    driver.execute_script(
        "arguments[0].dispatchEvent(new Event('input', { bubbles: true }));"
        "arguments[0].dispatchEvent(new Event('change', { bubbles: true }));",
        price_el,
    )
    print(f"  ✓ Entered service price: {clean_price}")
    time.sleep(0.3)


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
                f"Explanation of the issue: {issue_clean}" if issue_clean else "Explanation of the issue:"
            )
        elif re.match(r"^\s*Make and type\s*:", line, re.IGNORECASE):
            updated_lines.append(
                f"Make and type: {brand_clean}" if brand_clean else "Make and type:"
            )
        else:
            updated_lines.append(line)

    return "\n".join(updated_lines)


def step10_enter_appliance_issue_description(driver, issue_without_brand, brand):
    """
    Click id="pan-field-76", read the existing template (or use the standard template),
    and populate 'Explanation of the issue:' (without brand) and 'Make and type:' (only brand).
    """
    print("\n" + "=" * 60)
    print("STEP 10: Updating Description Template (#pan-field-76)...")
    print("=" * 60)

    desc_locators = [
        (By.ID, "pan-field-76"),
        (By.XPATH, "//textarea[@id='pan-field-76']"),
        (By.XPATH, "//textarea[contains(., 'Technician will quote') or contains(@value, 'Technician will quote')]"),
        (By.XPATH, "(//textarea[starts-with(@id, 'pan-field-')])[last()]"),
    ]

    desc_el = find_element_with_fallbacks(driver, desc_locators, timeout=10)
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", desc_el)
    time.sleep(0.2)
    try:
        desc_el.click()
    except Exception:
        driver.execute_script("arguments[0].click();", desc_el)
    time.sleep(0.3)

    existing_text = desc_el.get_attribute("value") or desc_el.text or ""
    updated_text = build_updated_description(existing_text, issue_without_brand, brand)

    set_react_value(driver, desc_el, updated_text)
    print("  ✓ Updated #pan-field-76 description:")
    print(f"    Explanation of the issue: {issue_without_brand}")
    print(f"    Make and type: {brand}")
    time.sleep(0.3)


def step11_enter_optional_note(driver, note_text):
    """
    If an additional note was provided in the clipboard, paste it into id="pan-field-73".
    If no note was provided, skip cleanly.
    """
    print("\n" + "=" * 60)
    print("STEP 11: Checking Optional Additional Note (#pan-field-73)...")
    print("=" * 60)

    clean_note = (note_text or "").strip()
    if not clean_note:
        print("  - No additional note in clipboard; skipping #pan-field-73.")
        return

    note_locators = [
        (By.ID, "pan-field-73"),
        (By.XPATH, "//textarea[@id='pan-field-73']"),
        (By.XPATH, "//textarea[starts-with(@id, 'pan-field-') and not(@id='pan-field-76')]"),
        (By.XPATH, "//textarea[contains(@placeholder, 'note') or contains(@placeholder, 'Note') or contains(@aria-label, 'note')]"),
    ]

    note_el = find_element_with_fallbacks(driver, note_locators, timeout=10)
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", note_el)
    time.sleep(0.2)
    try:
        note_el.click()
    except Exception:
        driver.execute_script("arguments[0].click();", note_el)
    time.sleep(0.2)

    clear_and_type(driver, note_el, clean_note, use_send_keys=False)
    print("  ✓ Additional note pasted into #pan-field-73.")
    time.sleep(0.3)


def step12_wait_and_click_save_housecall(driver):
    """
    Wait for 10 seconds after filling all Housecall Pro fields, then click the
    Save button at the bottom right (style="margin-left: 12px; margin-right: 0px;").
    """
    print("\n" + "=" * 60)
    print("STEP 12: Waiting 10 seconds before clicking Save in Housecall Pro...")
    print("=" * 60)

    show_toast(driver, "Waiting 10 seconds before clicking Save...", duration=9500)
    for remaining in range(10, 0, -1):
        print(f"  Saving in {remaining}s...")
        time.sleep(1.0)

    save_locators = [
        (By.XPATH, "//button[contains(@style, 'margin-left: 12px') and contains(@style, 'margin-right: 0px') and contains(., 'Save')]"),
        (By.XPATH, "//button[contains(@style, 'margin-left: 12px') and contains(@style, 'margin-right: 0px')]"),
        (By.CSS_SELECTOR, 'button[style*="margin-left: 12px"][style*="margin-right: 0px"]'),
        (By.XPATH, "//*[contains(@style, 'margin-left: 12px') and contains(@style, 'margin-right: 0px')]//button"),
        (By.XPATH, "(//button[normalize-space(.)='Save' or normalize-space(.)='Save job' or .//span[normalize-space(.)='Save']])[last()]"),
    ]

    save_btn = find_element_with_fallbacks(driver, save_locators, timeout=10)
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", save_btn)
    time.sleep(0.2)
    try:
        save_btn.click()
    except Exception:
        driver.execute_script("arguments[0].click();", save_btn)

    print("  ✓ Clicked Housecall Pro Save button.")
    show_toast(driver, "Clicked Save in Housecall Pro!", duration=2500)
    time.sleep(2.0)


def step13_return_to_clipboard_restore_history_and_run(driver, data):
    """
    Return to the Automation Clipboard page, click History (#historyBtn),
    click the appointment with the matching name (the first item in the list)
    to restore it into the form, then trigger RUN (#runBtn / Ctrl+B) so script.py
    writes the same appointment to the other CRM.
    """
    print("\n" + "=" * 60)
    print("STEP 13: Returning to Automation Clipboard, restoring from History & clicking RUN...")
    print("=" * 60)

    clipboard_handle = data.get("clipboardHandle")
    clipboard_url = data.get("clipboardUrl")
    target_name = (data.get("fullName") or "").strip()

    switched_to_clipboard = False
    if clipboard_handle and clipboard_handle in driver.window_handles:
        driver.switch_to.window(clipboard_handle)
        try:
            if len(driver.find_elements(By.ID, "historyBtn")) > 0:
                switched_to_clipboard = True
        except Exception:
            pass

    if not switched_to_clipboard:
        for handle in driver.window_handles:
            driver.switch_to.window(handle)
            try:
                if len(driver.find_elements(By.ID, "historyBtn")) > 0:
                    switched_to_clipboard = True
                    break
            except Exception:
                continue

    if not switched_to_clipboard and clipboard_url:
        driver.get(clipboard_url)
        WebDriverWait(driver, 15).until(
            EC.presence_of_element_located((By.ID, "historyBtn"))
        )

    time.sleep(0.4)
    print(f"  ✓ On Automation Clipboard tab ({driver.current_url}).")

    # 1. Click History button (#historyBtn)
    history_btn = WebDriverWait(driver, 10).until(
        EC.element_to_be_clickable((By.ID, "historyBtn"))
    )
    driver.execute_script("arguments[0].click();", history_btn)
    print("  ✓ Clicked #historyBtn.")
    time.sleep(0.5)

    # 2. Wait for history items in #historyList and find the matching appointment (first item in list)
    WebDriverWait(driver, 10).until(
        EC.visibility_of_element_located((By.CSS_SELECTOR, "#historyList .history-item"))
    )
    history_items = driver.find_elements(By.CSS_SELECTOR, "#historyList .history-item")

    chosen_item = None
    if target_name:
        for item in history_items:
            try:
                strong_el = item.find_element(By.TAG_NAME, "strong")
                item_name = (strong_el.text or "").strip()
                if item_name.lower() == target_name.lower() or target_name.lower() in item_name.lower():
                    chosen_item = strong_el
                    print(f"  ✓ Found matching appointment in History: '{item_name}'")
                    break
            except Exception:
                continue

    if chosen_item is None and history_items:
        try:
            chosen_item = history_items[0].find_element(By.TAG_NAME, "strong")
        except Exception:
            chosen_item = history_items[0]
        print("  ✓ Selecting the first appointment in History list.")

    if chosen_item is None:
        raise RuntimeError("No appointment found in History list (#historyList)!")

    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", chosen_item)
    time.sleep(0.2)
    try:
        chosen_item.click()
    except Exception:
        driver.execute_script("arguments[0].click();", chosen_item)

    print("  ✓ Restored appointment from History to Clipboard form.")
    time.sleep(0.6)

    # 3. Click RUN button (#runBtn) / trigger Ctrl+B so script.py starts for the other CRM
    run_btn = WebDriverWait(driver, 10).until(
        EC.presence_of_element_located((By.ID, "runBtn"))
    )
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", run_btn)
    time.sleep(0.2)
    try:
        run_btn.click()
    except Exception:
        driver.execute_script("arguments[0].click();", run_btn)

    print("  ✓ Clicked RUN (#runBtn) — script.py is now starting for the other CRM!")
    time.sleep(1.0)


def main():
    print("Connecting to Chrome on 127.0.0.1:9222 for Housecall Pro automation...")
    options = Options()
    options.add_experimental_option("debuggerAddress", "127.0.0.1:9222")

    try:
        driver = webdriver.Chrome(options=options)
    except Exception as e:
        print(f"ERROR: Failed to connect to Chrome (127.0.0.1:9222): {e}")
        sys.exit(1)

    try:
        # 1. Read all fields from the Service Clipboard tab & save to History
        data = step1_read_clipboard(driver)

        # 2. Navigate to https://pro.housecallpro.com/app/jobs/new
        step2_open_housecall_new_job(driver, clipboard_handle=data.get("clipboardHandle"))

        # 3. Wait and click "New customer"
        step3_click_new_customer(driver)

        # 4. Fill customer information (First name, Last name, Phone, optional Email, Address)
        step4_fill_customer_info(driver, data)

        # 5. Select appointment date (#input-date)
        step5_select_appointment_date(driver, data["scheduledDate"])

        # 6. Select appointment start time (#newStartDate)
        select_housecall_time_field(driver, "newStartDate", data["startTime"], "STEP 6 (Start Time)")

        # 7. Select appointment end time (#newEndDate)
        select_housecall_time_field(driver, "newEndDate", data["endTime"], "STEP 7 (End Time)")

        # 8. Add service & select pure appliance name
        step8_add_service_and_select_appliance(driver, data["appliance"])

        # 9. Clear and enter service price
        step9_enter_service_price(driver, data["sc"])

        # 10. Update structured description in #pan-field-76 (issue without brand + brand in Make and type)
        step10_enter_appliance_issue_description(driver, data["issueWithoutBrand"], data["brand"])

        # 11. Paste optional additional note in #pan-field-73
        step11_enter_optional_note(driver, data["note"])

        # 12. Wait 10 seconds (and optionally click Save in Housecall Pro if SAVE_HOUSECALL_JOB is True)
        if SAVE_HOUSECALL_JOB:
            step12_wait_and_click_save_housecall(driver)
        else:
            print("\n" + "=" * 60)
            print("STEP 12: SAVE_HOUSECALL_JOB is False — waiting 10 seconds without clicking Save...")
            print("=" * 60)
            show_toast(driver, "Save skipped (optional mode) — waiting 10s...", duration=9500)
            for remaining in range(10, 0, -1):
                print(f"  Continuing in {remaining}s...")
                time.sleep(1.0)

        # 13. Return to Automation Clipboard, open History, click the appointment, and click RUN
        if CONTINUE_TO_CLIPBOARD_AND_RUN:
            step13_return_to_clipboard_restore_history_and_run(driver, data)

        print("\n" + "=" * 60)
        print("Housecall Pro workflow finished. Handed off to script.py via RUN!")
        print("=" * 60)

    except Exception as e:
        print(f"\nERROR during Housecall Pro automation: {e}")
        import traceback
        traceback.print_exc()
        try:
            show_toast(driver, f"Housecall error: {e}", duration=4000)
        except Exception:
            pass


if __name__ == "__main__":
    main()
