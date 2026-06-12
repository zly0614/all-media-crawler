"""L2 command building, keyword construction, and config override injection."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from pathlib import Path
from datetime import date
from typing import Any

from scripts.router import sanitize_path_part

ROOT_DIR = Path(__file__).resolve().parents[1]


def default_l2_cookie_file(source: str) -> Path:
    skill_root = Path(__file__).resolve().parents[1]
    return skill_root / "config" / "cookies" / f"{sanitize_path_part(source)}.txt"


def estimate_l2_page_size(platform: str) -> int:
    normalized = str(platform or "").strip().lower()
    if normalized == "xhs":
        return 20
    if normalized in {"wb", "dy"}:
        return 10
    return 10


def build_l2_keywords_value(base_query: str, topic: str, override: dict[str, Any]) -> str:
    base = str(base_query or "").strip()
    topic_text = str(topic or "").strip()
    queries: list[str] = []

    def push(text: str) -> None:
        normalized = re.sub(r"\s+", " ", str(text or "").strip())
        if normalized and normalized not in queries:
            queries.append(normalized)

    push(base)

    raw_prefixes = override.get("l2_query_prefixes", [])
    if isinstance(raw_prefixes, list):
        for item in raw_prefixes:
            prefix = re.sub(r"\s+", " ", str(item or "").strip())
            if not prefix:
                continue
            push(f"{base} {prefix}" if base else prefix)

    raw_templates = override.get("l2_query_templates", [])
    if isinstance(raw_templates, list):
        for item in raw_templates:
            template = str(item or "").strip()
            if not template:
                continue
            rendered = (
                template
                .replace("{query}", base)
                .replace("{topic}", topic_text)
            )
            push(rendered)

    return ",".join(queries)


def build_l2_keyword_batches(base_query: str, topic: str, override: dict[str, Any]) -> list[str]:
    raw_keywords = build_l2_keywords_value(base_query=base_query, topic=topic, override=override)
    parts = [item.strip() for item in raw_keywords.split(",") if item.strip()]
    if not parts:
        return []
    if bool(override.get("l2_single_session_batches", False)):
        return [",".join(parts)]
    batch_size = int(override.get("l2_query_batch_size", 0) or 0)
    if batch_size <= 0:
        return [",".join(parts)]
    return [
        ",".join(parts[idx: idx + batch_size])
        for idx in range(0, len(parts), batch_size)
    ]


def build_l2_command(
    source: str,
    platform: str,
    args: argparse.Namespace,
    override: dict[str, Any],
    save_path: Path,
) -> tuple[list[str], str]:
    search_type = str(override.get("l2_type", "search")).strip() or "search"
    lt = str(override.get("l2_lt", "qrcode")).strip() or "qrcode"
    headless = str(override.get("l2_headless", "false")).strip() or "false"
    enable_cdp_mode = str(override.get("l2_enable_cdp_mode", "true")).strip() or "true"
    keywords = build_l2_keywords_value(
        base_query=str(override.get("keywords", args.query)).strip() or args.query,
        topic=args.topic,
        override=override,
    )
    cli_max_notes = getattr(args, "l2_max_notes_count", None)
    if cli_max_notes is None:
        max_notes_count = str(override.get("limit", args.limit))
    else:
        max_notes_count = str(cli_max_notes)
    cli_comments_limit = getattr(args, "l2_max_comments_count_singlenotes", None)
    if cli_comments_limit is None:
        max_comments_count_singlenotes = str(override.get("l2_max_comments_count_singlenotes", 20))
    else:
        max_comments_count_singlenotes = str(cli_comments_limit)
    cli_sleep_sec = getattr(args, "l2_sleep_sec", None)
    if cli_sleep_sec is None:
        sleep_sec = str(override.get("l2_sleep_sec", 0)).strip() or "0"
    else:
        sleep_sec = str(cli_sleep_sec).strip() or "0"

    l2_entry = Path(args.l2_project_path or (ROOT_DIR / "reference" / "workflow-complex" / "scripts" / "MediaCrawler"))
    spider_xhs_adapter = ROOT_DIR / "scripts" / "spider_xhs_adapter.py"
    spider_xhs_repo = ROOT_DIR / "reference" / "workflow-complex" / "scripts" / "Spider_XHS"

    if str(platform).strip().lower() == "xhs" and spider_xhs_adapter.exists() and spider_xhs_repo.exists():
        cmd = [
            sys.executable,
            str(spider_xhs_adapter.resolve()),
            "--keywords",
            keywords,
            "--max_notes_count",
            max_notes_count,
            "--start-page",
            "1",
            "--max-pages",
            "1",
            "--max_comments_count_singlenotes",
            max_comments_count_singlenotes,
            "--save_data_path",
            str(save_path.resolve()),
            "--sleep-sec",
            sleep_sec,
        ]
    else:
        if shutil.which("uv") and (l2_entry / "pyproject.toml").exists():
            cmd = [
                "uv",
                "run",
                "main.py",
            ]
        else:
            cmd = [
                sys.executable,
                "main.py",
            ]
        cmd.extend([
            "--platform",
            platform,
            "--lt",
            lt,
            "--type",
            search_type,
            "--keywords",
            keywords,
            "--headless",
            headless,
            "--enable_cdp_mode",
            enable_cdp_mode,
            "--max_notes_count",
            max_notes_count,
            "--max_comments_count_singlenotes",
            max_comments_count_singlenotes,
            "--save_data_path",
            str(save_path.resolve()),
        ])

    # Cookie login support
    disable_cookie_injection = bool(override.get("l2_disable_cookie_injection", False))
    cookie = str(getattr(args, "l2_cookie", "") or "").strip()
    cookie_file = str(getattr(args, "l2_cookie_file", "") or "").strip()
    cookie_env = str(getattr(args, "l2_cookie_env", "") or "").strip()
    if disable_cookie_injection:
        cookie = ""
        cookie_file = ""
        cookie_env = ""
    if not cookie and not disable_cookie_injection:
        cookie = str(override.get("l2_cookie", "")).strip()
    if not cookie_file and not disable_cookie_injection:
        cookie_file = str(override.get("l2_cookie_file", "")).strip()
    if not cookie_env and not disable_cookie_injection:
        cookie_env = str(override.get("l2_cookie_env", "")).strip()
    if not cookie and not cookie_file and not cookie_env and not disable_cookie_injection:
        default_cookie_path = default_l2_cookie_file(source)
        if default_cookie_path.exists():
            cookie_file = str(default_cookie_path)
    if cookie:
        cmd.extend(["--cookies", cookie])
    elif cookie_file:
        try:
            cookie_text = Path(cookie_file).read_text(encoding="utf-8").strip()
        except Exception:
            cookie_text = ""
        if cookie_text:
            cmd.extend(["--cookies", cookie_text])
    elif cookie_env:
        cookie_text = os.environ.get(cookie_env, "").strip()
        if cookie_text:
            cmd.extend(["--cookies", cookie_text])

    extra_args: list[str] = []
    extra = override.get("l2_extra_args", [])
    if isinstance(extra, list):
        extra_args.extend([str(x) for x in extra])
    cli_extra_args = getattr(args, "l2_extra_arg", None)
    if isinstance(cli_extra_args, list):
        extra_args.extend([str(x) for x in cli_extra_args if str(x).strip()])
    if extra_args:
        cmd.extend(extra_args)
    return cmd, str(save_path.resolve())


def replace_python_config_constant(file_path: Path, const_name: str, py_literal: str) -> bool:
    if not file_path.exists():
        return False
    text = file_path.read_text(encoding="utf-8", errors="ignore")
    pattern = rf"(?m)^(\s*{re.escape(const_name)}\s*=\s*).*$"
    new_text, n = re.subn(pattern, rf"\g<1>{py_literal}", text, count=1)
    if n > 0 and new_text != text:
        file_path.write_text(new_text, encoding="utf-8")
        return True
    return False


def apply_l2_window_to_mediacrawler_config(
    l2_project_path: str,
    platform: str,
    start_day: date | None,
    end_day: date | None,
) -> None:
    if start_day is None or end_day is None:
        return

    config_dir = Path(l2_project_path) / "config"
    if platform == "bili":
        bili_cfg = config_dir / "bilibili_config.py"
        replace_python_config_constant(bili_cfg, "START_DAY", f"\"{start_day.isoformat()}\"")
        replace_python_config_constant(bili_cfg, "END_DAY", f"\"{end_day.isoformat()}\"")
        replace_python_config_constant(bili_cfg, "BILI_SEARCH_MODE", "\"all_in_time_range\"")


def apply_l2_runtime_overrides_to_mediacrawler_config(
    l2_project_path: str,
    override: dict[str, Any],
) -> None:
    config_dir = Path(l2_project_path) / "config"
    base_cfg = config_dir / "base_config.py"
    if not base_cfg.exists():
        return

    if "l2_save_login_state" in override:
        replace_python_config_constant(base_cfg, "SAVE_LOGIN_STATE", "True" if bool(override.get("l2_save_login_state")) else "False")
    if "l2_auto_close_browser" in override:
        replace_python_config_constant(base_cfg, "AUTO_CLOSE_BROWSER", "True" if bool(override.get("l2_auto_close_browser")) else "False")
    if "l2_cdp_headless" in override:
        replace_python_config_constant(base_cfg, "CDP_HEADLESS", "True" if bool(override.get("l2_cdp_headless")) else "False")
    if "l2_custom_browser_path" in override:
        browser_path = str(override.get("l2_custom_browser_path", "") or "").strip().replace("\\", "\\\\")
        replace_python_config_constant(base_cfg, "CUSTOM_BROWSER_PATH", f"\"{browser_path}\"")
    if "l2_user_data_dir_template" in override:
        template = str(override.get("l2_user_data_dir_template", "") or "").strip().replace("\\", "\\\\")
        if template and "%s" not in template:
            template = template + "_%s"
        replace_python_config_constant(base_cfg, "USER_DATA_DIR", f"\"{template}\"")
    if "l2_sleep_sec" in override:
        sleep_sec = max(0, int(override.get("l2_sleep_sec", 0)))
        replace_python_config_constant(base_cfg, "CRAWLER_MAX_SLEEP_SEC", str(sleep_sec))
