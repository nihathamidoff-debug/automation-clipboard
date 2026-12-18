"""Process ownership and bounded, allowlisted diagnostics outside the workspace."""

import json
import logging
import os
import traceback
from contextlib import contextmanager
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from job_store import HOME


@contextmanager
def browser_lock(folder=HOME):
    """An orphaned child retains the lock until it exits, even across launcher restarts."""
    with (folder / "browser.lock").open("a+b") as f:
        if os.name == "nt":
            import msvcrt

            f.seek(0)
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                yield False
                return
        else:
            import fcntl

            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
        yield True


def diagnostic(j, result=None, exc=None, selector="", folder=HOME):
    try:
        result = result or {}
        error = result.get("error") or j.get("error") or {}
        logger = logging.getLogger("dispatcher." + str(folder))
        if not logger.handlers:
            logger.setLevel(logging.INFO)
            logger.propagate = False
            logger.addHandler(
                RotatingFileHandler(
                    folder / "execution.log", maxBytes=1000000, backupCount=4, encoding="utf8"
                )
            )
        trace = (
            []
            if not exc
            else [
                f"{Path(t.filename).name}:{t.lineno}:{t.name}"
                for t in traceback.extract_tb(exc.__traceback__)[-10:]
            ]
        )
        logger.info(
            json.dumps(
                dict(
                    timestamp=datetime.now(timezone.utc).isoformat(),
                    job_id=j.get("id"),
                    operation=j.get("op"),
                    state=j.get("state"),
                    step=j.get("step"),
                    attempt=j.get("attempt"),
                    duration_ms=result.get("duration_ms"),
                    category=error.get("category"),
                    code=error.get("code"),
                    selector=selector,
                    result=result.get("status"),
                    exception=type(exc).__name__ if exc else None,
                    traceback=trace,
                )
            )
        )
    except OSError:
        pass
