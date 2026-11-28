"""Core reusable browser, locking, selector, and provider primitives."""

from .browser_session import (
    LOGIN_URLS,
    cdp_session,
    cdp_status,
    launch_chrome,
    open_tab,
    stop_isolated_chrome,
)
from .lock import acquire_job_lock
from .provider_base import BaseWebProvider
from .selectors import load_selectors

__all__ = [
    "LOGIN_URLS",
    "BaseWebProvider",
    "acquire_job_lock",
    "cdp_session",
    "cdp_status",
    "launch_chrome",
    "load_selectors",
    "open_tab",
    "stop_isolated_chrome",
]
