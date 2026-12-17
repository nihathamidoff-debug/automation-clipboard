"""
Selenium automation script for customer creation workflow.
Connects to an existing Chrome instance via remote debugging on 127.0.0.1:9222.
"""

import sys
import time
import random
import re
from datetime import datetime, timedelta
import pytz
from selenium import webdriver
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait, Select
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException

# ----------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------
DEBUGGER_ADDRESS = "127.0.0.1:9222"
WAIT_TIMEOUT = 30
POLL_FREQ    = 0.1
TARGET_URL   = "https://saas.solutionappliancesrepair.com/orders/new"
ORDERS_URL   = "https://saas.solutionappliancesrepair.com/orders"
DASHBOARD_URL = "https://saas.solutionappliancesrepair.com/dashboard"

# ----------------------------------------------------------------------
# Toast notification helper
# ----------------------------------------------------------------------
def show_toast(driver, message, duration=2500):
    try:
        js = f"""
        const toast = document.createElement('div');
        toast.innerText = '{message}';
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
        toast.style.userSelect = 'none';
        document.body.appendChild(toast);
        setTimeout(() => toast.remove(), {duration});
        """
        driver.execute_script(js)
    except Exception:
        pass

# ----------------------------------------------------------------------
# NEW: Loud failure alert
# ----------------------------------------------------------------------
def alert_failure(driver, message="ORDER FAILED!"):
    """
    Small red warning box in bottom-right corner + beep.
    Doesn't block interaction — you can still work on the page.
    """
    js = f"""
    const old = document.getElementById('selenium-fail-overlay');
    if (old) old.remove();
    const o = document.createElement('div');
    o.id = 'selenium-fail-overlay';
    o.innerHTML = '🚨 {message}';
    o.style.cssText = 'position:fixed;bottom:20px;right:20px;'
        + 'background:#dc2626;color:white;'
        + 'font-size:18px;font-weight:700;'
        + 'padding:12px 20px;border-radius:10px;'
        + 'z-index:2147483647;font-family:Arial;'
        + 'box-shadow:0 6px 20px rgba(220,38,38,0.6);'
        + 'animation:pulseFail 1.2s ease-in-out infinite;'
        + 'pointer-events:none;user-select:none;'
        + 'max-width:280px;line-height:1.3;';
    
    // Inject pulse animation (once)
    if (!document.getElementById('selenium-fail-style')) {{
        const s = document.createElement('style');
        s.id = 'selenium-fail-style';
        s.textContent = '@keyframes pulseFail {{0%,100%{{transform:scale(1);}} 50%{{transform:scale(1.05);}}}}';
        document.head.appendChild(s);
    }}
    
    document.body.appendChild(o);
    """
    try:
        driver.execute_script(js)
    except Exception:
        pass

    # Beep sound
    try:
        import winsound
        for _ in range(4):
            winsound.Beep(1200, 350)
            time.sleep(0.15)
    except Exception:
        print("\a\a\a" * 3)
# ----------------------------------------------------------------------
# Step 1: Read data from the Service Clipboard page
# ----------------------------------------------------------------------
def step1_read_clipboard(driver):
    print("\n--- STEP 1: Reading data from Service Clipboard ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)
    data = {}

        # 🔒 Find the Service Clipboard tab ONCE at startup, then stay there
    print("Looking for Service Clipboard tab (once)...")
    clipboard_handle = None
    for handle in driver.window_handles:
        driver.switch_to.window(handle)
        try:
            driver.find_element(By.ID, "firstName")
            print(f"✓ Found clipboard in tab: '{driver.title}'")
            clipboard_handle = handle
            break
        except NoSuchElementException:
            continue

    if clipboard_handle is None:
        print("\nERROR: Could not find Service Clipboard page in any open tab.")
        print("Make sure the clipboard site is open somewhere.")
        sys.exit(1)

    # Stay on the clipboard tab for all subsequent operations
    driver.switch_to.window(clipboard_handle)
    print(f"✓ Locked onto clipboard tab: {driver.current_url}") 
    print(f"Using current tab: {driver.current_url}")
    try:
        driver.find_element(By.ID, "firstName")
        print("✓ Confirmed: current tab is the Service Clipboard.")
    except NoSuchElementException:
        print("\nERROR: Current tab is NOT the Service Clipboard page.")
        print("Please make the clipboard tab active in Chrome, then run again.")
        sys.exit(1)

    id_to_variable = {
        "firstName": "firstName",
        "lastName": "lastName",
        "emailInput": "emailInput",
        "phoneInput": "phoneInput",
        "address": "address",
        "deviceProblem": "deviceProblem",
        "note": "note",
        "sc": "sc",
        "techSelect": "techSelect"
    }

    for element_id, var_name in id_to_variable.items():
        try:
            element = wait.until(EC.presence_of_element_located((By.ID, element_id)))
            value = element.get_attribute("value")
            if not value:
                value = element.text.strip()
            if not value:
                value = element.get_attribute("innerHTML") or element.get_attribute("innerText")
            data[var_name] = value if value else ""
            print(f"✓ {var_name}: {data[var_name]}")
        except TimeoutException:
            print(f"✗ ERROR: Element with ID '{element_id}' not found.")
            data[var_name] = ""

    for select_id, var_name in [("startTime", "startTime"), ("endTime", "endTime")]:
        try:
            select_element = wait.until(EC.presence_of_element_located((By.ID, select_id)))
            wait.until(lambda d: len(Select(select_element).options) > 0)
            selected_option = Select(select_element).first_selected_option
            value = selected_option.text.strip()
            if not value:
                value = selected_option.get_attribute("value")
            data[var_name] = value
            print(f"✓ {var_name}: {data[var_name]}")
        except TimeoutException:
            print(f"✗ ERROR: Could not read {var_name} from <select id='{select_id}'>")
            data[var_name] = ""

    try:
        day_select_el = wait.until(EC.presence_of_element_located((By.ID, "daySelect")))
        selected_opt = Select(day_select_el).first_selected_option
        day_value  = selected_opt.get_attribute("value") or "Today"
        data_date  = (selected_opt.get_attribute("data-date") or "").strip()

        print(f"✓ daySelect value: {day_value}")
        print(f"  data-date from option: '{data_date}'")

        if re.match(r'^\d{2}/\d{2}/\d{4}$', data_date):
            data["scheduledDate"] = data_date
            print(f"✓ scheduledDate (from app): {data_date}")
        else:
            central = pytz.timezone("America/Chicago")
            today = datetime.now(central).replace(hour=0, minute=0, second=0, microsecond=0)
            if day_value == "Today":
                target = today
            elif day_value == "Tomorrow":
                target = today + timedelta(days=1)
            else:
                weekday_map = {
                    "Monday": 0, "Tuesday": 1, "Wednesday": 2,
                    "Thursday": 3, "Friday": 4, "Saturday": 5, "Sunday": 6
                }
                target_idx = weekday_map.get(day_value, today.weekday())
                days_until = (target_idx - today.weekday()) % 7
                if days_until == 0:
                    days_until = 7
                target = today + timedelta(days=days_until)
            data["scheduledDate"] = target.strftime("%m/%d/%Y")
            print(f"✓ scheduledDate (calculated): {data['scheduledDate']}")
    except Exception as e:
        print(f"⚠ Could not read daySelect: {e}")
        data["scheduledDate"] = datetime.now().strftime("%m/%d/%Y")

    print("\n✓ All values collected successfully.\n")
    return data

# ----------------------------------------------------------------------
# Quick Save + Copy All
# ----------------------------------------------------------------------
def step_quick_save(driver):
    print("\n--- QUICK SAVE & COPY ALL ---")
    wait = WebDriverWait(driver, 10, poll_frequency=POLL_FREQ)

    try:
        save_btn = wait.until(EC.presence_of_element_located((By.ID, "quickSaveBtn")))
        driver.execute_script("arguments[0].click();", save_btn)
        print("✓ quickSaveBtn clicked.")
        show_toast(driver, "Quick saved")
    except Exception as e:
        print(f"⚠ quickSaveBtn error: {e}")

    try:
        copy_all_btn = wait.until(EC.presence_of_element_located((By.ID, "copyAllBtn")))
        driver.execute_script("arguments[0].click();", copy_all_btn)
        print("✓ copyAllBtn clicked.")
        show_toast(driver, "Copied all")
    except Exception as e:
        print(f"⚠ copyAllBtn error: {e}")
        return ""

    copied_text = ""
    try:
        copied_text = driver.execute_async_script("""
            const cb = arguments[arguments.length - 1];
            navigator.clipboard.readText().then(t => cb(t)).catch(() => cb(''));
        """) or ""
        print(f"✓ Captured clipboard ({len(copied_text)} chars)")
    except Exception as e:
        print(f"⚠ Could not read clipboard: {e}")

    try:
        clear_btn = wait.until(EC.presence_of_element_located((By.ID, "clearOnlyBtn")))
        driver.execute_script("arguments[0].click();", clear_btn)
        print("✓ clearOnlyBtn clicked.")
        show_toast(driver, "Cleared form")
    except Exception as e:
        print(f"⚠ clearOnlyBtn error: {e}")

    return copied_text

# ----------------------------------------------------------------------
# Step 3: Click on "Create New Customer"
# ----------------------------------------------------------------------
def step3_click_create_new_customer(driver):
    print("\n--- STEP 3: Looking for 'Create New Customer' button ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    # 🔒 Already on the target page from main()'s driver.get()
    print(f"Current URL: {driver.current_url}")

    try:
        wait.until(lambda d: d.execute_script("return document.readyState") == "complete")
        print("Page fully loaded.")
    except TimeoutException:
        print("Warning: Page may not have fully loaded. Continuing...")

    print(f"\nCurrent page: {driver.title}")
    print(f"Current URL: {driver.current_url}")

    xpath_patterns = [
        "//*[contains(text(),'Create New Customer')]",
        "//button[contains(text(),'Create New Customer')]",
        "//a[contains(text(),'Create New Customer')]",
        "//span[contains(text(),'Create New Customer')]",
        "//*[text()='Create New Customer']",
        "//*[contains(@class, 'create') and contains(text(), 'Customer')]",
    ]

    element = None
    for xpath in xpath_patterns:
        try:
            element = wait.until(EC.element_to_be_clickable((By.XPATH, xpath)))
            print(f"✓ Found 'Create New Customer' using: {xpath}")
            break
        except TimeoutException:
            continue

    if element is None:
        print("\nERROR: Could not find 'Create New Customer' button.")
        try:
            buttons = driver.find_elements(By.XPATH, "//button | //a | //*[@role='button']")
            print(f"Found {len(buttons)} clickable elements:")
            for btn in buttons[:15]:
                try:
                    text = btn.text.strip()
                    if text:
                        print(f"  - {btn.tag_name}: '{text}'")
                except:
                    pass
        except:
            pass
        sys.exit(1)

    element.click()
    print("✓ 'Create New Customer' clicked.")
    show_toast(driver, "Customer form opened")

    try:
        wait.until(EC.visibility_of_element_located((By.ID, "customerFirstName")))
        print("✓ Customer creation form loaded successfully.\n")
    except TimeoutException:
        print("ERROR: Customer creation form did not load in time.")
        form_elements = driver.find_elements(By.XPATH, "//input | //select | //textarea")
        print(f"Found {len(form_elements)} form elements:")
        for elem in form_elements[:10]:
            elem_id = elem.get_attribute("id")
            if elem_id:
                print(f"  - {elem.tag_name}: id='{elem_id}'")
        sys.exit(1)

# ----------------------------------------------------------------------
# Step 4: Fill customer information
# ----------------------------------------------------------------------
def step4_fill_customer_info(driver, data):
    print("--- STEP 4: Filling customer information ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    try:
        field = wait.until(EC.element_to_be_clickable((By.ID, "customerFirstName")))
        field.clear()
        field.send_keys(data.get("firstName", ""))
        print(f"✓ First Name: {data.get('firstName', 'EMPTY')}")
        time.sleep(0.1)
    except TimeoutException:
        print("✗ ERROR: 'customerFirstName' field not found.")
        sys.exit(1)

    try:
        field = wait.until(EC.element_to_be_clickable((By.ID, "customerLastName")))
        field.clear()
        field.send_keys(data.get("lastName", ""))
        print(f"✓ Last Name: {data.get('lastName', 'EMPTY')}")
        time.sleep(0.1)
    except TimeoutException:
        print("✗ ERROR: 'customerLastName' field not found.")
        sys.exit(1)

    email_value = data.get("emailInput", "")
    if email_value:
        print(f"✓ Email: {email_value}")
        try:
            email_field = wait.until(EC.element_to_be_clickable((By.ID, "customerEmail")))
            email_field.clear()
            email_field.send_keys(email_value)
            print("✓ Email filled.")
        except TimeoutException:
            print("⚠ 'customerEmail' field not found – skipping email.")
    else:
        print("  Email: (empty, skipping)")

    try:
        field = wait.until(EC.element_to_be_clickable((By.ID, "customerPhone")))
        field.clear()
        field.send_keys(data.get("phoneInput", ""))
        print(f"✓ Phone: {data.get('phoneInput', 'EMPTY')}")
        time.sleep(0.1)
    except TimeoutException:
        print("✗ ERROR: 'customerPhone' field not found.")
        sys.exit(1)

    driver.execute_script("window.scrollBy(0, 200);")

    try:
        address_xpath = "//input[@placeholder='Search for an address...']"
        field = wait.until(EC.element_to_be_clickable((By.XPATH, address_xpath)))
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", field)
        field.clear()
        field.send_keys(data.get("address", ""))
        print(f"✓ Address entered: {data.get('address', 'EMPTY')}")

        try:
            first_item = WebDriverWait(driver, 3, poll_frequency=POLL_FREQ).until(
                EC.element_to_be_clickable((By.CSS_SELECTOR, ".pac-item:first-child"))
            )
            first_item.click()
            print("✓ First address suggestion clicked.")
        except TimeoutException:
            print("⚠ No autocomplete dropdown found – using the typed address.")

        print("✓ Address selection completed.")
        show_toast(driver, "Address filled & selected")
    except TimeoutException:
        print("✗ ERROR: Address field not found.")
        sys.exit(1)

# ----------------------------------------------------------------------
# Step 5: Select Lead Source
# ----------------------------------------------------------------------
def step5_select_lead_source(driver, original_tech):
    if original_tech == "Sharif":
        desired_text = "Google Local Columbus"
    elif original_tech in ("Fateh", "Edem", "Edem Sary"):
        desired_text = "Google Louisville Local Ads"
    else:
        desired_text = "Google Local Dallas Ads"

    print(f"\n--- STEP 5: Selecting Lead Source: '{desired_text}' ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    try:
        dropdown_button = wait.until(EC.element_to_be_clickable((By.ID, "sourceId")))
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", dropdown_button)
        driver.execute_script("arguments[0].click();", dropdown_button)
        print("✓ Opened lead source dropdown")
    except TimeoutException:
        print("✗ ERROR: Dropdown button with ID 'sourceId' not found or not clickable.")
        sys.exit(1)

    try:
        listbox = wait.until(EC.visibility_of_element_located((By.XPATH, "//*[@role='listbox']")))
        print("✓ Dropdown listbox visible")
    except TimeoutException:
        print("✗ ERROR: Listbox did not appear after opening dropdown.")
        sys.exit(1)

    options = []
    try:
        wait.until(EC.presence_of_element_located((By.XPATH, ".//*[@role='option']")))
        options = listbox.find_elements(By.XPATH, ".//*[@role='option']")
    except TimeoutException:
        pass

    if not options:
        for tag in ['li', 'div', 'span']:
            options = listbox.find_elements(By.XPATH, f".//{tag}")
            if options:
                break

    if not options:
        print("✗ No option elements found in the dropdown. Aborting.")
        sys.exit(1)

    selected = False
    for option in options:
        text = option.text.strip() if option.text else ""
        if text.lower() == desired_text.lower():
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", option)
            try:
                option.click()
            except Exception:
                driver.execute_script("arguments[0].click();", option)
            selected = True
            print(f"✓ Selected option: '{text}'")
            break

    if not selected:
        print(f"✗ Failed to find option with text '{desired_text}'.")
        print("Available options:")
        for idx, opt in enumerate(options):
            print(f"  [{idx}] '{opt.text.strip()}'")
        for opt in options:
            if desired_text.lower() in opt.text.strip().lower():
                driver.execute_script("arguments[0].click();", opt)
                selected = True
                print(f"✓ Selected closest match: '{opt.text.strip()}'")
                break

    if not selected:
        print("Exiting due to lead source selection failure.")
        sys.exit(1)

    try:
        body = driver.find_element(By.TAG_NAME, "body")
        body.click()
    except Exception:
        pass

    print("✓ Lead source selection complete")
    show_toast(driver, f"Lead: {desired_text}")

# ----------------------------------------------------------------------
# Step 6: Disable automatic review switch
# ----------------------------------------------------------------------
def step6_disable_automatic_review(driver):
    print("\n--- STEP 6: Disabling automatic review ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    switch_xpath = "//button[@role='switch' and contains(@aria-label, 'Toggle automatic review')]"

    try:
        switch_button = wait.until(EC.presence_of_element_located((By.XPATH, switch_xpath)))
        is_checked = switch_button.get_attribute("aria-checked")
        print(f"Switch state: aria-checked={is_checked}")

        if is_checked == "true":
            switch_button.click()
            print("✓ Automatic review disabled.")
        else:
            print("✓ Automatic review already disabled.")
    except TimeoutException:
        print("⚠ Warning: Automatic review switch not found. Skipping...")

    driver.execute_script("window.scrollBy(0, 300);")
    driver.execute_script("window.scrollBy(0, 200);")
    print("✓ Scrolled down.")
    show_toast(driver, "Review toggle handled")

# ----------------------------------------------------------------------
# Step 7: Fill Notes
# ----------------------------------------------------------------------
def step7_fill_notes(driver, data):
    print("\n--- STEP 7: Filling Notes ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)
    try:
        notes_field = wait.until(EC.element_to_be_clickable((By.ID, "notes")))
        notes_field.clear()
        notes_field.send_keys(data.get("deviceProblem", ""))
        print(f"✓ Notes: {data.get('deviceProblem', 'EMPTY')}")
        show_toast(driver, "Notes filled")
    except TimeoutException:
        print("✗ ERROR: Notes field (ID 'notes') not found.")
        sys.exit(1)

    driver.execute_script("window.scrollBy(0, 200);")
    driver.execute_script("window.scrollBy(0, 500);")

# ----------------------------------------------------------------------
# Step 7b: Fill Internal Notes
# ----------------------------------------------------------------------
def step7b_fill_internal_notes(driver, data):
    note_value = data.get("note", "")
    if not note_value:
        print("\n--- Internal Notes: (empty, skipping) ---")
        return

    print(f"\n--- Filling Internal Notes: '{note_value[:50]}...' ---")
    wait = WebDriverWait(driver, 10, poll_frequency=POLL_FREQ)
    try:
        notes_field = wait.until(EC.element_to_be_clickable((By.ID, "internalNotes")))
        notes_field.clear()
        notes_field.send_keys(note_value)
        print("✓ Internal notes populated.")
        show_toast(driver, "Internal notes filled")
    except TimeoutException:
        print("⚠ internalNotes field not found – skipping.")

# ----------------------------------------------------------------------
# Step 8: Add Tag
# ----------------------------------------------------------------------
def step8_add_tag(driver):
    print("\n--- STEP 8: Adding tag 'nate' (optimized) ---")
    wait = WebDriverWait(driver, 3, poll_frequency=POLL_FREQ)

    tag_xpath = "//input[contains(@placeholder, 'Add tag') and contains(@class, 'rounded-md')]"

    try:
        tag_input = wait.until(EC.element_to_be_clickable((By.XPATH, tag_xpath)))
    except TimeoutException:
        print("✗ ERROR: Could not find 'Add tag' input.")
        sys.exit(1)

    print("✓ Found 'Add tag' input")
    try:
        tag_input.click()
    except:
        driver.execute_script("arguments[0].click();", tag_input)

    tag_input.clear()
    tag_input.send_keys("nate")
    tag_input.send_keys(Keys.ENTER)
    print("✓ Typed 'nate' + Enter")
    show_toast(driver, "Tag 'nate' added")
    print("✓ Tag step completed.")

# ----------------------------------------------------------------------
# Step 9: Click Next
# ----------------------------------------------------------------------
def step9_click_next(driver):
    print("\n--- STEP 9: Clicking 'Next' ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    next_patterns = [
        "//button[contains(text(),'Next')]",
        "//button[text()='Next']",
        "//*[contains(text(),'Next')][self::button]",
        "//span[text()='Next']/parent::button",
    ]

    for pattern in next_patterns:
        try:
            next_button = wait.until(EC.element_to_be_clickable((By.XPATH, pattern)))
            next_button.click()
            print(f"✓ 'Next' button clicked.")
            show_toast(driver, "Moved to next page")
            return
        except TimeoutException:
            continue

    print("✗ ERROR: 'Next' button not found.")
    sys.exit(1)

# ----------------------------------------------------------------------
# Step 10: Select Service Type
# ----------------------------------------------------------------------
def step10_select_service_type(driver, service_type="Residentails Services"):
    print("\n--- STEP 10: Selecting Service Type ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    target_word = "Residentails Services"
    print(f"  Default service type → targeting '{target_word}'")

    type_placeholder = "Select service type"
    try:
        combobox = wait.until(
            EC.element_to_be_clickable(
                (By.XPATH, f"//*[contains(@placeholder, '{type_placeholder}')] | //button[contains(., '{type_placeholder}')]")
            )
        )
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", combobox)
        combobox.click()
        print(f"✓ Clicked the service type dropdown")
    except TimeoutException:
        print("✗ ERROR: Could not find the service type dropdown.")
        sys.exit(1)

    try:
        wait.until(EC.visibility_of_element_located((By.XPATH, "//*[@role='listbox']")))
        print("✓ Service type listbox visible")
    except TimeoutException:
        print("⚠ Warning: Listbox not explicitly detected.")

    option_xpath = (
        f"//*[@role='option' and contains("
        f"translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), "
        f"'{target_word.lower()}')]"
    )
    try:
        option = wait.until(EC.element_to_be_clickable((By.XPATH, option_xpath)))
        selected_text = option.text.strip()
        driver.execute_script("arguments[0].click();", option)
        print(f"✓ Selected service type: {selected_text}")
    except TimeoutException:
        print(f"✗ Could not find option matching '{target_word}'. Falling back to first option.")
        try:
            first_option = wait.until(EC.element_to_be_clickable((By.XPATH, "//*[@role='option']")))
            fallback_text = first_option.text.strip()
            driver.execute_script("arguments[0].click();", first_option)
            print(f"✓ Fallback: selected first option '{fallback_text}'")
        except:
            print("✗ Failed to select any service type option.")
            sys.exit(1)

    print("✓ Service type selection completed.")
    show_toast(driver, f"Service type: {target_word}")

# ----------------------------------------------------------------------
# Appliance helper
# ----------------------------------------------------------------------
def get_appliance_service(device_problem):
    text = device_problem.lower() if device_problem else ""
    keyword_map = [
        ("wall oven", "Diagnose and Repair - Wall Oven"),
        ("refrigerator", "Diagnose and Repair - Refrigerator"),
        ("fridge", "Diagnose and Repair - Refrigerator"),
        ("dishwasher", "Diagnose and Repair - Dishwasher"),
        ("dryer", "Diagnose and Repair - Dryer"),
        ("washer", "Diagnose and Repair - Washer"),
        ("microwave", "Diagnose and Repair - Microwave"),
        ("oven", "Diagnose and Repair - Oven"),
        ("stove", "Diagnose and Repair - Electric Stove/Range"),
        ("range", "Diagnose and Repair - Electric Stove/Range"),
    ]
    for keyword, service in keyword_map:
        if keyword in text:
            return service
    return "Diagnose and Repair - Refrigerator"

# ----------------------------------------------------------------------
# Step 11: Select Appliance Service
# ----------------------------------------------------------------------
def step11_select_appliance_service(driver, device_problem):
    print("\n--- STEP 11: Selecting Appliance Service ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    service_to_select = get_appliance_service(device_problem)
    print(f"  Detected appliance → {service_to_select}")

    service_placeholder = "Select service"
    try:
        combobox = wait.until(
            EC.element_to_be_clickable(
                (By.XPATH, f"//*[contains(@placeholder, '{service_placeholder}')] | //button[contains(., '{service_placeholder}')]")
            )
        )
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", combobox)
        combobox.click()
        print(f"✓ Clicked the service dropdown")
    except TimeoutException:
        print("✗ ERROR: Could not find the service dropdown.")
        sys.exit(1)

    try:
        wait.until(EC.visibility_of_element_located((By.XPATH, "//*[@role='listbox']")))
        print("✓ Service listbox visible")
    except TimeoutException:
        print("⚠ Warning: Listbox not detected; proceeding.")

    option_xpath = f"//*[@role='option' and contains(., '{service_to_select}')]"
    try:
        option = wait.until(EC.element_to_be_clickable((By.XPATH, option_xpath)))
        selected_text = option.text.strip()
        driver.execute_script("arguments[0].click();", option)
        print(f"✓ Selected service: {selected_text}")
    except TimeoutException:
        short_service = service_to_select.split(" - ")[-1] if " - " in service_to_select else service_to_select
        option_xpath = f"//*[@role='option' and contains(., '{short_service}')]"
        try:
            option = wait.until(EC.element_to_be_clickable((By.XPATH, option_xpath)))
            selected_text = option.text.strip()
            driver.execute_script("arguments[0].click();", option)
            print(f"✓ Selected service using partial text: {selected_text}")
        except TimeoutException:
            print("✗ Failed to select service.")
            try:
                options = driver.find_elements(By.XPATH, "//*[@role='option']")
                for opt in options:
                    print(f"  - '{opt.text.strip()}'")
            except:
                pass
            sys.exit(1)

    print("✓ Appliance service selection completed.")
    show_toast(driver, f"Appliance: {service_to_select}")

# ----------------------------------------------------------------------
# Brand helper
# ----------------------------------------------------------------------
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
    if re.search(r'\bge\b', text):
        return "GE"
    if re.search(r'\blg\b', text):
        return "LG"
    return "None / Other"

# ----------------------------------------------------------------------
# Step 12: Select Brand
# ----------------------------------------------------------------------
def step12_select_brand(driver, device_problem):
    print("\n--- STEP 12: Selecting Brand ---")
    brand = detect_brand(device_problem)
    print(f"  Detected Brand: {brand}")

    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    try:
        combobox = wait.until(
            EC.presence_of_element_located(
                (By.XPATH, "//label[text()='Brand']/following-sibling::button[@role='combobox']")
            )
        )
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", combobox)
        combobox.click()
        print("✓ Opening Brand dropdown...")
    except TimeoutException:
        print("✗ ERROR: Could not find the Brand combobox.")
        sys.exit(1)

    try:
        wait.until(EC.visibility_of_element_located((By.XPATH, "//*[@role='listbox']")))
        print("✓ Brand listbox visible")
    except TimeoutException:
        print("⚠ Warning: Brand listbox not detected.")

    try:
        options = wait.until(EC.presence_of_all_elements_located((By.XPATH, "//*[@role='option']")))
        print(f"  Found {len(options)} brand options in dropdown.")
    except TimeoutException:
        print("✗ ERROR: No brand options found.")
        sys.exit(1)

    selected = False
    brand_lower = brand.lower()
    for option in options:
        try:
            option_text = option.text.strip()
            if option_text.lower() == brand_lower:
                driver.execute_script("arguments[0].click();", option)
                print("✓ Brand option found.")
                print(f"✓ Selected Brand: {option_text}")
                selected = True
                break
        except Exception:
            continue

    if not selected:
        print("  Brand not found.")
        for option in options:
            try:
                option_text = option.text.strip()
                if option_text.lower() == "none / other".lower():
                    driver.execute_script("arguments[0].click();", option)
                    print(f"✓ Selected: {option_text}")
                    selected = True
                    break
            except Exception:
                continue

    if not selected:
        print("✗ Neither the brand nor 'None / Other' could be selected. Aborting.")
        sys.exit(1)

    print("✓ Brand selection completed.")
    show_toast(driver, f"Brand: {brand}")

# ----------------------------------------------------------------------
# Step 13: Fill Item Price
# ----------------------------------------------------------------------
def step13_fill_item_price(driver, data):
    print("\n--- STEP 13: Filling Item Price ($) ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    sc_value = data.get("sc", "")
    print(f"  SC value: {sc_value}")

    try:
        input_element = wait.until(
            EC.presence_of_element_located(
                (By.XPATH, "//label[contains(text(), 'Item Price ($)')]/following-sibling::div//input | "
                           "//label[contains(text(), 'Item Price ($)')]/following::input[1]")
            )
        )
        print("✓ Item Price field found.")
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", input_element)
        input_element.clear()
        input_element.send_keys(sc_value)
        print(f"✓ Item Price populated successfully.")
        show_toast(driver, f"Price: ${sc_value}")
    except TimeoutException:
        print("✗ ERROR: Could not find the Item Price ($) input field.")
        sys.exit(1)

# ----------------------------------------------------------------------
# Step 14: Fill scheduledDate
# ----------------------------------------------------------------------
def step14_fill_scheduled_date(driver, scheduled_date):
    print(f"\n--- STEP 14: Filling scheduledDate: '{scheduled_date}' ---")
    wait = WebDriverWait(driver, 15, poll_frequency=POLL_FREQ)

    input_field = wait.until(EC.element_to_be_clickable((By.ID, "scheduledDate")))

    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", input_field)
    input_field.click()

    ActionChains(driver).key_down(Keys.CONTROL).send_keys("a").key_up(Keys.CONTROL).perform()
    input_field.send_keys(Keys.DELETE)

    input_field.send_keys(scheduled_date)
    print(f"  Typed date: {scheduled_date}")

    input_field.send_keys(Keys.TAB)
    print("  Pressed Tab to commit the date.")

    try:
        WebDriverWait(driver, 1, poll_frequency=POLL_FREQ).until(
            lambda d: input_field.get_attribute("value") == scheduled_date or
                      input_field.get_attribute("value") == scheduled_date.replace("/", "-")
        )
        print(f"✓ Date confirmed: {input_field.get_attribute('value')}")
    except:
        try:
            parts = scheduled_date.split("/")
            driver.execute_script(
                "arguments[0].valueAsDate = new Date(arguments[1], arguments[2]-1, arguments[3]);",
                input_field, int(parts[2]), int(parts[0]), int(parts[1])
            )
            driver.execute_script("arguments[0].dispatchEvent(new Event('input', { bubbles: true }));", input_field)
            driver.execute_script("arguments[0].dispatchEvent(new Event('change', { bubbles: true }));", input_field)
            driver.execute_script("arguments[0].dispatchEvent(new Event('blur', { bubbles: true }));", input_field)
            print(f"✓ Date set via JS.")
        except Exception as e:
            print(f"✗ JavaScript fallback failed: {e}")

    driver.execute_script("document.body.click();")
    print("✓ Date step completed.")
    show_toast(driver, f"Date: {scheduled_date}")

# ----------------------------------------------------------------------
# Step 15: Start Time
# ----------------------------------------------------------------------
def step15_select_start_time(driver, start_time):
    print(f"\n--- STEP 15: Selecting Start Time: '{start_time}' ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    try:
        dropdown = wait.until(EC.element_to_be_clickable((By.ID, "scheduledTimeStart")))
    except TimeoutException:
        print("✗ ERROR: 'scheduledTimeStart' element not found.")
        sys.exit(1)

    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", dropdown)

    if dropdown.tag_name.lower() == "select":
        select = Select(dropdown)
        try:
            select.select_by_visible_text(start_time)
            print(f"✓ Selected start time (native): {start_time}")
            return
        except Exception as e:
            print(f"✗ Could not select start time via visible text: {e}")
            sys.exit(1)
    else:
        try:
            dropdown.click()
        except:
            driver.execute_script("arguments[0].click();", dropdown)
        print("✓ Opened start time dropdown")

        try:
            wait.until(EC.visibility_of_element_located((By.XPATH, "//*[@role='listbox']")))
            print("✓ Start time listbox visible")
        except TimeoutException:
            print("⚠ Warning: listbox not detected.")

        try:
            options = wait.until(EC.presence_of_all_elements_located((By.XPATH, "//*[@role='option']")))
        except TimeoutException:
            print("✗ No options found in the dropdown.")
            sys.exit(1)

        selected = False
        for option in options:
            try:
                text = option.text.strip()
                if text == start_time:
                    driver.execute_script("arguments[0].click();", option)
                    print(f"✓ Selected start time: {text}")
                    selected = True
                    break
            except:
                continue

        if not selected:
            start_lower = start_time.lower()
            for option in options:
                try:
                    text = option.text.strip()
                    if start_lower in text.lower():
                        driver.execute_script("arguments[0].click();", option)
                        print(f"✓ Selected start time (contains): {text}")
                        selected = True
                        break
                except:
                    continue

        if not selected:
            print("✗ Could not select start time. Available options:")
            for option in options:
                try:
                    print(f"   - '{option.text.strip()}'")
                except:
                    pass
            sys.exit(1)

    show_toast(driver, f"Start: {start_time}")

# ----------------------------------------------------------------------
# Step 16: End Time
# ----------------------------------------------------------------------
def step16_select_end_time(driver, end_time):
    print(f"\n--- STEP 16: Selecting End Time: '{end_time}' ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    try:
        dropdown = wait.until(EC.element_to_be_clickable((By.ID, "scheduledTimeEnd")))
    except TimeoutException:
        print("✗ ERROR: 'scheduledTimeEnd' element not found.")
        sys.exit(1)

    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", dropdown)

    if dropdown.tag_name.lower() == "select":
        select = Select(dropdown)
        try:
            select.select_by_visible_text(end_time)
            print(f"✓ Selected end time (native): {end_time}")
            return
        except Exception as e:
            print(f"✗ Could not select end time via visible text: {e}")
            sys.exit(1)
    else:
        try:
            dropdown.click()
        except:
            driver.execute_script("arguments[0].click();", dropdown)
        print("✓ Opened end time dropdown")

        try:
            wait.until(EC.visibility_of_element_located((By.XPATH, "//*[@role='listbox']")))
            print("✓ End time listbox visible")
        except TimeoutException:
            print("⚠ Warning: listbox not detected.")

        try:
            options = wait.until(EC.presence_of_all_elements_located((By.XPATH, "//*[@role='option']")))
        except TimeoutException:
            print("✗ No options found in the dropdown.")
            sys.exit(1)

        selected = False
        for option in options:
            try:
                text = option.text.strip()
                if text == end_time:
                    driver.execute_script("arguments[0].click();", option)
                    print(f"✓ Selected end time: {text}")
                    selected = True
                    break
            except:
                continue

        if not selected:
            end_lower = end_time.lower()
            for option in options:
                try:
                    text = option.text.strip()
                    if end_lower in text.lower():
                        driver.execute_script("arguments[0].click();", option)
                        print(f"✓ Selected end time (contains): {text}")
                        selected = True
                        break
                except:
                    continue

        if not selected:
            print("✗ Could not select end time. Available options:")
            for option in options:
                try:
                    print(f"   - '{option.text.strip()}'")
                except:
                    pass
            sys.exit(1)

    show_toast(driver, f"End: {end_time}")

# ----------------------------------------------------------------------
# Step 17: Technician
# ----------------------------------------------------------------------
def step17_select_technician(driver, technician_name):
    name_map = {
        "Fuad":   "Frank",
        
        "Gudrat": "George",
        "Emin":   "Emin",
        "Sharif": "Sharif",
        "Edem":   "Edem Sary",
        "Edem Sary": "Edem Sary"
    }
    search_name = name_map.get(technician_name, technician_name)

    print(f"\n--- STEP 17: Technician from clipboard = {technician_name}")
    if search_name != technician_name:
        print(f"✓ Converted technician name to {search_name}")

    short_wait = WebDriverWait(driver, 3, poll_frequency=POLL_FREQ)

    combobox = None
    for xp in [
        "//label[contains(text(), 'Tech')]/following-sibling::button[@role='combobox']",
        "//label[contains(text(), 'Tech')]/following::button[@role='combobox'][1]",
        "//button[@role='combobox' and contains(@aria-label, 'Tech')]",
        "(//button[@role='combobox'])[last()]"
    ]:
        try:
            combobox = short_wait.until(EC.element_to_be_clickable((By.XPATH, xp)))
            break
        except TimeoutException:
            continue

    if not combobox:
        print("✗ ERROR: Could not find the technician combobox.")
        sys.exit(1)

    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", combobox)
    try:
        combobox.click()
    except:
        driver.execute_script("arguments[0].click();", combobox)
    print("✓ Opened technician dropdown")

    search_input = None
    for xp in [
        "//input[@placeholder='Search technicians...']",
        "//*[@role='listbox']//input",
        "//*[@role='dialog']//input"
    ]:
        try:
            search_input = short_wait.until(EC.visibility_of_element_located((By.XPATH, xp)))
            break
        except TimeoutException:
            continue

    if not search_input:
        print("✗ ERROR: No search input appeared.")
        sys.exit(1)

    print("✓ Search input detected")

    search_input.clear()
    search_input.send_keys(search_name)
    print(f"✓ Entered {search_name}")

    time.sleep(0.35)

    option = None

    try:
        opts = driver.find_elements(By.XPATH, "//*[@role='option']")
        print(f"  [A] role='option' count: {len(opts)}")
        for o in opts:
            txt = (o.text or "").strip()
            if search_name.lower() in txt.lower():
                option = o
                print(f"  [A] matched: '{txt}'")
                break
        if not option and opts:
            option = opts[0]
            print(f"  [A] fallback first: '{(opts[0].text or '').strip()}'")
    except Exception as e:
        print(f"  [A] err: {e}")

    if not option:
        try:
            candidates = driver.find_elements(
                By.XPATH,
                f"//*[self::div or self::li or self::span or self::button]"
                f"[contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), '{search_name.lower()}')]"
            )
            valid = []
            for c in candidates:
                try:
                    txt = (c.text or "").strip()
                    if c.is_displayed() and 3 < len(txt) < 80:
                        valid.append(c)
                except:
                    continue
            print(f"  [B] valid candidates: {len(valid)}")
            if valid:
                option = min(valid, key=lambda e: len(e.text or ""))
                print(f"  [B] picked: '{(option.text or '').strip()}'")
        except Exception as e:
            print(f"  [B] err: {e}")

    if not option:
        try:
            listbox = driver.find_element(By.XPATH, "//*[@role='listbox']")
            items = listbox.find_elements(By.XPATH, ".//*")
            for it in items:
                txt = (it.text or "").strip()
                if search_name.lower() in txt.lower() and it.is_displayed() and len(txt) < 80:
                    option = it
                    print(f"  [C] picked: '{txt}'")
                    break
        except Exception as e:
            print(f"  [C] err: {e}")

    if not option:
        print("✗ No options found.")
        sys.exit(1)

    try:
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", option)
        driver.execute_script("arguments[0].click();", option)
    except Exception:
        try:
            option.click()
        except Exception as e:
            print(f"✗ Could not click option: {e}")
            sys.exit(1)

    print(f"✓ Technician selected successfully: {search_name}")
    show_toast(driver, f"Tech: {search_name}")
    return search_name

# ----------------------------------------------------------------------
# Step 17b: Review panel + Next
# ----------------------------------------------------------------------
def step17b_review_and_next(driver, clipboard_data, search_name, original_tech, scheduled_date):
    print("\n--- STEP 17b: Review Summary & Try Next ---")
    first = clipboard_data.get("firstName", "")
    last = clipboard_data.get("lastName", "")
    device = clipboard_data.get("deviceProblem", "")
    appliance = get_appliance_service(device)
    brand = detect_brand(device)
    start = clipboard_data.get("startTime", "")
    end = clipboard_data.get("endTime", "")

    lines = [
        f"{first} {last}".strip(),
        appliance,
        brand,
        scheduled_date,
        f"{start} - {end}"
    ]
    summary_text = "\\n".join(lines).replace("'", "\\'")

    js = f"""
    const panel = document.createElement('div');
    panel.id = 'selenium-review-panel';
    panel.innerText = '{summary_text}';
    panel.style.position = 'fixed';
    panel.style.bottom = '30px';
    panel.style.right = '40px';
    panel.style.color = '#FFFFFF';
    panel.style.fontSize = '36px';
    panel.style.fontWeight = 'bold';
    panel.style.fontFamily = 'Arial, sans-serif';
    panel.style.textAlign = 'right';
    panel.style.textShadow = '1px 1px 2px rgba(0,0,0,0.5)';
    panel.style.backgroundColor = 'transparent';
    panel.style.lineHeight = '1.4';
    panel.style.zIndex = '10001';
    panel.style.whiteSpace = 'pre-line';
    document.body.appendChild(panel);
    """
    driver.execute_script(js)
    print("✓ Summary panel displayed for 10 seconds.")

    time.sleep(5)

    driver.execute_script("const p = document.getElementById('selenium-review-panel'); if(p) p.remove();")

    print("⏳ Trying to find 'Next' button (3 seconds)...")
    try:
        next_btn = WebDriverWait(driver, 3, poll_frequency=POLL_FREQ).until(
            EC.element_to_be_clickable((By.XPATH, "//button[contains(text(),'Next')]"))
        )
        next_btn.click()
        print("✓ 'Next' button clicked.")
        show_toast(driver, "Next clicked")
    except TimeoutException:
        print("⚠ 'Next' button not found – skipping.")
    except Exception as e:
        print(f"⚠ Could not click 'Next': {e}")

# ----------------------------------------------------------------------
# Step 18: Create Order + FAILURE DETECTION
# ----------------------------------------------------------------------
def step18_click_create_order(driver):
    """
    Click 'Create Order'. Wait 5s. Verify URL changed.
    Returns True if successful, False if failed.
    """
    print("\n--- STEP 18: Creating Order ---")
    time.sleep(3)

    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)
    try:
        button = wait.until(
            EC.element_to_be_clickable((By.XPATH, "//button[contains(text(), 'Create Order')]"))
        )
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", button)
        button.click()
        print("✓ 'Create Order' button clicked.")
        show_toast(driver, "Order submitted — verifying...")
    except TimeoutException:
        print("✗ ERROR: 'Create Order' button not found.")
        return False

    # Wait 5s for navigation OR validation error
    print("⏳ Waiting 7s to verify order creation...")
    time.sleep(9)

    current_url = driver.current_url
    print(f"  URL after Create Order: {current_url}")

    if "/orders/new" in current_url:
        print("❌ ORDER CREATION FAILED — still on /orders/new")
        try:
            err_text = driver.execute_script("""
                const el = document.querySelector('[role="alert"], [class*="toast"], [class*="error"], [class*="notification"]');
                return el ? el.innerText : '';
            """)
            if err_text:
                print(f"  Page error: {err_text}")
        except:
            pass
        return False

    print("✅ ORDER CREATED — URL changed")
    return True

# ----------------------------------------------------------------------
# Step 18b: Find ORD number (phone search on /orders, fallback to dashboard)
# ----------------------------------------------------------------------
def step18b_find_order_number(driver, phone_number, first_name, last_name):
    """
    Find the ORD number.
    1. On /orders page: search by phone → extract ORD-XXXX
    2. Fallback: on /dashboard search by name → extract ORD-XXXX
    Returns "ORD-XXXX" string or "" if not found.
    """
    print(f"\n--- STEP 18b: Finding Order Number ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    # ── Attempt 1: phone search on /orders ─────────────────────────
    if phone_number:
        print(f"  [1] Phone search on /orders: {phone_number}")
        try:
            print(f"  Current URL: {driver.current_url}")
            

            # Find search input — flexible locator
            search_input = None
            for xp in [
                "//input[contains(@placeholder, 'Search by order')]",
                "//input[contains(@placeholder, 'customer')]",
                "//input[@type='text' and ancestor::form]",
                "//input[@type='search']",
                "//input[contains(@placeholder, 'Search')]",
            ]:
                try:
                    search_input = WebDriverWait(driver, 3, poll_frequency=POLL_FREQ).until(
                        EC.presence_of_element_located((By.XPATH, xp))
                    )
                    print(f"    ✓ Found search input: {xp}")
                    break
                except TimeoutException:
                    continue 

            if search_input:
                driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", search_input)
                search_input.click()
                ActionChains(driver).key_down(Keys.CONTROL).send_keys("a").key_up(Keys.CONTROL).perform()
                search_input.send_keys(Keys.DELETE)
                search_input.send_keys(phone_number)
                print(f"    ✓ Cleared existing search and entered phone: {phone_number}")

                # Try clicking Search button, or pressing Enter
                try:
                    search_btn = WebDriverWait(driver, 2, poll_frequency=POLL_FREQ).until(
                        EC.element_to_be_clickable((By.XPATH, "//button[contains(., 'Search')]"))
                    )
                    search_btn.click()
                    print(f"    ✓ Clicked Search button")
                except TimeoutException:
                    search_input.send_keys(Keys.ENTER)
                    print(f"    ✓ Pressed Enter")

                time.sleep(3)  # wait for results

                # Extract ORD number from page body
                ord_match = driver.execute_script("""
                    const m = (document.body.innerText || '').match(/ORD-\\d+/);
                    return m ? m[0] : '';
                """)
                if ord_match:
                    print(f"  ✅ Found via phone: {ord_match}")
                    return ord_match
                else:
                    print("  ⚠ No ORD found via phone search")
        except Exception as e:
            print(f"  ⚠ Phone search error: {e}")

    # ── Attempt 2: name search on /dashboard ───────────────────────
    full_name = f"{first_name} {last_name}".strip()
    if full_name:
        print(f"  [2] Name search on /dashboard: '{full_name}'")
        try:
            driver.get(DASHBOARD_URL)
            time.sleep(2)

            ord_match = driver.execute_script("""
                const target = arguments[0].toLowerCase();
                // Look for the smallest element containing only the name
                const all = document.querySelectorAll('*');
                for (const el of all) {
                    if (el.children.length > 0) continue;
                    const txt = (el.innerText || '').trim().toLowerCase();
                    if (txt === target) {
                        // Walk up looking for ORD-XXXX
                        let p = el;
                        for (let i = 0; i < 6 && p; i++) {
                            const m = (p.innerText || '').match(/ORD-\\d+/);
                            if (m) return m[0];
                            p = p.parentElement;
                        }
                    }
                }
                return '';
            """, full_name)

            if ord_match:
                print(f"  ✅ Found via name: {ord_match}")
                return ord_match
            else:
                print("  ⚠ No ORD found via name search")
        except Exception as e:
            print(f"  ⚠ Dashboard search error: {e}")

    print("  ❌ Could not find order number by any method")
    return ""

# ----------------------------------------------------------------------
# Step 20: Send Slack message
# ----------------------------------------------------------------------
TECH_TO_SLACK_URL = {
    "Emin":   "https://app.slack.com/client/T0AKDCN3ZV2/C0AKFFBPB1T",
    "Gudrat": "https://app.slack.com/client/T0AKDCN3ZV2/C0AKFFBPB1T",
    "Fateh":  "https://app.slack.com/client/T0AKDCN3ZV2/C0ASRKUQ8P3",
    "Sharif": "https://app.slack.com/client/T0AKDCN3ZV2/C0ALBSCTHR9",
    "Edem":   "https://app.slack.com/client/T0AKDCN3ZV2/C0ASRKUQ8P3",
    "Edem Sary": "https://app.slack.com/client/T0AKDCN3ZV2/C0ASRKUQ8P3",
}

def step20_send_slack_message(driver, original_tech, saved_text, order_number=""):
    """
    Navigates to Slack in the SAME tab, pastes [saved_text + ", " + ORD] into channel,
    sends with verification, and waits before caller returns to clipboard.
    """
    print(f"\n--- STEP 20: Sending Slack message for '{original_tech}' ---")

    slack_url = TECH_TO_SLACK_URL.get(original_tech)
    if not slack_url:
        print(f"⚠ No Slack URL mapped for '{original_tech}' – skipping.")
        return False

    if not saved_text:
        print("⚠ No saved clipboard text – skipping.")
        return False

    # Build final message with ORD appended
    final_text = saved_text
    if order_number:
        final_text = f"{saved_text}, {order_number}"
        print(f"  ✓ Appending ORD: {order_number}")
    else:
        print("  ⚠ No ORD number — sending text only")

    print(f"  Navigating to Slack in same tab: {slack_url}")
    driver.get(slack_url)

    wait = WebDriverWait(driver, 35, poll_frequency=POLL_FREQ)

    # Find message input
    message_box = None
    for sel in [
        "div[role='textbox'][contenteditable='true']",
        "div[data-qa='message_input']",
        "div.ql-editor[contenteditable='true']",
        "div[contenteditable='true'][data-qa='message_input']",
    ]:
        try:
            message_box = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, sel)))
            print(f"✓ Message box found")
            break
        except TimeoutException:
            continue

    if not message_box:
        print("✗ Message box not found on Slack page.")
        alert_failure(driver, "SLACK BOX NOT FOUND!")
        return False

    try:
        message_box.click()
    except Exception:
        driver.execute_script("arguments[0].click(); arguments[0].focus();", message_box)
    time.sleep(0.3)

    # Put final text into OS clipboard
    try:
        driver.execute_async_script("""
            const text = arguments[0];
            const cb = arguments[arguments.length - 1];
            navigator.clipboard.writeText(text).then(() => cb(true)).catch(() => cb(false));
        """, final_text)
        print(f"✓ Clipboard set ({len(final_text)} chars)")
    except Exception as e:
        print(f"⚠ Could not set clipboard via JS: {e}")
    time.sleep(0.2)

    # Paste into message box
    ActionChains(driver).key_down(Keys.CONTROL).send_keys("v").key_up(Keys.CONTROL).perform()
    print("✓ Pasted content")
    time.sleep(0.5)

    # Fallback if paste did not populate message box
    current_content = (message_box.text or "").strip()
    if not current_content:
        print("⚠ Message box empty after paste, falling back to direct send_keys...")
        try:
            message_box.send_keys(final_text)
            time.sleep(0.3)
        except Exception as e:
            print(f"⚠ send_keys fallback error: {e}")

    # Helper checks
    def is_box_cleared():
        try:
            txt = (message_box.text or "").strip()
            return txt == ""
        except Exception:
            return False

    def is_text_in_messages():
        try:
            search_target = order_number if order_number else final_text[:25].strip()
            if not search_target:
                return False
            return bool(driver.execute_script("""
                const target = arguments[0];
                const msgs = document.querySelectorAll("[data-qa='message_content'], .c-message_kit__blocks, .c-message__body");
                for (let i = msgs.length - 1; i >= Math.max(0, msgs.length - 10); i--) {
                    if (msgs[i].innerText && msgs[i].innerText.includes(target)) {
                        return true;
                    }
                }
                return false;
            """, search_target))
        except Exception:
            return False

    # Attempt 1: Press Enter
    print("  Pressing Enter to send...")
    ActionChains(driver).send_keys(Keys.ENTER).perform()
    time.sleep(1.0)

    # Verification loop
    sent_confirmed = False
    for _ in range(5):
        if is_box_cleared() or is_text_in_messages():
            sent_confirmed = True
            break
        time.sleep(0.5)

    # Attempt 2: If not confirmed, try clicking the Slack Send button or Ctrl+Enter
    if not sent_confirmed:
        print("⚠ Enter did not send message. Looking for Slack Send button...")
        try:
            send_btn = None
            for s_btn_sel in [
                "button[data-qa='texty_send_button']",
                "button[aria-label='Send message']",
                "//button[contains(@aria-label, 'Send message')]",
                "//button[@data-qa='texty_send_button']"
            ]:
                try:
                    if s_btn_sel.startswith("//"):
                        send_btn = driver.find_element(By.XPATH, s_btn_sel)
                    else:
                        send_btn = driver.find_element(By.CSS_SELECTOR, s_btn_sel)
                    if send_btn and send_btn.is_displayed():
                        break
                except Exception:
                    continue

            if send_btn:
                driver.execute_script("arguments[0].click();", send_btn)
                print("✓ Clicked Slack Send button.")
                time.sleep(1.0)
            else:
                print("  Trying Ctrl+Enter...")
                ActionChains(driver).key_down(Keys.CONTROL).send_keys(Keys.ENTER).key_up(Keys.CONTROL).perform()
                time.sleep(1.0)
        except Exception as e:
            print(f"⚠ Error on send retry: {e}")

        for _ in range(6):
            if is_box_cleared() or is_text_in_messages():
                sent_confirmed = True
                break
            time.sleep(0.5)

    if sent_confirmed:
        print("✅ Slack message CONFIRMED sent!")
        show_toast(driver, f"Slack sent & confirmed → {original_tech}")
        time.sleep(1.0)

        CLIPBOARD_URL = "https://automationclipboard.netlify.app/"
        print(f"  Returning home to: {CLIPBOARD_URL}")
        driver.get(CLIPBOARD_URL)

        try:
            WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ).until(
                lambda d: d.execute_script("return document.readyState") == "complete"
            )
            if "automationclipboard.netlify.app" not in (driver.current_url or "").lower():
                print("✗ Did not return to the Service Clipboard.")
                alert_failure(driver, "RETURN TO CLIPBOARD FAILED!")
            else:
                print("✓ Back at Service Clipboard.")
                show_toast(driver, "Slack sent — back home")
        except TimeoutException:
            print("⚠ Clipboard page did not finish loading.")
            alert_failure(driver, "CLIPBOARD LOAD FAILED!")
    else:
        print("❌ ERROR: Could not confirm that Slack message was sent!")
        alert_failure(driver, "SLACK MSG NOT SENT!")
        time.sleep(2.0)

    # Wait a second before returning
    print("⏳ Waiting a moment before proceeding...")
    time.sleep(1.0)
    return sent_confirmed

# ----------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------
def main():
    print("=" * 60)
    print("Selenium Automation - Customer Creation Workflow")
    print("=" * 60)
    print(f"\nConnecting to existing Chrome session at {DEBUGGER_ADDRESS}")

    options = webdriver.ChromeOptions()
    options.add_experimental_option("debuggerAddress", DEBUGGER_ADDRESS)

    driver = None
    try:
        driver = webdriver.Chrome(options=options)
        print("✓ Connected successfully.\n")

       

        clipboard_data = step1_read_clipboard(driver)

        print("\n" + "=" * 60)
        print("DATA COLLECTED SUCCESSFULLY!")
        print("=" * 60)
        show_toast(driver, "Data collected")

        saved_copy_text = step_quick_save(driver)
        if not saved_copy_text:
            saved_copy_text = " ".join(
                str(clipboard_data.get(key, "")).strip()
                for key in (
                    "firstName", "lastName", "phoneInput", "address",
                    "deviceProblem", "note", "sc"
                )
                if str(clipboard_data.get(key, "")).strip()
            )
            if saved_copy_text:
                print("✓ Rebuilt Slack text from collected clipboard fields.")

        print(f"\nAutomatically navigating to {TARGET_URL} ...")
        driver.get(TARGET_URL)
        time.sleep(2)
        show_toast(driver, "Navigated to company site")

        step3_click_create_new_customer(driver)
        step4_fill_customer_info(driver, clipboard_data)

        original_tech = clipboard_data.get("techSelect", "")
        step5_select_lead_source(driver, original_tech)

        step6_disable_automatic_review(driver)

        step7_fill_notes(driver, clipboard_data)
        step7b_fill_internal_notes(driver, clipboard_data)
        step8_add_tag(driver)
        step9_click_next(driver)

        print("\n⏳ Waiting for the next page to load...")
        time.sleep(2)

        step10_select_service_type(driver)

        device_problem = clipboard_data.get("deviceProblem", "")
        step11_select_appliance_service(driver, device_problem)

        step12_select_brand(driver, device_problem)

        step13_fill_item_price(driver, clipboard_data)

        scheduled_date = clipboard_data.get("scheduledDate", datetime.now().strftime("%m/%d/%Y"))
        step14_fill_scheduled_date(driver, scheduled_date)

        start_time = clipboard_data.get("startTime", "")
        end_time   = clipboard_data.get("endTime", "")
        step15_select_start_time(driver, start_time)
        step16_select_end_time(driver, end_time)

        technician = clipboard_data.get("techSelect", "")
        search_name = step17_select_technician(driver, technician)

        step17b_review_and_next(driver, clipboard_data, search_name, original_tech, scheduled_date)

        # ── Step 18: Create Order + FAILURE CHECK ──
        order_ok = step18_click_create_order(driver)

        if not order_ok:
            print("\n" + "=" * 60)
            print("❌ ORDER CREATION FAILED — STOPPING")
            print("=" * 60)
            print("Slack step SKIPPED. Check the browser for validation errors.")
            alert_failure(driver, "ORDER FAILED!")
            return

        # ── Step 18b: Find the ORD number ──
        phone_number = clipboard_data.get("phoneInput", "")
        first_name   = clipboard_data.get("firstName", "")
        last_name    = clipboard_data.get("lastName", "")
        order_number = step18b_find_order_number(driver, phone_number, first_name, last_name)

        # ── Step 20: Send Slack message in same tab ──
        slack_sent = step20_send_slack_message(
            driver, original_tech, saved_copy_text, order_number
        )

        print("\n" + "=" * 60)
        print("✅ AUTOMATION COMPLETED!")
        print("=" * 60)
        print("Browser left open. You may now continue manually.")
        show_toast(driver, "All done!")

    except Exception as e:
        print(f"\n❌ A critical error occurred: {e}")
        import traceback
        traceback.print_exc()
    finally:
        print("\nScript finished. Browser remains open.")

if __name__ == "__main__":
    main()