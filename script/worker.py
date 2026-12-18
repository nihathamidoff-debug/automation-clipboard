"""One child per execution. External writes have a durable intent and a separate receipt."""

import sys
import time
from contextlib import suppress
import re
from selenium.common.exceptions import WebDriverException
from job_store import Store, transition, now, CREATE
from appointment import Problem, validate
from runtime import diagnostic, browser_lock


class Halt(Exception):
    pass


class Worker:
    def __init__(self, store, jid):
        self.store, self.id = store, jid
        self.browser = None
        self.started = time.monotonic()
        self.base = self.job["elapsed"]

    @property
    def job(self):
        return self.store.get(self.id)

    def edit(self):
        return self.store.edit(self.id)

    def elapsed(self):
        return self.base + int((time.monotonic() - self.started) * 1000)

    def boundary(self):
        if not self.job["command"]:
            return
        with self.edit() as j:
            if not j["command"] or j["pending"]:
                return
            transition(j, "PAUSED" if j["command"] == "pause" else "CANCELLED")
            j.update(command="", elapsed=self.elapsed(), at=None)
        raise Halt()

    def step(self, stage, name, expected, fn, attempts=3):
        for attempt in range(1, attempts + 1):
            self.boundary()
            with self.edit() as j:
                transition(j, "RUNNING")
                j.update(stage=stage, step=name, attempt=attempt, at=now(), elapsed=self.elapsed())
            start = time.monotonic()
            result = dict(
                stage=stage, step=name, attempt=attempt, expected=expected, actual=None, error=None
            )
            error = cause = None
            if self.browser:
                self.browser.selector = ""
            try:
                if self.browser and self.browser.handle:
                    self.browser.context()
                result.update(actual=fn(), status="verified")
            except (Problem, WebDriverException, TimeoutError) as exc:
                cause = exc
                error = (
                    exc
                    if isinstance(exc, Problem)
                    else Problem(
                        type(exc).__name__, "Could not verify " + name + ". Inspect the automation tab."
                    )
                )
                if self.browser and error.info["category"] == "SYSTEM":
                    with suppress(WebDriverException):
                        if self.browser.login():
                            error = Problem(
                                "LOGIN", "Sign in in the automation tab, then resume.", category="LOGIN"
                            )
                retry = (
                    attempt < attempts and error.info["category"] == "SYSTEM" and not self.job["pending"]
                )
                result.update(
                    status="recovering" if retry else "failed", actual=error.actual, error=error.info
                )
            result["duration_ms"] = round((time.monotonic() - start) * 1000)
            with self.edit() as j:
                j["steps"].append(result)
                j.update(elapsed=self.elapsed(), at=None)
                if error and retry:
                    transition(j, "RETRYING")
                    j["retries"] += 1
            diagnostic(j, result, cause, getattr(self.browser, "selector", ""), self.store.path.parent)
            if not error:
                return result["actual"]
            if not retry:
                raise error
            time.sleep(0.2 * attempt)

    def intent(self, key):
        # Serialize the final pause/stop check and intent in one transaction.
        with self.edit() as j:
            if not j["command"]:
                self.record_intent(j, key)
                return
            transition(j, "PAUSED" if j["command"] == "pause" else "CANCELLED")
            j.update(command="", elapsed=self.elapsed(), at=None)
        raise Halt()

    @staticmethod
    def record_intent(j, key):
        allowed = {
            "run": {"crm", "slack"},
            "housecall": {"house_customer", "housecall", "crm", "slack"},
            "reschedule": {"reschedule"},
            "cancel": {"cancel"},
        }
        if key not in allowed.get(j["op"], set()):
            raise Problem("ACTION", "Invalid operation for this job.")
        if key == "crm" and j["op"] == "housecall" and "housecall" not in j["checks"]:
            raise Problem("HOUSECALL", "Missing Housecall receipt.")
        if j["pending"] or key in j["checks"] or j["state"] != "RUNNING":
            raise Problem("INTENT", "External action already attempted.", category="UNCERTAIN")
        if key == "slack" and ("crm" not in j["checks"] or not j["ord"]):
            raise Problem("NO_ORDER", "Missing verified order.")
        j.update(pending=key)
        if key == "slack":
            j["slack"] = "sending"

    def confirm(self, key, value=True):
        with self.edit() as j:
            if key == "crm" and not re.fullmatch(r"ORD-[0-9]+", str(value)):
                raise Problem("ORD", "Invalid order identifier.", category="UNCERTAIN")
            if j["pending"] != key or not value:
                raise Problem("EVIDENCE", "No matching external action.")
            j["checks"][key] = dict(at=now(), value=value)
            j["pending"] = ""
            if key == "crm":
                j.update(ord=value, message=j["p"]["summary"] + ", " + value, slack="pending")
            if key == "slack":
                j["slack"] = "confirmed"

    def fail(self, error):
        with self.edit() as j:
            category = error.info["category"]
            if j["pending"] or category == "UNCERTAIN":
                state = "NEEDS_REVIEW"
                if j["pending"] == "slack":
                    j["slack"] = "uncertain"
            elif category == "LOGIN":
                state = "WAITING_FOR_LOGIN"
            elif "crm" in j["checks"] and "slack" not in j["checks"]:
                state = "SLACK_FAILED"
                j["slack"] = "failed"
            elif category == "INPUT" and not j["checks"] and j["op"] in CREATE:
                state = "WAITING_FOR_CORRECTION"
            else:
                state = "FAILED"
            transition(j, state)
            j.update(
                error=error.info, last_error=error.info, elapsed=self.elapsed(), at=None, command=""
            )
        diagnostic(j, exc=error, folder=self.store.path.parent)

    def run(self, generation=None):
        from browser_manager import Browser

        try:
            with self.edit() as j:
                if j["state"] != "QUEUED" or generation and j["generation"] != generation:
                    return
                transition(j, "RUNNING")
                j.update(started=now())
            p, op = j["p"], j["op"]

            def validation():
                if not ({"crm", "cancel", "reschedule", "availability"} & j["checks"].keys()):
                    validate(p, op)
                return "Valid"

            self.step(1, "Validate appointment", "Valid", validation, 1)
            self.browser = Browser(self)
            self.step(2, "Connect to Chrome", "Dedicated tab", self.browser.connect)
            if op in CREATE:
                if op == "housecall" and "housecall" not in j["checks"]:
                    import housecallscript

                    housecallscript.run(self, p)
                import script

                if "crm" not in self.job["checks"]:
                    script.run(self, p)
                if "slack" not in self.job["checks"]:
                    script.step20_send_slack_message(self)
            elif op == "availability":
                import availability_api

                availability_api.run(self, p)
            else:
                import order_helpers

                if op not in self.job["checks"]:
                    order_helpers.run(self, p, op)

            def final():
                candidate = self.job
                transition(candidate, "COMPLETED")
                return "Verified"

            self.step(10, "Finalize", "Verified", final, 1)
            with self.edit() as j:
                transition(j, "COMPLETED")
                j.update(elapsed=self.elapsed(), finished=now(), step="Completed", command="")
            with suppress(Exception):
                self.browser.close()
        except Halt:
            pass
        except Problem as exc:
            self.fail(exc)
        except Exception as exc:
            diagnostic(self.job, exc=exc, folder=self.store.path.parent)
            self.fail(Problem(type(exc).__name__, "Unexpected error. Inspect the last checkpoint."))

        finally:
            # Release failed and stopped lookups as well. Keep login tabs for sign-in.
            if self.browser and self.browser.handle:
                with suppress(Exception):
                    job=self.job
                    if job["op"]=="availability" and job["state"] in ("FAILED","CANCELLED"):
                        self.browser.close()


if __name__ == "__main__":
    import os
    import threading

    store = Store()
    with browser_lock() as owned:
        if owned:
            deadline = threading.Timer(int(sys.argv[3]), os._exit, args=(124,))
            deadline.daemon = True
            deadline.start()
            Worker(store, sys.argv[1]).run(sys.argv[2])
