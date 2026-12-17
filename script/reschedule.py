"""
Selenium automation script for rescheduling an existing order in Solution Appliances Repair SaaS.
Connects to an existing Chrome instance via remote debugging on 127.0.0.1:9222.
"""

import os
import re
import sys
from datetime import datetime, timedelta
import pytz
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait, Select
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException

from order_helpers import (
    WAIT_TIMEOUT,
    POLL_FREQ,
    clean_ord_number,
    click_element,
    close_tab_and_return_to_clipboard,
    connect_chrome,
    find_clickable_by_xpaths,
    find_clipboard_tab,
    open_order_tab,
    show_toast,
)


def resolve_date_str(day_label, data_date=""):
    """Convert a day label ('Today', 'Tomorrow', 'Monday', or MM/DD/YYYY) into MM/DD/YYYY."""
    if re.match(r"^\d{2}/\d{2}/\d{4}$", str(data_date or "").strip()):
        return str(data_date).strip()
    if re.match(r"^\d{2}/\d{2}/\d{4}$", str(day_label or "").strip()):
        return str(day_label).strip()

    central = pytz.timezone("America/Chicago")
    today = datetime.now(central).replace(hour=0, minute=0, second=0, microsecond=0)
    label = (day_label or "Today").strip()
    if label == "Today":
        target = today
    elif label == "Tomorrow":
        target = today + timedelta(days=1)
    else:
        weekday_map = {
            "Monday": 0, "Tuesday": 1, "Wednesday": 2,
            "Thursday": 3, "Friday": 4, "Saturday": 5, "Sunday": 6
        }
        target_idx = weekday_map.get(label, today.weekday())
        days_until = (target_idx - today.weekday()) % 7
        if days_until == 0:
            days_until = 7
        target = today + timedelta(days=days_until)
    return target.strftime("%m/%d/%Y")


def step1_read_reschedule_box(driver):
    """
    Step 1: Read ORD number, date, start time, and end time from the
    clipboard's reschedule box (with environment variable fallback).
    """
    print("\n--- STEP 1: Reading Reschedule Box from Service Clipboard ---")
    wait = WebDriverWait(driver, 10, poll_frequency=POLL_FREQ)

    try:
        ord_el = wait.until(EC.presence_of_element_located((By.ID, "rescheduleOrdInput")))
        ord_raw = (ord_el.get_attribute("value") or "").strip()
    except Exception:
        ord_raw = ""

    if not ord_raw:
        ord_raw = os.environ.get("RESCHEDULE_ORD", "").strip()

    ord_num = clean_ord_number(ord_raw)

    try:
        date_el = driver.find_element(By.ID, "rescheduleDateSelect")
        sel_opt = Select(date_el).first_selected_option
        day_val = (sel_opt.get_attribute("value") or sel_opt.text or "Today").strip()
        data_date = (sel_opt.get_attribute("data-date") or "").strip()
        scheduled_date = resolve_date_str(day_val, data_date)
    except Exception:
        env_date = os.environ.get("RESCHEDULE_DATE", "").strip()
        scheduled_date = resolve_date_str(env_date, env_date)

    try:
        start_el = driver.find_element(By.ID, "rescheduleStartTime")
        sel_opt = Select(start_el).first_selected_option
        start_time = (sel_opt.text or sel_opt.get_attribute("value") or "").strip()
    except Exception:
        start_time = ""
    if not start_time:
        start_time = os.environ.get("RESCHEDULE_START", "9:00 AM").strip()

    try:
        end_el = driver.find_element(By.ID, "rescheduleEndTime")
        sel_opt = Select(end_el).first_selected_option
        end_time = (sel_opt.text or sel_opt.get_attribute("value") or "").strip()
    except Exception:
        end_time = ""
    if not end_time:
        end_time = os.environ.get("RESCHEDULE_END", "12:00 PM").strip()

    print(f"✓ ORD Number:      ORD-{ord_num}")
    print(f"✓ Reschedule Date: {scheduled_date}")
    print(f"✓ Start Time:      {start_time}")
    print(f"✓ End Time:        {end_time}")

    if not ord_num:
        print("✗ ERROR: ORD number is empty.")
        show_toast(driver, "Enter an ORD number first!")
        sys.exit(1)

    return {
        "ord_num": ord_num,
        "scheduled_date": scheduled_date,
        "start_time": start_time,
        "end_time": end_time,
    }


def step3_click_reschedule_button(driver):
    """Step 3: Find the 'Reschedule' button on the order page and click it."""
    print("\n--- STEP 3: Finding and clicking 'Reschedule' button ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    try:
        wait.until(lambda d: d.execute_script("return document.readyState") == "complete")
    except TimeoutException:
        pass

    xpath_patterns = [
        "//button[normalize-space(.)='Reschedule']",
        "//button[contains(., 'Reschedule') and not(contains(., 'Confirm'))]",
        "//a[contains(., 'Reschedule')]",
        "//*[@role='button' and contains(., 'Reschedule') and not(contains(., 'Confirm'))]",
        "//*[contains(text(), 'Reschedule') and not(contains(text(), 'Confirm'))]",
    ]

    resched_btn, matched_xp = find_clickable_by_xpaths(driver, xpath_patterns, timeout=WAIT_TIMEOUT)
    if not resched_btn:
        print("✗ ERROR: Could not find 'Reschedule' button on order page.")
        sys.exit(1)

    print(f"✓ Found 'Reschedule' button using: {matched_xp}")
    click_element(driver, resched_btn)
    print("✓ Clicked 'Reschedule' button.")
    show_toast(driver, "Opened Reschedule dialog")


def step4_fill_reschedule_date(driver, scheduled_date):
    """Step 4: Click id='reschedule-date' and set the chosen date."""
    print(f"\n--- STEP 4: Setting id='reschedule-date' to '{scheduled_date}' ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    input_field = wait.until(EC.element_to_be_clickable((By.ID, "reschedule-date")))
    click_element(driver, input_field)

    # Convert MM/DD/YYYY -> YYYY-MM-DD as well for native <input type="date"> support
    parts = scheduled_date.split("/")
    iso_date = f"{parts[2]}-{parts[0]}-{parts[1]}" if len(parts) == 3 else scheduled_date

    ActionChains(driver).key_down(Keys.CONTROL).send_keys("a").key_up(Keys.CONTROL).perform()
    input_field.send_keys(Keys.DELETE)
    input_field.send_keys(scheduled_date)
    input_field.send_keys(Keys.TAB)
    print(f"  Typed date: {scheduled_date}")

    val_now = (input_field.get_attribute("value") or "").strip()
    if val_now not in (scheduled_date, iso_date):
        try:
            driver.execute_script(
                """
                const el = arguments[0];
                const iso = arguments[1];
                const mdy = arguments[2];
                const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
                const valToSet = (el.type === 'date') ? iso : mdy;
                if (setter) setter.call(el, valToSet);
                else el.value = valToSet;
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
                el.dispatchEvent(new Event('blur', { bubbles: true }));
                """,
                input_field, iso_date, scheduled_date
            )
            print(f"✓ Date set via JS native setter ({input_field.get_attribute('value')})")
        except Exception as e:
            print(f"⚠ JS date fallback warning: {e}")
    else:
        print(f"✓ Date confirmed: {val_now}")

    show_toast(driver, f"Date: {scheduled_date}")


def select_time_element(driver, element_id, target_time, label):
    """Helper for Step 5 & Step 6: select time on #<element_id> (supports <select>, combobox, or <input>)."""
    print(f"\n--- Selecting {label} (id='{element_id}'): '{target_time}' ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    try:
        el = wait.until(EC.element_to_be_clickable((By.ID, element_id)))
    except TimeoutException:
        print(f"✗ ERROR: Element id='{element_id}' not found.")
        sys.exit(1)

    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", el)
    tag = el.tag_name.lower()

    if tag == "select":
        sel = Select(el)
        try:
            sel.select_by_visible_text(target_time)
            print(f"✓ Selected {label} (native select): {target_time}")
            show_toast(driver, f"{label}: {target_time}")
            return
        except Exception:
            for opt in sel.options:
                txt = (opt.text or "").strip()
                val = (opt.get_attribute("value") or "").strip()
                if target_time.lower() in txt.lower() or target_time.lower() == val.lower():
                    sel.select_by_visible_text(txt)
                    print(f"✓ Selected {label} (native partial): {txt}")
                    show_toast(driver, f"{label}: {txt}")
                    return
            print(f"✗ Could not select '{target_time}' in <select id='{element_id}'>.")
            sys.exit(1)

    if tag == "input" and (el.get_attribute("role") or "") != "combobox":
        click_element(driver, el)

        time_24 = target_time
        try:
            dt = datetime.strptime(target_time.strip(), "%I:%M %p")
            time_24 = dt.strftime("%H:%M")
        except Exception:
            pass

        input_type = (el.get_attribute("type") or "").lower()
        val_to_send = time_24 if input_type == "time" else target_time

        ActionChains(driver).key_down(Keys.CONTROL).send_keys("a").key_up(Keys.CONTROL).perform()
        el.send_keys(Keys.DELETE)
        el.send_keys(val_to_send)
        el.send_keys(Keys.TAB)

        cur_val = (el.get_attribute("value") or "").strip()
        if not cur_val:
            driver.execute_script(
                """
                const el = arguments[0];
                const v = arguments[1];
                const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
                if (setter) setter.call(el, v);
                else el.value = v;
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
                """,
                el, val_to_send
            )
        print(f"✓ Entered {label} into input: {val_to_send}")
        show_toast(driver, f"{label}: {target_time}")
        return

    click_element(driver, el)
    print(f"✓ Opened {label} dropdown")

    try:
        wait.until(EC.visibility_of_element_located((By.XPATH, "//*[@role='listbox'] | //*[@role='option']")))
    except TimeoutException:
        pass

    options = driver.find_elements(By.XPATH, "//*[@role='option']")
    selected = False
    for opt in options:
        try:
            txt = (opt.text or "").strip()
            if txt.lower() == target_time.lower():
                driver.execute_script("arguments[0].click();", opt)
                print(f"✓ Selected {label}: {txt}")
                selected = True
                break
        except Exception:
            continue

    if not selected:
        for opt in options:
            try:
                txt = (opt.text or "").strip()
                if target_time.lower() in txt.lower():
                    driver.execute_script("arguments[0].click();", opt)
                    print(f"✓ Selected {label} (contains): {txt}")
                    selected = True
                    break
            except Exception:
                continue

    if not selected:
        print(f"✗ Could not find option '{target_time}' for {label}.")
        sys.exit(1)

    show_toast(driver, f"{label}: {target_time}")


def step7_confirm_and_return(driver, clipboard_handle):
    """Step 7: Click 'Confirm Reschedule', wait 4 seconds, close tab, and return to clipboard."""
    print("\n--- STEP 7: Clicking 'Confirm Reschedule' ---")

    confirm_xpaths = [
        "//button[normalize-space(.)='Confirm Reschedule']",
        "//button[contains(., 'Confirm Reschedule')]",
        "//*[@role='button' and contains(., 'Confirm Reschedule')]",
        "//*[contains(text(), 'Confirm Reschedule')]/ancestor-or-self::button",
        "//*[contains(text(), 'Confirm Reschedule')]",
    ]

    confirm_btn, matched_xp = find_clickable_by_xpaths(driver, confirm_xpaths, timeout=WAIT_TIMEOUT)
    if not confirm_btn:
        print("✗ ERROR: 'Confirm Reschedule' button not found.")
        sys.exit(1)

    print(f"✓ Found 'Confirm Reschedule' button using: {matched_xp}")
    click_element(driver, confirm_btn)

    print("✓ Clicked 'Confirm Reschedule'. Waiting 4 seconds...")
    show_toast(driver, "Confirmed Reschedule! Closing tab in 4s...")
    close_tab_and_return_to_clipboard(
        driver, clipboard_handle, "Order rescheduled successfully!", wait_seconds=4
    )


def main():
    print("=" * 60)
    print("Starting Order Reschedule Automation (reschedule.py)")
    print("=" * 60)

    driver = connect_chrome()

    clipboard_handle = find_clipboard_tab(driver)
    if not clipboard_handle:
        print("✗ ERROR: Service Clipboard tab not found in Chrome.")
        sys.exit(1)

    info = step1_read_reschedule_box(driver)
    open_order_tab(driver, info["ord_num"])
    step3_click_reschedule_button(driver)
    step4_fill_reschedule_date(driver, info["scheduled_date"])
    select_time_element(driver, "reschedule-start", info["start_time"], "Start Time")
    select_time_element(driver, "reschedule-end", info["end_time"], "End Time")
    step7_confirm_and_return(driver, clipboard_handle)

    print("\n" + "=" * 60)
    print("✓ Reschedule workflow completed!")
    print("=" * 60)


if __name__ == "__main__":
    main()
