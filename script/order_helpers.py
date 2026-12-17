"""
Shared Selenium helpers for Solution Appliances Repair SaaS order workflows
(used by reschedule.py and cancel.py).
"""

import re
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
from selenium import webdriver
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.common.exceptions import NoSuchElementException

DEBUGGER_ADDRESS = "127.0.0.1:9222"
WAIT_TIMEOUT = 25
POLL_FREQ = 0.1
ORDERS_BASE_URL = "https://saas.solutionappliancesrepair.com/orders/ORD-"


def connect_chrome(debugger_address=DEBUGGER_ADDRESS):
    """Attach to an existing Chrome instance started with remote debugging."""
    options = webdriver.ChromeOptions()
    options.add_experimental_option("debuggerAddress", debugger_address)
    try:
        return webdriver.Chrome(options=options)
    except Exception as e:
        print(f"✗ ERROR: Could not connect to Chrome on {debugger_address}: {e}")
        sys.exit(1)


def show_toast(driver, message, duration=2500):
    """Display a non-blocking temporary status toast in the active tab."""
    try:
        safe_msg = str(message).replace("\\", "\\\\").replace("'", "\\'")
        js = f"""
        const toast = document.createElement('div');
        toast.innerText = '{safe_msg}';
        toast.style.position = 'fixed';
        toast.style.bottom = '20px';
        toast.style.left = '50%';
        toast.style.transform = 'translateX(-50%)';
        toast.style.backgroundColor = '#333';
        toast.style.color = '#fff';
        toast.style.padding = '10px 24px';
        toast.style.borderRadius = '8px';
        toast.style.zIndex = '2147483647';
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


def clean_ord_number(raw_ord):
    """Strip any 'ORD-' prefix and whitespace from an order identifier."""
    return re.sub(r"^ORD-?", "", str(raw_ord or ""), flags=re.IGNORECASE).strip()


def find_clipboard_tab(driver):
    """Locate the Service Clipboard tab and switch to it."""
    print("Looking for Service Clipboard tab...")
    for handle in driver.window_handles:
        driver.switch_to.window(handle)
        try:
            driver.find_element(By.ID, "firstName")
            print(f"✓ Found Service Clipboard tab: '{driver.title}' ({driver.current_url})")
            return handle
        except NoSuchElementException:
            continue
    return None


def open_order_tab(driver, ord_num):
    """Open https://saas.solutionappliancesrepair.com/orders/ORD-{ord_num} in a new tab."""
    target_url = f"{ORDERS_BASE_URL}{ord_num}"
    print(f"\n--- Opening {target_url} in a new tab ---")
    try:
        driver.switch_to.new_window("tab")
        driver.get(target_url)
    except Exception:
        driver.execute_script(f"window.open('{target_url}', '_blank');")
        time.sleep(0.4)
        driver.switch_to.window(driver.window_handles[-1])
    print(f"✓ Opened order tab: {driver.current_url}")
    return target_url


def find_clickable_by_xpaths(driver, xpath_patterns, timeout=WAIT_TIMEOUT):
    """
    Poll all XPath candidates in priority order so whichever pattern matches first
    becomes clickable immediately without waiting per-pattern timeouts.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        for xp in xpath_patterns:
            try:
                for el in driver.find_elements(By.XPATH, xp):
                    if el.is_displayed() and el.is_enabled():
                        return el, xp
            except Exception:
                continue
        time.sleep(POLL_FREQ)
    return None, None


def click_element(driver, element):
    """Scroll an element into view and click it, falling back to JS click if needed."""
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
    try:
        element.click()
    except Exception:
        driver.execute_script("arguments[0].click();", element)


def set_react_input_value(driver, element, value):
    """
    Type a value into an <input> or <textarea> and apply a React-compatible native
    property setter fallback if the DOM value does not match afterwards.
    """
    click_element(driver, element)
    ActionChains(driver).key_down(Keys.CONTROL).send_keys("a").key_up(Keys.CONTROL).perform()
    element.send_keys(Keys.DELETE)
    element.send_keys(value)

    current_val = element.get_attribute("value") or ""
    if current_val != value:
        driver.execute_script(
            """
            const el = arguments[0];
            const val = arguments[1];
            const proto = (el.tagName.toLowerCase() === 'textarea')
                ? window.HTMLTextAreaElement.prototype
                : window.HTMLInputElement.prototype;
            const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
            if (setter) setter.call(el, val);
            else el.value = val;
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
            """,
            element,
            value,
        )


def close_tab_and_return_to_clipboard(driver, clipboard_handle, toast_msg, wait_seconds=4):
    """Wait briefly so the SaaS request finishes, close the order tab, and focus Clipboard."""
    if wait_seconds > 0:
        time.sleep(wait_seconds)

    try:
        if len(driver.window_handles) > 1:
            driver.close()
            print("✓ Closed order tab.")
    except Exception as e:
        print(f"⚠ Could not close tab: {e}")

    try:
        if clipboard_handle and clipboard_handle in driver.window_handles:
            driver.switch_to.window(clipboard_handle)
        elif driver.window_handles:
            driver.switch_to.window(driver.window_handles[0])
        print(f"✓ Returned to Service Clipboard tab: '{driver.title}'")
        show_toast(driver, toast_msg)
    except Exception as e:
        print(f"⚠ Could not switch back to clipboard tab: {e}")
