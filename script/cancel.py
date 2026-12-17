"""
Selenium automation script for canceling an existing order in Solution Appliances Repair SaaS.
Connects to an existing Chrome instance via remote debugging on 127.0.0.1:9222.
"""

import os
import sys
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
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
    set_react_input_value,
    show_toast,
)


def resolve_cancel_reason(raw_reason):
    """Return trimmed reason text, or '.' when no reason was provided in clipboard."""
    cleaned = str(raw_reason or "").strip()
    return cleaned if cleaned else "."


def step1_read_cancel_box(driver):
    """
    Step 1: Read ORD number (#cancelOrdInput) and reason (#cancelReasonInput) from the
    clipboard's cancel box, falling back to environment variables if missing.
    """
    print("\n--- STEP 1: Reading Cancel Box from Service Clipboard ---")
    wait = WebDriverWait(driver, 10, poll_frequency=POLL_FREQ)

    try:
        ord_el = wait.until(EC.presence_of_element_located((By.ID, "cancelOrdInput")))
        ord_raw = (ord_el.get_attribute("value") or "").strip()
    except Exception:
        ord_raw = ""

    if not ord_raw:
        ord_raw = os.environ.get("CANCEL_ORD", "").strip()

    ord_num = clean_ord_number(ord_raw)

    try:
        reason_el = driver.find_element(By.ID, "cancelReasonInput")
        reason_raw = reason_el.get_attribute("value") or ""
    except Exception:
        reason_raw = os.environ.get("CANCEL_REASON", "")

    reason = resolve_cancel_reason(reason_raw)

    print(f"✓ ORD Number:    ORD-{ord_num}")
    print(f"✓ Cancel Reason: '{reason}'")

    if not ord_num:
        print("✗ ERROR: ORD number is empty.")
        show_toast(driver, "Enter an ORD number first!")
        sys.exit(1)

    return {
        "ord_num": ord_num,
        "reason": reason,
    }


def step3_click_cancel_button(driver):
    """Step 3: Find the 'Cancel' button on the order page and click it."""
    print("\n--- STEP 3: Finding and clicking 'Cancel' button ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    try:
        wait.until(lambda d: d.execute_script("return document.readyState") == "complete")
    except TimeoutException:
        pass

    xpath_patterns = [
        "//button[normalize-space(.)='Cancel']",
        (
            "//button[contains(normalize-space(.), 'Cancel') "
            "and not(contains(normalize-space(.), 'Cancel Order')) "
            "and not(contains(normalize-space(.), 'Canceled')) "
            "and not(contains(normalize-space(.), 'Cancelled'))]"
        ),
        "//*[@role='button' and normalize-space(.)='Cancel']",
        "//a[normalize-space(.)='Cancel']",
        "//*[normalize-space(.)='Cancel' and (self::button or ancestor::button)]",
    ]

    cancel_btn, matched_xp = find_clickable_by_xpaths(driver, xpath_patterns, timeout=WAIT_TIMEOUT)
    if not cancel_btn:
        print("✗ ERROR: Could not find 'Cancel' button on order page.")
        sys.exit(1)

    print(f"✓ Found 'Cancel' button using: {matched_xp}")
    click_element(driver, cancel_btn)
    print("✓ Clicked 'Cancel' button.")
    show_toast(driver, "Opened Cancel dialog")


def step4_fill_cancel_reason(driver, reason_text):
    """Step 4: Find id='reason' and enter the cancel reason (or '.' if blank)."""
    print(f"\n--- STEP 4: Filling id='reason' with '{reason_text}' ---")
    wait = WebDriverWait(driver, WAIT_TIMEOUT, poll_frequency=POLL_FREQ)

    try:
        reason_field = wait.until(EC.element_to_be_clickable((By.ID, "reason")))
    except TimeoutException:
        print("✗ ERROR: Could not find reason box id='reason'.")
        sys.exit(1)

    set_react_input_value(driver, reason_field, reason_text)
    print(f"✓ Entered reason into id='reason': '{reason_text}'")
    show_toast(driver, f"Reason: {reason_text}")


def step5_confirm_cancel_and_return(driver, clipboard_handle):
    """Step 5: Click 'Cancel Order', wait 4 seconds, close tab, and return to clipboard."""
    print("\n--- STEP 5: Clicking 'Cancel Order' button ---")

    cancel_order_xpaths = [
        "//button[normalize-space(.)='Cancel Order']",
        "//button[contains(normalize-space(.), 'Cancel Order')]",
        "//*[@role='button' and contains(normalize-space(.), 'Cancel Order')]",
        "//*[contains(text(), 'Cancel Order')]/ancestor-or-self::button",
        "//*[contains(text(), 'Cancel Order')]",
    ]

    confirm_btn, matched_xp = find_clickable_by_xpaths(driver, cancel_order_xpaths, timeout=WAIT_TIMEOUT)
    if not confirm_btn:
        print("✗ ERROR: 'Cancel Order' button not found.")
        sys.exit(1)

    print(f"✓ Found 'Cancel Order' button using: {matched_xp}")
    click_element(driver, confirm_btn)

    print("✓ Clicked 'Cancel Order'. Closing tab in 4s...")
    show_toast(driver, "Canceled Order! Closing tab in 4s...")
    close_tab_and_return_to_clipboard(
        driver, clipboard_handle, "Order canceled successfully!", wait_seconds=4
    )


def main():
    print("=" * 60)
    print("Starting Order Cancel Automation (cancel.py)")
    print("=" * 60)

    driver = connect_chrome()

    clipboard_handle = find_clipboard_tab(driver)
    if not clipboard_handle:
        print("✗ ERROR: Service Clipboard tab not found in Chrome.")
        sys.exit(1)

    info = step1_read_cancel_box(driver)
    open_order_tab(driver, info["ord_num"])
    step3_click_cancel_button(driver)
    step4_fill_cancel_reason(driver, info["reason"])
    step5_confirm_cancel_and_return(driver, clipboard_handle)

    print("\n" + "=" * 60)
    print("✓ Cancel workflow completed!")
    print("=" * 60)


if __name__ == "__main__":
    main()
