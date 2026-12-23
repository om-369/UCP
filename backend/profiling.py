"""Optional per-request profiling (pyinstrument) for local performance work.

Off unless PROFILE=1. When on, every request is profiled and, on shutdown, all of
them are written as one combined report to aggregated_profile.html next to this file.
Leave PROFILE unset on Heroku: the report would be lost with the dyno's filesystem,
and every request would pay for the profiling.
"""

import functools
import logging
import os
from pathlib import Path

from fastapi import FastAPI, Request
from pyinstrument import Profiler
from pyinstrument.renderers import HTMLRenderer
from pyinstrument.session import Session

logger = logging.getLogger("ucp-client")

REPORT = Path(__file__).parent / "aggregated_profile.html"

_sessions: list[Session] = []


def install(app: FastAPI) -> None:
    """Profile every request if PROFILE=1.

    Call right after creating the app (and after load_dotenv(), so a PROFILE in .env
    counts). Middleware added later wraps what was added earlier, so calling this after
    the other middleware makes the profile cover them too.
    """
    if os.getenv("PROFILE") != "1":
        return
    logger.info(f"Profiling every request; the report is written to {REPORT.name} on shutdown")

    @app.middleware("http")
    async def profile_request(request: Request, call_next):
        profiler = Profiler(interval=0.001, async_mode="enabled")
        profiler.start()
        try:
            return await call_next(request)
        finally:
            profiler.stop()
            if profiler.last_session:
                _sessions.append(profiler.last_session)


def write_report() -> None:
    """Write every profiled request as one combined HTML report. Call on shutdown."""
    if not _sessions:
        return
    combined = functools.reduce(Session.combine, _sessions)
    REPORT.write_text(HTMLRenderer().render(combined), encoding="utf-8")
    logger.info(f"Saved the profile of {len(_sessions)} requests to {REPORT.name}")
