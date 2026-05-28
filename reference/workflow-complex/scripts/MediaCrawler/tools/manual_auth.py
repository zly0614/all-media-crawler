# -*- coding: utf-8 -*-

from __future__ import annotations

import asyncio
import sys
from typing import Awaitable, Callable, Optional

from tools import utils


AuthCheck = Callable[[], Awaitable[bool]]
AuthPrepare = Callable[[], Awaitable[None]]


def exception_requires_manual_auth(exc: Exception) -> bool:
    text = str(exc or "").lower()
    if not text:
        return False
    tokens = (
        "captcha",
        "verify",
        "verifyuuid",
        "verifytype",
        "secsdk",
        "验证码",
        "短信",
        "登录",
        "login",
        "blocked",
        "risk",
        "风控",
        "account blocked",
    )
    return any(token in text for token in tokens)


async def wait_for_manual_auth(
    *,
    platform_label: str,
    reason: str,
    is_ready: AuthCheck,
    prepare: Optional[AuthPrepare] = None,
    poll_interval_sec: int = 5,
) -> None:
    if prepare is not None:
        try:
            await prepare()
        except Exception as exc:
            utils.logger.warning(
                f"[manual_auth] prepare step failed for {platform_label}: {exc}"
            )

    message = (
        f"[manual_auth] {platform_label} login/verification required: {reason}. "
        "Please complete login, SMS code, QR scan, or captcha in the browser."
    )
    utils.logger.warning(message)
    try:
        print("\a", end="", flush=True)
    except Exception:
        pass

    while True:
        if sys.stdin and sys.stdin.isatty():
            try:
                input(
                    f">>> {platform_label}: finish login/verification in browser, "
                    "then press Enter to continue..."
                )
            except EOFError:
                pass
        else:
            utils.logger.warning(
                f"[manual_auth] stdin is not interactive; waiting {poll_interval_sec}s "
                f"before rechecking {platform_label} login state"
            )
            await asyncio.sleep(max(1, poll_interval_sec))

        try:
            if await is_ready():
                utils.logger.info(
                    f"[manual_auth] {platform_label} login/verification recovered"
                )
                return
        except Exception as exc:
            utils.logger.warning(
                f"[manual_auth] login state recheck failed for {platform_label}: {exc}"
            )

