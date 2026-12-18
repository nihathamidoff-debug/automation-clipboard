"""Browser ownership and read-back primitives shared by dispatch workflows."""

import json
import re
import time
from urllib.parse import urlsplit
from urllib.request import urlopen

from selenium import webdriver
from selenium.common.exceptions import (
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait, Select
from appointment import Problem, minutes

DEBUG = "127.0.0.1:9222"
CRM = "https://saas.solutionappliancesrepair.com"
HOUSE = "https://pro.housecallpro.com"
SLACK = "https://app.slack.com"


def view(j):
    handle = j["handle"]
    if handle and re.fullmatch(r"[a-zA-Z0-9_-]+", handle):
        with urlopen("http://" + DEBUG + "/json/activate/" + handle, timeout=2):
            return
    raise Problem("TAB", "No automation tab available.")


def norm(value):
    return " ".join(str(value).casefold().split())


def equal(a, b):
    return norm(a) == norm(b)


def same_time(a, b):
    return minutes(a) == minutes(b) >= 0


def locator(selector):
    if selector.startswith(("/", "(")):
        return By.XPATH, selector
    return By.CSS_SELECTOR, selector


def value(el):
    if el.tag_name == "select":
        return Select(el).first_selected_option.text.strip()
    return (el.get_property("value") or el.text or "").strip()


def write(el, text):
    el.send_keys(Keys.CONTROL + "a" + Keys.NULL, Keys.BACKSPACE)
    if text:
        el.send_keys(text)


class Browser:
    def __init__(self, w):
        self.w = w
        self.driver = None
        self.handle = ""
        self.clipboard = ""
        self.picking = False
        self.origin = ""

    def attach(self):
        options = webdriver.ChromeOptions()
        options.add_experimental_option("debuggerAddress", DEBUG)
        d = self.driver = webdriver.Chrome(options=options)
        d.set_page_load_timeout(25)
        d.set_script_timeout(10)
        return d

    def find_clipboard(self):
        # Discover tabs without selecting them. ChromeDriver's current handle
        # does not necessarily identify the tab visible to the dispatcher.
        pages = self.driver.execute_cdp_cmd("Target.getTargets", {})["targetInfos"]
        matches = []
        for page in pages:
            if page["type"] != "page":
                continue
            url = urlsplit(page["url"])
            if (url.scheme, url.netloc) in (
                ("http", "127.0.0.1:5000"), ("https", "automationclipboard.netlify.app")
            ) and url.path in ("", "/", "/index.html"):
                matches.append(page["targetId"])
        if self.clipboard in matches:
            return self.clipboard
        current = self.driver.current_window_handle
        if current in matches:
            return current
        if matches:
            return matches[0]
        raise Problem("CLIPBOARD", "Open Clipboard in the port 9222 Chrome session.", category="CONTEXT")

    def show_clipboard(self):
        self.picking = False
        self.clipboard = self.find_clipboard()
        # Activate the UI without changing Selenium's command destination.
        self.driver.execute_cdp_cmd("Target.activateTarget", {"targetId": self.clipboard})
        if self.driver.current_window_handle == self.clipboard:
            raise Problem("OWNERSHIP", "Lost the automation tab.", category="CONTEXT")
        self.wait(lambda: self.driver.execute_script("return document.hidden"), 3)

    def show_picker(self):
        self.context()
        self.driver.execute_cdp_cmd("Target.activateTarget", {"targetId": self.handle})
        self.picking = True

    def select_worker(self, handle):
        self.driver.switch_to.window(handle)
        if not self.picking:
            self.show_clipboard()
        if self.driver.current_window_handle != handle or handle == self.clipboard:
            raise Problem("OWNERSHIP", "Could not isolate the automation tab.", category="CONTEXT")

    def connect(self):
        d = self.attach()
        self.clipboard = self.find_clipboard()
        saved = self.w.job["handle"]
        handles = set(d.window_handles)
        reuse = False
        if saved and saved != self.clipboard and saved in handles:
            self.select_worker(saved)
            reuse = d.current_url.startswith(
                (CRM + "/", HOUSE + "/", SLACK + "/", "https://www.google.com/maps")
            )
        if not reuse:
            # Always restore the foreground before loading any business page.
            target = d.execute_cdp_cmd("Target.createTarget", {"url": "about:blank", "background": True})["targetId"]
            if target in handles:
                raise Problem("OWNERSHIP", "Could not establish a dedicated tab.")
            self.select_worker(target)
        self.handle = d.current_window_handle
        with self.w.edit() as j:
            j["handle"] = self.handle
        return "Dedicated tab"

    def mark_form(self):
        self.driver.execute_script("window.__dispatchJob=arguments[0]", self.w.id)

    def owns_form(self):
        return self.driver.execute_script("return window.__dispatchJob===arguments[0]", self.w.id)

    def context(self):
        try:
            if self.driver.current_window_handle != self.handle:
                self.select_worker(self.handle)
        except WebDriverException:
            if self.w.job["pending"]:
                raise
            d = self.attach()
            if self.handle not in d.window_handles:
                raise Problem(
                    "TAB_MISSING",
                    "Owned tab closed. Resume to start a fresh safe page.",
                    category="CONTEXT",
                )
            self.select_worker(self.handle)
        self.check_origin()

    def close(self):
        self.context()
        if (
            self.handle
            and self.driver.current_window_handle == self.handle
            and len(self.driver.window_handles) > 1
        ):
            self.driver.close()
            with self.w.edit() as j:
                j["handle"] = ""

    def login(self):
        if self.driver is None:
            return False
        url = urlsplit(self.driver.current_url)
        return bool(
            re.search(r"login|sign[-_]?in|/auth(?:/|$)|/sso", url.path, re.I)
            or any(
                e.is_displayed()
                for e in self.driver.find_elements(By.CSS_SELECTOR, "input[type=password]")
            )
        )

    def check_origin(self):
        url = self.driver.current_url
        if self.origin and not url.startswith(self.origin + "/"):
            if self.login() or self.origin == SLACK and "slack.com/" in url:
                raise Problem("LOGIN", "Sign in to the automation tab and resume.", category="LOGIN")
            raise Problem(
                "NAVIGATION", "Unexpected site. Inspect the automation tab.", category="CONTEXT"
            )

    def open(self, url):
        self.origin = ""
        self.context()
        self.origin = "https://" + urlsplit(url).netloc
        if not self.picking and not self.driver.execute_script("return document.hidden"):
            self.show_clipboard()
        self.driver.get(url)
        if not self.picking and not self.driver.execute_script("return document.hidden"):
            self.show_clipboard()
        self.check_origin()
        if self.login():
            raise Problem("LOGIN", "Sign in to the automation tab and resume.", category="LOGIN")
        return self.driver.current_url.split("?")[0]

    def wait(self, fn, seconds=5):
        return WebDriverWait(
            self.driver,
            seconds,
            poll_frequency=0.15,
            ignored_exceptions=(StaleElementReferenceException,),
        ).until(lambda _: fn())

    def visible(self, sel):
        return [e for e in self.driver.find_elements(*locator(sel)) if e.is_displayed()]

    def one(self, sel, timeout=5):
        self.selector = sel

        def find():
            els = self.visible(sel)
            if len(els) == 1 and els[0].is_enabled():
                return els[0]

        return self.wait(find, timeout)

    def verify(self, read, expected, match=equal, seconds=3):
        actual = None
        since = None

        def accepted():
            nonlocal actual, since
            self.check_origin()
            actual = read()
            if match(actual, expected):
                if since is None:
                    since = time.monotonic()
                return time.monotonic() - since >= 0.15
            since = None
            return False

        try:
            self.wait(accepted, seconds)
        except TimeoutException:
            raise Problem("VALUE_MISMATCH", "The site did not retain the expected value.", actual=actual)
        return actual

    def fill(self, sel, text, match=equal):
        el = self.one(sel)
        if not match(value(el), text):
            write(el, text)
            self.driver.execute_script("arguments[0].blur()", el)
            el = self.one(sel)
            if not match(value(el), text):
                self.driver.execute_script(
                    """
                  const e=arguments[0], proto=e instanceof HTMLTextAreaElement ?
                    HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
                  Object.getOwnPropertyDescriptor(proto,'value').set.call(e,arguments[1]);
                  for(const type of ['input','change','blur']) e.dispatchEvent(new Event(type,{bubbles:true}));
                """,
                    el,
                    text,
                )
        return self.verify(lambda: value(self.one(sel)), text, match)

    def choose(self, sel, target, match=equal, search=None):
        el = self.one(sel)
        if not match(value(el), target):
            if el.tag_name == "select":
                options = [x for x in Select(el).options if match(x.text, target)]
                if len(options) != 1:
                    raise Problem("OPTION", "No unique matching choice.")
                options[0].click()
            else:
                if el.get_attribute("aria-expanded") != "true":
                    el.click()
                if search:
                    write(self.one(search), target)

                def unique():
                    opts = [x for x in self.visible('[role="option"]') if match(x.text, target)]
                    return opts[0] if len(opts) == 1 else False

                self.wait(unique).click()
        return self.verify(lambda: value(self.one(sel)), target, match)
