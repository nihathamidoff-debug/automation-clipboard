"""Offline tests only. No driver launches, credentials or real orders."""

import json
import logging
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
import appointment as app
import script as crm
import housecallscript as hc
import availability_api as av
import cancel
from selenium.common.exceptions import TimeoutException
from browser_manager import Browser, same_time, CRM
from job_store import Store, transition
from worker import Worker, Halt
from runtime import browser_lock

P = dict(
    appointment_id="demo-1",
    firstName="Example",
    lastName="Test",
    phone="202-555-0134",
    address="1 Sample St, Example, TX 75001",
    sc="99",
    day="12/18/2099",
    tech="Emin",
    startTime="1:00 PM",
    endTime="4:00 PM",
    deviceProblem="LG fridge leaking",
    note="Test only",
)


class Validation(unittest.TestCase):
    def test_snapshot(self):
        p = app.validate(P)
        self.assertEqual(p["appliance"], "Refrigerator")
        self.assertEqual(p["brand"], "LG")
        self.assertEqual(p["zip"], "75001")
        self.assertIn("Note: Test only", p["summary"])

    def test_invalid_fields(self):
        for change in [
            dict(deviceProblem=""),
            dict(deviceProblem="unrecognized"),
            dict(tech=""),
            dict(tech="Fuad"),
            dict(day="Today"),
            dict(day="02/30/2099"),
            dict(startTime="11:00 PM"),
            dict(endTime="1:00 PM"),
            dict(phone="1234"),
        ]:
            with self.subTest(change=change), self.assertRaises(app.Problem):
                app.validate({**P, **change})

    def test_time(self):
        self.assertFalse(same_time("11:00 PM", "1:00 PM"))
        self.assertTrue(same_time("01:00PM", "13:00"))
        self.assertFalse(same_time("1:00 AM", "1:00 PM"))

    def test_wrong_tech(self):
        match = crm.service_fields(app.validate(P))["Technician"][2]
        self.assertFalse(match("George", "Emin"))
        self.assertFalse(match("Emin unrelated", "Emin"))
        self.assertTrue(match("Emin Mammad", "Emin"))

    def test_red_error(self):
        with self.assertRaises(app.Problem):
            crm.creation_evidence(crm.NEW, ["Error: failed to create order"])

    def test_conflict(self):
        with self.assertRaises(app.Problem) as exc:
            crm.creation_evidence(crm.NEW, ["Phone already exists"])
        self.assertEqual(exc.exception.info["field"], "phone")

    def test_login_redirect(self):
        b = Browser(None)
        b.driver = Mock(current_url=CRM + "/login")
        self.assertTrue(b.login())
        with self.assertRaises(app.Problem):
            crm.creation_evidence(CRM + "/login", [])

    def test_verified_order(self):
        for url, notice in [
            ("/orders", "Order successfully created ORD-123"),
            ("/orders/ORD-123", "Order successfully created!"),
        ]:
            self.assertEqual(crm.creation_evidence(CRM + url, [notice]), {"ord": "ORD-123"})

    def test_unrelated_orders(self):
        self.assertFalse(crm.creation_evidence(CRM + "/orders", ["ORD-1"]))
        for msgs in [
            ["Order successfully created", "ORD-33"],
            ["Order successfully created ORD-123 ORD-345"],
        ]:
            self.assertFalse(crm.creation_evidence(CRM + "/orders", msgs)["ord"])

    def test_schedule_readback(self):
        b = Mock()
        b.one.return_value.get_property.return_value = "11:00 PM"
        with self.assertRaises(app.Problem):
            crm.check_values(b, {"Start": hc.schedule_fields(P)["Start"]})

    def test_ambiguous_housecall(self):
        self.assertFalse(hc.job_receipt(["Saved"]))
        self.assertEqual(hc.job_receipt(["Job #123 successfully created"]), "123")

    def test_availability_failure(self):
        b = Mock()
        b.wait.side_effect = TimeoutException()
        with self.assertRaises(app.Problem):
            av.scrape_busy_windows(b, "Example", P["day"])
        self.assertIsNone(av.parse_windows("Busy windows\nFree windows"))
        self.assertIsNone(av.parse_windows("Loading\nFree windows\n1 PM - 4 PM"))
        self.assertEqual(
            av.parse_windows("Busy windows\nFree windows\n1 PM - 4 PM"),
            {"busy": [], "free": [(780, 960)]},
        )

    def test_cancellation_receipt(self):
        self.assertFalse(cancel.receipt(["ORD-3 canceled"], "ORD-1"))
        self.assertTrue(cancel.receipt(["ORD-1 canceled"], "ORD-1"))


class Journal(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.db = Store(self.folder)
        self.addCleanup(self.close_logs)

    def close_logs(self):
        logger = logging.getLogger("dispatcher." + str(self.folder))
        for h in list(logger.handlers):
            h.close()
            logger.removeHandler(h)

    def start(self):
        w = Worker(self.db, self.db.accept(P, "run")["id"])
        with w.edit() as j:
            transition(j, "RUNNING")
        return w

    def submitted(self):
        w = self.start()
        w.intent("crm")
        w.confirm("crm", "ORD-123")
        return w

    def test_duplicate_after_restart(self):
        self.submitted()
        for p in [P, dict(P, appointment_id="another", phone="(202) 555-0134")]:
            with self.assertRaises(app.Problem):
                Store(self.folder).accept(p, "run")

    def test_new_appointment(self):
        w = self.submitted()
        w.fail(app.Problem("OFFLINE", "Slack offline"))
        self.db.accept(dict(P, appointment_id="other", day="12/19/2099"), "run")

    def test_mutation_and_refresh(self):
        p = P.copy()
        j = self.db.accept(p, "run")
        p["phone"] = "changed"
        self.assertEqual(Store(self.folder).recent()[0]["p"]["phone"], P["phone"])
        self.assertEqual(self.db.active()["id"], j["id"])

    def test_concurrent_browser(self):
        barrier = threading.Barrier(2)

        def submit(op):
            barrier.wait()
            try:
                self.db.accept(
                    dict(P, appointment_id=op, day="12/19/2099" if op == "run" else P["day"]), op
                )
                return True
            except app.Problem:
                return False

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(submit, ["run", "housecall"])), 1)
        with browser_lock(self.folder) as a, browser_lock(self.folder) as b:
            self.assertTrue(a and not b)

    def test_interrupted_submit(self):
        w = self.start()
        w.intent("crm")
        Store(self.folder).interrupted(w.id)
        self.assertEqual(w.job["state"], "NEEDS_REVIEW")
        with self.assertRaises(app.Problem):
            self.db.control(w.id, "resume")
        with self.assertRaises(app.Problem):
            self.db.accept(P, "run")

    def test_crash_before_submit(self):
        w = self.start()
        self.db.interrupted(w.id)
        self.assertEqual(w.job["state"], "FAILED")
        self.assertEqual(self.db.control(w.id, "resume")["state"], "QUEUED")

    def test_corrections(self):
        w = self.start()
        w.fail(crm.rejection("Phone already exists"))
        self.assertEqual(w.job["state"], "WAITING_FOR_CORRECTION")
        self.db.control(w.id, "edit", {"phone": "202-555-0177"})
        self.assertEqual(w.job["state"], "QUEUED")
        self.assertEqual(w.job["p"]["phone"], "202-555-0177")
        with self.db.db() as c:
            self.assertEqual(
                json.loads(c.execute("SELECT original FROM jobs").fetchone()[0])["phone"], P["phone"]
            )

    def test_pause(self):
        w = self.start()
        self.db.control(w.id, "pause")
        with self.assertRaises(Halt):
            w.intent("crm")
        self.assertEqual(w.job["state"], "PAUSED")
        self.assertFalse(w.job["pending"])

    def test_recovery(self):
        w = self.start()
        fn = Mock(side_effect=[TimeoutException(), "ok"])
        w.step(3, "Phone", P["phone"], fn)
        self.assertEqual(w.job["retries"], 1)
        self.assertNotIn(P["phone"], (self.folder / "execution.log").read_text())

    def test_missing_ord(self):
        w = self.start()
        w.intent("crm")
        with w.edit() as j:
            j["creation_receipt"] = {"ord": ""}
        with self.assertRaises(app.Problem):
            crm.step18b_find_order_number(w)
        self.assertFalse(w.job["ord"])

    def test_ambiguous_submission(self):
        w = self.start()
        b = w.browser = Mock()
        b.driver.current_url = crm.NEW
        b.visible.return_value = []
        b.wait.side_effect = TimeoutException()
        with self.assertRaises(app.Problem) as exc:
            crm.step18_click_create_order(w)
        w.fail(exc.exception)
        self.assertEqual(w.job["state"], "NEEDS_REVIEW")
        b.one.return_value.click.assert_called_once()

    def test_uncertain_slack(self):
        w = self.submitted()
        w.intent("slack")
        w.fail(app.Problem("TIMEOUT", "Delivery unknown"))
        self.assertEqual(w.job["slack"], "uncertain")
        with self.assertRaises(app.Problem):
            self.db.control(w.id, "slack")

    @patch("browser_manager.Browser")
    def test_independent_retry(self, B):
        w = self.submitted()
        w.fail(app.Problem("OFFLINE", "Slack offline"))
        self.assertEqual(w.job["state"], "SLACK_FAILED")
        self.assertTrue(w.job["message"].endswith("ORD-123"))
        self.db.control(w.id, "slack")
        B.return_value.connect.return_value = "Dedicated tab"
        with patch.object(crm, "run") as create, patch.object(
            crm, "step20_send_slack_message", side_effect=post
        ):
            Worker(self.db, w.id).run()
            create.assert_not_called()
        self.assertEqual(w.job["state"], "COMPLETED")

    @patch("browser_manager.Browser")
    def test_housecall_to_crm(self, B):
        B.return_value.connect.return_value = "Dedicated tab"
        w = Worker(self.db, self.db.accept(P, "housecall")["id"])
        identities = []

        def save(key, worker, p):
            identities.append((worker.id, p["appointment_id"], p["phone"]))
            worker.intent(key)
            worker.confirm(key, "ORD-123" if key == "crm" else "234")

        with patch.object(hc, "run", side_effect=lambda w, p: save("housecall", w, p)), patch.object(
            crm, "run", side_effect=lambda w, p: save("crm", w, p)
        ), patch.object(crm, "step20_send_slack_message", side_effect=post):
            w.run()
        self.assertEqual(w.job["state"], "COMPLETED")
        self.assertEqual(identities, [(w.id, P["appointment_id"], P["phone"])] * 2)


def post(w):
    w.intent("slack")
    w.confirm("slack")


class LauncherAPI(unittest.TestCase):
    """Actual local HTTP contract, temporary store, no worker or browser."""

    def setUp(self):
        import launch

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.server = launch.ThreadingHTTPServer(("127.0.0.1", 0), launch.LauncherHandler)
        self.server.store = Store(Path(temp.name))
        self.server.health = {"browser": False}
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.04,), daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)

    def request(self, path, data=None, origin="http://127.0.0.1:5000", header="2"):
        import http.client

        conn = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        try:
            conn.request(
                "POST" if data else "GET",
                path,
                json.dumps(data) if data else None,
                headers={
                    "Host": "127.0.0.1:5000",
                    "Origin": origin,
                    "Content-Type": "application/json",
                    "X-Clipboard": header,
                },
            )
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def test_origins_and_headers(self):
        self.assertEqual(self.request("/run", P, origin="https://untrusted.invalid")[0], 403)
        self.assertEqual(self.request("/run", P, header="")[0], 403)
        self.assertEqual(self.request("/jobs", origin="null")[0], 403)
        self.assertEqual(self.request("/jobs.sqlite3")[0], 404)

    def test_refresh_and_concurrent_lookup(self):
        status, j = self.request("/run", P)
        self.assertEqual(status, 202)
        self.assertEqual(self.request("/jobs")[1]["jobs"][0]["job_id"], j["job_id"])
        self.assertEqual(self.request("/jobs/" + j["id"])[1]["p"]["phone"], P["phone"])
        self.assertEqual(
            self.request(
                "/open-smart-assign",
                dict(appointment_id="lookup", zip="75001", mode="maps", day=P["day"]),
            )[0],
            409,
        )
        self.assertEqual(self.request("/run", P)[0], 409)
        self.assertEqual(self.request("/")[1]["launcher"], "Clipboard2")
        self.assertEqual(
            self.request("/control", {"id": j["id"], "action": "pause"})[1]["command"], "pause"
        )

    def test_prevalidation(self):
        self.assertEqual(self.request("/run", dict(P, day="yesterday"))[0], 422)
        self.assertEqual(
            self.request("/run-cancel", dict(appointment_id="action", ord="12/3", reason="test"))[0], 422
        )
        self.assertFalse(self.server.store.active())

    def test_duplicate_receipt(self):
        db = self.server.store

        def new_worker(p):
            w = Worker(db, db.accept(p, "run")["id"])
            with w.edit() as j:
                transition(j, "RUNNING")
            w.intent("crm")
            return w

        w = new_worker(P)
        w.confirm("crm", "ORD-123")
        post(w)
        with w.edit() as j:
            transition(j, "COMPLETED")
        w2 = new_worker(dict(P, appointment_id="b", day="12/19/2099"))
        with self.assertRaises(app.Problem):
            w2.confirm("crm", "ORD-123")
        self.assertEqual(w2.job["pending"], "crm")

    def test_positive_receipt(self):
        db = self.server.store
        w = Worker(db, db.accept(P, "run")["id"])
        with w.edit() as j:
            transition(j, "RUNNING")
        b = w.browser = Mock()
        b.visible.return_value = []
        b.driver.current_url = crm.NEW
        b.login.return_value = False
        b.driver.execute_script.return_value = ["Order Successfully Created! ORD-415"]

        def callback(fn, timeout):
            b.driver.current_url = CRM + "/orders"
            return fn()

        b.wait.side_effect = callback
        crm.step18_click_create_order(w)
        self.assertEqual(crm.step18b_find_order_number(w), "ORD-415")
        self.assertEqual(db.get(w.id)["ord"], "ORD-415")

    def test_no_blind_retries_after_worker_interruption(self):
        db = self.server.store
        w = Worker(db, db.accept(P, "housecall")["id"])
        with w.edit() as j:
            transition(j, "RUNNING")
        w.intent("house_customer")
        w.confirm("house_customer")
        w.intent("housecall")
        db.interrupted(w.id)
        self.assertEqual(w.job["state"], "NEEDS_REVIEW")
        with self.assertRaises(app.Problem):
            db.control(w.id, "resume")

    def test_dedicated_tab(self):
        db = self.server.store
        w = Worker(db, db.accept(P, "run")["id"])
        b = Browser(w)
        d = Mock(current_window_handle="clipboard", window_handles=["clipboard", "unrelated"])

        def cdp(command, params):
            if command == "Target.getTargets":
                return {"targetInfos": [{"type":"page","url":"http://127.0.0.1:5000/index.html","targetId":"clipboard"}]}
            if command == "Target.createTarget":
                self.assertEqual(params, {"url":"about:blank","background":True})
                d.window_handles = ["clipboard","owned","unrelated"]
                return {"targetId":"owned"}
            if command == "Target.activateTarget":
                d.foreground = params["targetId"]

        d.execute_cdp_cmd.side_effect = cdp
        d.switch_to.window.side_effect = lambda h: setattr(d, "current_window_handle", h)
        with patch("browser_manager.webdriver.Chrome", return_value=d):
            b.connect()
        self.assertEqual(w.job["handle"], "owned")
        self.assertEqual(d.foreground, "clipboard")
        b.show_picker()
        self.assertEqual(d.foreground, "owned")
        b.show_clipboard()
        self.assertEqual(d.foreground, "clipboard")
        self.assertEqual(d.current_window_handle, "owned")
        d.current_window_handle = "unrelated"
        b.close()
        d.close.assert_called_once()
        self.assertEqual(d.current_window_handle, "owned")
        d.get.assert_not_called()

    def test_slack_empty_composer_not_success(self):
        db = self.server.store
        w = Worker(db, db.accept(P, "run")["id"])
        with w.edit() as j:
            transition(j, "RUNNING")
        w.intent("crm")
        w.confirm("crm", "ORD-145")
        b = w.browser = Mock()
        b.driver.current_url = w.job["destination"]
        box = Mock()
        box.get_property.return_value = w.job["message"]
        b.visible.side_effect = lambda sel: [] if sel == crm.MESSAGES else [box]
        b.verify.side_effect = TimeoutException()
        with self.assertRaises(app.Problem):
            crm.send_once(w, w.job["destination"], w.job["message"])
        box.send_keys.assert_called_once()
        self.assertEqual(w.job["pending"], "slack")

    def test_login_guard(self):
        b = Browser(None)
        b.driver = Mock(current_url=CRM + "/login")
        b.origin = CRM
        b.driver.window_handles = ["owned"]
        b.handle = "owned"
        b.driver.current_window_handle = "owned"
        with self.assertRaises(app.Problem) as err:
            b.open(crm.NEW)
        self.assertEqual(err.exception.info["category"], "LOGIN")


class ResumeGuard(unittest.TestCase):
    def test_same_job_service_resume(self):
        for owned in (True, False):
            w = Mock()
            w.job = {"changed": ["startTime"], "customer_tab": "owned"}
            b = w.browser
            b.driver.current_url = crm.NEW
            b.handle = "owned"
            b.owns_form.return_value = owned
            b.visible.return_value = [Mock()]
            w.edit.return_value = unittest.mock.MagicMock()
            with patch.object(crm, "customer") as customer:
                crm.run(w, app.validate(P))
                self.assertEqual(customer.call_count, int(not owned))

    def test_unrelated_navigation(self):
        with self.assertRaises(app.Problem):
            crm.creation_evidence("https://example.invalid/orders", ["Order successfully created ORD-7"])
        self.assertFalse(
            crm.creation_evidence(CRM + "/orders/ORD-42", ["No order successfully created"])
        )

    def test_schedule_cannot_replace_wrong_start(self):
        b = Mock()
        el = b.one.return_value
        el.tag_name = "input"
        el.get_property.return_value = "11:00 PM"
        b.visible.return_value = [el]
        el.text = "11:00 PM"

        def wait(fn):
            if not fn():
                raise TimeoutException()

        b.wait.side_effect = wait
        with self.assertRaises(TimeoutException):
            hc.select_housecall_time_field(b, "#newStartDate", "1:00 PM")
        el.click.assert_called_once()


class AvailabilityResults(unittest.TestCase):
    def test_dispatch_windows_by_technician_and_selected_day(self):
        rows = {"free": [(480, 1260)], "busy": []}
        windows = [av.display((h * 60, end * 60)) for h, end in (
            (9, 12), (10, 13), (11, 14), (12, 15), (13, 16),
            (14, 17), (15, 18), (16, 19), (17, 19), (18, 20),
        )]
        for date in range(14, 21):  # Monday through Sunday
            day = f"12/{date}/2026"
            for tech in ("George Muradi", "Sharif Aa"):
                self.assertEqual(av.available_slots(rows, -1, tech, day), windows[2:])
            self.assertEqual(av.available_slots(rows, -1, "Edem Sary", day), windows)
            self.assertEqual(av.available_slots(rows, -1, "Emin Mammad", day),
                             windows[:7] if date <= 17 else windows)

    def test_partial_conflict_and_adjacent_bookings(self):
        rows = {"free": [(540, 900)], "busy": [(719, 720)]}
        self.assertEqual(av.available_slots(rows, -1, "Edem Sary", P["day"]),
                         ["12:00 PM - 3:00 PM"])

    def test_louisville_edem_only(self):
        for zip_code in ("40202", "40258", "40031", "40165"):
            for mode in ("maps", "direct"):
                lookup = app.validate(dict(P, zip=zip_code, mode=mode, tech="Emin Mammad"), "availability")
                self.assertEqual((lookup["mode"], lookup["tech"]), ("direct", "Edem Sary"))
            order = dict(P, address=f"12345 Sample St, KY {zip_code}-1234")
            with self.assertRaises(app.Problem):
                app.validate(order)
            self.assertEqual(app.validate(dict(order, tech="Edem"))["zip"], zip_code)

    def test_free_intervals_and_notes(self):
        rows=av.parse_windows("Appliance error code\nBUSY WINDOWS\n1:00 PM - 3:00 PM\nFREE WINDOWS\n5:00 PM - 9:00 PM")
        self.assertEqual(av.available_slots(rows, -1, "Edem Sary", P["day"]), ["5:00 PM - 7:00 PM", "6:00 PM - 8:00 PM"])
        self.assertEqual(av.available_slots(rows, 18*60+10, "Edem Sary", P["day"]), [])

    def test_busy_excluded(self):
        rows={"free":[(540,900)],"busy":[(600,660)]}
        self.assertEqual(av.available_slots(rows, -1, "George Muradi", P["day"]), ["11:00 AM - 2:00 PM", "12:00 PM - 3:00 PM"])
