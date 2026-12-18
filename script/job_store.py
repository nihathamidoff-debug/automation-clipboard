"""Small transactional job journal. Only one queued/running browser owner at a time."""

import json
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from appointment import Problem, validate, fingerprint, EDITABLE, TECH_TO_SLACK_URL

HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "AutomationClipboard"
ACTIVE = {"QUEUED", "RUNNING", "RETRYING"}
REST = {"FAILED", "PAUSED", "WAITING_FOR_CORRECTION", "WAITING_FOR_LOGIN", "SLACK_FAILED"}
TRANSITIONS = {
    "QUEUED": {"RUNNING", "FAILED", "CANCELLED", "PAUSED"},
    "RUNNING": REST | {"RETRYING", "COMPLETED", "NEEDS_REVIEW", "CANCELLED"},
    "RETRYING": REST | {"RUNNING", "NEEDS_REVIEW", "CANCELLED"},
    **{s: {"QUEUED", "CANCELLED"} for s in REST},
}
CREATE = ("run", "housecall")


def now():
    return time.time_ns() // 1000000


def transition(j, state):
    if state != j["state"] and state not in TRANSITIONS.get(j["state"], ()):
        raise Problem("STATE", "That action is unavailable at this checkpoint.")
    if j.get("pending") and state not in ("RUNNING", "NEEDS_REVIEW"):
        raise Problem("UNCERTAIN", "Check the external result before continuing.")
    if state == "COMPLETED":
        required = {
            "run": ["crm", "slack"],
            "housecall": ["housecall", "crm", "slack"],
            "availability": ["availability"],
            "cancel": ["cancel"],
            "reschedule": ["reschedule"],
        }
        if not all(k in j["checks"] for k in required[j["op"]]):
            raise Problem("CHECKPOINT", "Missing completion evidence.")
    j["state"] = state


class Store:
    def __init__(self, folder=HOME):
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / "jobs.sqlite3"
        with self.db() as c:
            c.execute(
                """CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, aid TEXT, op TEXT, key TEXT, state TEXT,
                original TEXT NOT NULL, data TEXT NOT NULL, updated INTEGER)"""
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS receipts(ord TEXT PRIMARY KEY, job_id TEXT UNIQUE NOT NULL)"
            )
            c.execute("CREATE INDEX IF NOT EXISTS job_lookup ON jobs(aid,key)")
            c.execute("CREATE INDEX IF NOT EXISTS job_status ON jobs(state,updated)")

    @contextmanager
    def db(self, write=False):
        c = sqlite3.connect(self.path, timeout=5)
        try:
            with c:
                if write:
                    c.execute("BEGIN IMMEDIATE")
                yield c
        finally:
            c.close()

    @staticmethod
    def read(c, jid):
        row = c.execute("SELECT data FROM jobs WHERE id=?", (jid,)).fetchone()
        if not row:
            raise Problem("UNKNOWN", "Unknown job.")
        return json.loads(row[0])

    def get(self, jid):
        with self.db() as c:
            return self.read(c, jid)

    def recent(self, since=0):
        with self.db() as c:
            rows = c.execute("SELECT data FROM jobs WHERE updated>=? ORDER BY updated DESC", (since,))
            return [json.loads(row[0]) for row in rows]

    def active(self):
        with self.db() as c:
            row = c.execute(
                "SELECT data FROM jobs WHERE state IN ('QUEUED','RUNNING','RETRYING') LIMIT 1"
            ).fetchone()
            return json.loads(row[0]) if row else None

    @staticmethod
    def save(c, j):
        if j["ord"]:
            c.execute("INSERT OR IGNORE INTO receipts VALUES(?,?)", (j["ord"], j["id"]))
            if not c.execute(
                "SELECT 1 FROM receipts WHERE ord=? AND job_id=?", (j["ord"], j["id"])
            ).fetchone():
                raise Problem(
                    "REUSED_ORD",
                    "This ORD already belongs to another job. Check Orders.",
                    category="UNCERTAIN",
                )
        j["updated"] = max(now(), j["updated"] + 1)
        c.execute(
            "UPDATE jobs SET state=?,key=?,data=?,updated=? WHERE id=?",
            (j["state"], fingerprint(j["p"], j["op"]), json.dumps(j), j["updated"], j["id"]),
        )

    @contextmanager
    def edit(self, jid):
        with self.db(True) as c:
            j = self.read(c, jid)
            yield j
            self.save(c, j)

    @staticmethod
    def guard(c, p, op, exclude=""):
        key = fingerprint(p, op)
        rows = c.execute(
            "SELECT data FROM jobs WHERE id<>? AND (aid=? OR key=? OR state IN ('QUEUED','RUNNING','RETRYING') OR op IN ('cancel','reschedule'))",
            (exclude, p["appointment_id"], key),
        )
        for (row,) in rows:
            other = json.loads(row)
            stale = other["state"] == "CANCELLED" and not other["checks"]
            if not stale and op in CREATE and other["op"] in CREATE:
                if p["appointment_id"] == other["p"]["appointment_id"] or key == fingerprint(
                    other["p"], other["op"]
                ):
                    raise Problem(
                        "DUPLICATE", "Appointment already submitted. Open its progress in History."
                    )
            if op in ("cancel", "reschedule"):
                if not stale and other["op"] in CREATE and other["ord"] != p["ord"]:
                    raise Problem("ORDER", "Order does not match this appointment.")
                if (
                    other["op"] in ("cancel", "reschedule")
                    and other["p"]["ord"] == p["ord"]
                    and not stale
                ):
                    if (
                        other["state"] != "COMPLETED"
                        or other["op"] == "cancel"
                        or key == fingerprint(other["p"], other["op"])
                    ):
                        raise Problem("DUPLICATE", "Check the existing order action before continuing.")
            if other["state"] in ACTIVE:
                raise Problem("BUSY", "Browser busy. Wait for the current operation.")

    def accept(self, body, op):
        p = validate(body, op)
        with self.db(True) as c:
            self.guard(c, p, op)
            jid = uuid.uuid4().hex
            j = dict(
                generation=uuid.uuid4().hex,
                id=jid,
                job_id=jid,
                op=op,
                p=p,
                state="QUEUED",
                created=now(),
                updated=now(),
                step="Accepted",
                stage=1,
                checks={},
                revisions=[],
                steps=[],
                retries=0,
                manual=0,
                ord="",
                slack="pending" if op in CREATE else "",
                pending="",
                command="",
                error=None,
                handle="",
                destination=TECH_TO_SLACK_URL.get(p.get("tech")),
                message="",
                elapsed=0,
            )
            c.execute(
                "INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?)",
                (
                    jid,
                    p["appointment_id"],
                    op,
                    fingerprint(p, op),
                    "QUEUED",
                    json.dumps(p),
                    json.dumps(j),
                    j["updated"],
                ),
            )
        return j

    def control(self, jid, action, patch=None):
        with self.db(True) as c:
            j = self.read(c, jid)
            state = j["state"]
            if action in ("stop", "pause"):
                if state in ACTIVE:
                    if j["command"] == "stop":
                        raise Problem("STATE", "Stop already requested.")
                    j["command"] = action
                elif action == "stop" and state in REST:
                    transition(j, "CANCELLED")
                else:
                    raise Problem("STATE", "Job already stopped.")
            else:
                if state not in REST or j["pending"]:
                    raise Problem("STATE", "Cannot retry this job.")
                if (state == "SLACK_FAILED") != (action == "slack"):
                    raise Problem("STATE", "Choose the correct recovery action.")
                if action == "edit":
                    if (
                        j["checks"]
                        or j["op"] not in CREATE
                        or not isinstance(patch, dict)
                        or not patch
                        or set(patch) - EDITABLE
                    ):
                        raise Problem("LOCKED", "Cannot change a submitted appointment.")
                    p = validate({**j["p"], "zip": "", **patch}, j["op"])
                    j["revisions"].append(dict(at=now(), patch=patch, snapshot=p))
                    j.update(p=p, destination=TECH_TO_SLACK_URL[p["tech"]], changed=list(patch))
                elif action not in ("resume", "slack") or state == "WAITING_FOR_CORRECTION":
                    raise Problem("STATE", "Correct the input first.")
                self.guard(c, j["p"], j["op"], jid)
                transition(j, "QUEUED")
                j.update(generation=uuid.uuid4().hex, command="", error=None, step="Resuming")
            j["manual"] += 1
            self.save(c, j)
            return j

    def interrupted(self, jid, code="WORKER_INTERRUPTED", generation=None):
        with self.db(True) as c:
            j = self.read(c, jid)
            if j["state"] not in ACTIVE or (generation and j["generation"] != generation):
                return
            unsafe = bool(j["pending"])
            slack = "crm" in j["checks"] and "slack" not in j["checks"]
            transition(
                j,
                (
                    "NEEDS_REVIEW"
                    if unsafe
                    else "SLACK_FAILED" if slack and j["state"] != "QUEUED" else "FAILED"
                ),
            )
            if slack:
                j["slack"] = "uncertain" if unsafe else "failed"
            j.update(at=None, command="")
            j["error"] = j["last_error"] = dict(
                code=code,
                category="UNCERTAIN" if unsafe else "SYSTEM",
                message=(
                    "Worker interrupted. Check the external result."
                    if unsafe
                    else "Worker interrupted at a safe checkpoint."
                ),
            )
            self.save(c, j)
