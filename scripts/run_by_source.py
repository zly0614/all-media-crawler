#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Route crawler tasks by source.

- people route:
  scripts/people_crawler.py
- news_cn route:
  scripts/news_cn_crawler.py
- farmer route:
  scripts/farmer_crawler.py
- sohu route:
  scripts/sohu_crawler.py
- paper_people route:
  scripts/paper_people_crawler.py
- public_sites route:
  reference/workflow-simple/scripts/site_search_crawler.py
- self_media route:
  reference/workflow-complex/scripts/MediaCrawler/main.py
"""

from __future__ import annotations

import argparse
import difflib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from scripts.content_tagging import (
    annotate_and_filter_crop_relevance_in_output_dir,
    annotate_and_filter_exclude_keywords_in_output_dir,
    annotate_and_filter_self_media_tags_in_output_dir,
    annotate_crop_tags_in_output_dir,
    detect_crop_targets,
)
from scripts.output_overview import load_existing_overview, write_source_summary
from scripts.semantic_filtering import (
    apply_semantic_filter_to_output_dir,
    build_semantic_filter_config,
)


L2_SOURCE_PLATFORM_MAP = {
    "xhs": "xhs",
    "xiaohongshu": "xhs",
    "xiaohongshu.com": "xhs",
    "wb": "wb",
    "weibo": "wb",
    "weibo.com": "wb",
    "dy": "dy",
    "douyin": "dy",
    "douyin.com": "dy",
    "ks": "ks",
    "kuaishou": "ks",
    "bili": "bili",
    "bilibili": "bili",
    "bilibili.com": "bili",
    "tieba": "tieba",
    "zhihu": "zhihu",
    "zhihu.com": "zhihu",
}

SOURCE_CATEGORY_MAP = {
    "people.com.cn": "people",
    "news.cn": "news_cn",
    "sohu.com": "sohu",
}

SOURCE_CATEGORY_LABELS = {
    "people": "people",
    "news_cn": "news_cn",
    "sohu": "sohu",
    "paper_people": "paper_people",
    "public_sites": "public_sites",
    "self_media": "self_media",
}

UNSUPPORTED_SOURCES = {
    "paper.people.com.cn",
}


def default_output_root() -> Path:
    return Path.cwd()


def default_l2_cookie_file(source: str) -> Path:
    skill_root = Path(__file__).resolve().parents[1]
    return skill_root / "config" / "cookies" / f"{sanitize_path_part(source)}.txt"


def default_source_cookie_file(source: str) -> Path:
    skill_root = Path(__file__).resolve().parents[1]
    return skill_root / "config" / "cookies" / f"{sanitize_path_part(source)}.txt"


def parse_sources(raw: str) -> List[str]:
    out: List[str] = []
    for s in (raw or "").split(","):
        v = s.strip().lower()
        if v and v not in out:
            out.append(v)
    return out


def sanitize_path_part(name: str) -> str:
    cleaned = (name or "").strip()
    for ch in ['\\', '/', ':', '*', '?', '"', '<', '>', '|']:
        cleaned = cleaned.replace(ch, "_")
    cleaned = "_".join(cleaned.split())
    return cleaned or "unknown"


def load_source_config(path: str) -> Dict[str, Any]:
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"source-config file does not exist: {path}")
    data = json.loads(p.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def load_params_file(path: str) -> Dict[str, Any]:
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"params file does not exist: {path}")
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("params file must be a JSON object")
    return data


def collect_cli_dests(parser: argparse.ArgumentParser, argv: List[str]) -> set[str]:
    cli_dests: set[str] = set()
    option_map: Dict[str, str] = {}
    for action in parser._actions:
        for opt in action.option_strings:
            option_map[opt] = action.dest

    for token in argv:
        if not token.startswith("--"):
            continue
        option = token.split("=", 1)[0]
        dest = option_map.get(option)
        if dest:
            cli_dests.add(dest)
    return cli_dests


def apply_params_file(args: argparse.Namespace, params: Dict[str, Any], cli_dests: set[str]) -> argparse.Namespace:
    for key, value in params.items():
        if not hasattr(args, key):
            continue
        if key in cli_dests or key == "params_file":
            continue
        setattr(args, key, value)
    return args


def resolve_route(source: str, override: Dict[str, Any]) -> Tuple[str, str]:
    forced = str(override.get("route", "")).strip().lower()
    if forced == "l2":
        platform = str(override.get("platform", "")).strip().lower() or L2_SOURCE_PLATFORM_MAP.get(source, "")
        return "l2", platform
    if forced == "people":
        return "people", ""
    if forced == "news_cn":
        return "news_cn", ""
    if forced == "farmer":
        return "farmer", ""
    if forced == "sohu":
        return "sohu", ""
    if forced == "paper_people":
        return "paper_people", ""
    if forced == "l1":
        return "l1", ""

    if source == "people.com.cn":
        return "people", ""
    if source == "news.cn":
        return "news_cn", ""
    if source == "farmer.com.cn":
        return "farmer", ""
    if source == "sohu.com":
        return "sohu", ""
    platform = L2_SOURCE_PLATFORM_MAP.get(source, "")
    if platform:
        return "l2", platform
    return "l1", ""


def resolve_source_category(source: str, route: str, override: Dict[str, Any]) -> str:
    configured = sanitize_path_part(str(override.get("category", "")).strip().lower())
    if configured and configured != "unknown":
        return configured

    mapped = SOURCE_CATEGORY_MAP.get(source, "")
    if mapped:
        return SOURCE_CATEGORY_LABELS.get(mapped, mapped)

    if route == "l2":
        return SOURCE_CATEGORY_LABELS["self_media"]
    return SOURCE_CATEGORY_LABELS["public_sites"]


def build_classified_output_dir(output_root: Path, topic: str, category: str, source: str) -> Path:
    return (
        output_root
        / sanitize_path_part(topic)
        / sanitize_path_part(category)
        / sanitize_path_part(source)
    )


def build_topic_summary_path(output_root: Path, topic: str) -> Path:
    return output_root / sanitize_path_part(topic) / "topic-summary.json"


def build_l2_raw_dir(source_output_dir: Path, window_label: str) -> Path:
    return source_output_dir / "raw" / sanitize_path_part(window_label)


def build_l2_processed_dir(source_output_dir: Path, window_label: str) -> Path:
    return source_output_dir / "processed" / sanitize_path_part(window_label)


def refresh_l2_processed_dir(raw_dir: Path, processed_dir: Path) -> None:
    if processed_dir.exists():
        shutil.rmtree(processed_dir, ignore_errors=True)
    processed_dir.parent.mkdir(parents=True, exist_ok=True)
    if raw_dir.exists():
        shutil.copytree(raw_dir, processed_dir)
    else:
        processed_dir.mkdir(parents=True, exist_ok=True)


def write_topic_summary(
    output_root: Path,
    topic: str,
    source_results: List[Dict[str, Any]],
    success_count: int,
    failed_count: int,
) -> Path:
    topic_dir = output_root / sanitize_path_part(topic)
    topic_dir.mkdir(parents=True, exist_ok=True)
    summary_path = build_topic_summary_path(output_root, topic)
    summary = {
        "topic": topic,
        "topicPath": str(topic_dir.resolve()),
        "updatedAt": datetime.now().isoformat(timespec="seconds"),
        "sourceCount": len(source_results),
        "succeeded": int(success_count),
        "failed": int(failed_count),
        "sources": source_results,
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary_path


def build_l1_command(
    source: str,
    args: argparse.Namespace,
    override: Dict[str, Any],
    crawler_path: Path,
    output_root: str = "",
    output_subdir: str = "",
    seen_urls_file: str = "",
) -> List[str]:
    per_site_limit = str(override.get("per_site_limit", args.per_site_limit))
    limit = str(override.get("limit", args.limit))
    timeout = str(override.get("timeout", args.timeout))
    delay_ms = str(override.get("delay_ms", args.delay_ms))
    web_fetch_limit = str(override.get("web_fetch_limit", args.l1_web_fetch_limit))
    max_fetch_rounds = str(override.get("max_fetch_rounds", args.l1_max_fetch_rounds))
    max_stagnant_rounds = str(override.get("max_stagnant_rounds", args.l1_max_stagnant_rounds))
    candidate_multiplier = str(override.get("candidate_multiplier", args.l1_candidate_multiplier))

    cmd = [
        sys.executable,
        str(crawler_path),
        "--query",
        args.query,
        "--topic",
        args.topic,
        "--site",
        source,
        "--per-site-limit",
        per_site_limit,
        "--limit",
        limit,
        "--timeout",
        timeout,
        "--delay-ms",
        delay_ms,
        "--web-fetch-limit",
        web_fetch_limit,
        "--max-fetch-rounds",
        max_fetch_rounds,
        "--max-stagnant-rounds",
        max_stagnant_rounds,
        "--candidate-multiplier",
        candidate_multiplier,
    ]
    if output_root:
        cmd.extend(["--output-root", output_root])
    if output_subdir:
        cmd.extend(["--output-subdir", output_subdir])
    if seen_urls_file:
        cmd.extend(["--seen-urls-file", seen_urls_file])
    return cmd


def build_l2_command(
    source: str,
    platform: str,
    args: argparse.Namespace,
    override: Dict[str, Any],
    save_path: Path,
) -> Tuple[List[str], str]:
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
            # Fall back to the current Python runtime, which lets `conda run -n <env>`
            # drive L2 when uv is not available in the environment.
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

    # Cookie login support (priority: explicit CLI/params > source override > default file)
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

    extra_args: List[str] = []
    extra = override.get("l2_extra_args", [])
    if isinstance(extra, list):
        extra_args.extend([str(x) for x in extra])
    cli_extra_args = getattr(args, "l2_extra_arg", None)
    if isinstance(cli_extra_args, list):
        extra_args.extend([str(x) for x in cli_extra_args if str(x).strip()])
    if extra_args:
        cmd.extend(extra_args)
    return cmd, str(save_path.resolve())


def estimate_l2_page_size(platform: str) -> int:
    normalized = str(platform or "").strip().lower()
    if normalized == "xhs":
        return 20
    if normalized in {"wb", "dy"}:
        return 10
    return 10


def build_l2_keywords_value(base_query: str, topic: str, override: Dict[str, Any]) -> str:
    base = str(base_query or "").strip()
    topic_text = str(topic or "").strip()
    queries: List[str] = []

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


def build_l2_keyword_batches(base_query: str, topic: str, override: Dict[str, Any]) -> List[str]:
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


def build_paper_people_command(
    args: argparse.Namespace,
    override: Dict[str, Any],
    crawler_path: Path,
    output_root: str = "",
    output_subdir: str = "",
) -> List[str]:
    timeout = str(override.get("timeout", args.timeout))
    delay_ms = str(override.get("delay_ms", args.delay_ms))
    limit = str(override.get("limit", 0))
    cmd = [
        sys.executable,
        str(crawler_path),
        "--query",
        args.query,
        "--topic",
        args.topic,
        "--timeout",
        timeout,
        "--delay-ms",
        delay_ms,
        "--limit",
        limit,
    ]
    if output_root:
        cmd.extend(["--output-root", output_root])
    if output_subdir:
        cmd.extend(["--output-subdir", output_subdir])
    return cmd


def build_people_command(
    args: argparse.Namespace,
    override: Dict[str, Any],
    crawler_path: Path,
    output_root: str = "",
    output_subdir: str = "",
    crawl_all_pages: bool = False,
) -> List[str]:
    timeout = str(override.get("timeout", args.timeout))
    delay_ms = str(override.get("delay_ms", args.delay_ms))
    limit = str(override.get("limit", args.limit))
    cmd = [
        sys.executable,
        str(crawler_path),
        "--query",
        args.query,
        "--topic",
        args.topic,
        "--timeout",
        timeout,
        "--delay-ms",
        delay_ms,
        "--limit",
        limit,
    ]
    if output_root:
        cmd.extend(["--output-root", output_root])
    if output_subdir:
        cmd.extend(["--output-subdir", output_subdir])
    if crawl_all_pages:
        cmd.append("--crawl-all-pages")
    return cmd


def build_news_cn_command(
    args: argparse.Namespace,
    override: Dict[str, Any],
    crawler_path: Path,
    output_root: str = "",
    output_subdir: str = "",
    crawl_all_pages: bool = False,
) -> List[str]:
    timeout = str(override.get("timeout", args.timeout))
    delay_ms = str(override.get("delay_ms", args.delay_ms))
    limit = str(override.get("limit", args.limit))
    cookie = str(override.get("cookie", "")).strip()
    cookie_file = str(override.get("cookie_file", "")).strip()
    if not cookie and not cookie_file:
        default_cookie_path = default_source_cookie_file("news.cn")
        if default_cookie_path.exists():
            cookie_file = str(default_cookie_path)
    cmd = [
        sys.executable,
        str(crawler_path),
        "--query",
        args.query,
        "--topic",
        args.topic,
        "--timeout",
        timeout,
        "--delay-ms",
        delay_ms,
        "--limit",
        limit,
    ]
    if cookie:
        cmd.extend(["--cookie", cookie])
    elif cookie_file:
        cmd.extend(["--cookie-file", cookie_file])
    if output_root:
        cmd.extend(["--output-root", output_root])
    if output_subdir:
        cmd.extend(["--output-subdir", output_subdir])
    if crawl_all_pages:
        cmd.append("--crawl-all-pages")
    return cmd


def build_farmer_command(
    args: argparse.Namespace,
    override: Dict[str, Any],
    crawler_path: Path,
    output_root: str = "",
    output_subdir: str = "",
    crawl_all_pages: bool = False,
) -> List[str]:
    timeout = str(override.get("timeout", args.timeout))
    delay_ms = str(override.get("delay_ms", args.delay_ms))
    limit = str(override.get("limit", args.limit))
    max_pages = str(override.get("max_fetch_rounds", args.l1_max_fetch_rounds))
    sort = str(override.get("sort", "issueTime"))
    condid = str(override.get("condid", ""))
    cmd = [
        sys.executable,
        str(crawler_path),
        "--query",
        args.query,
        "--topic",
        args.topic,
        "--timeout",
        timeout,
        "--delay-ms",
        delay_ms,
        "--limit",
        limit,
        "--max-pages",
        max_pages,
        "--sort",
        sort,
        "--condid",
        condid,
    ]
    if output_root:
        cmd.extend(["--output-root", output_root])
    if output_subdir:
        cmd.extend(["--output-subdir", output_subdir])
    if crawl_all_pages:
        cmd.append("--crawl-all-pages")
    return cmd


def build_sohu_command(
    args: argparse.Namespace,
    override: Dict[str, Any],
    crawler_path: Path,
    output_root: str = "",
    output_subdir: str = "",
    crawl_all_pages: bool = False,
) -> List[str]:
    timeout = str(override.get("timeout", args.timeout))
    delay_ms = str(override.get("delay_ms", args.delay_ms))
    limit = str(override.get("limit", args.limit))
    max_pages = str(override.get("max_fetch_rounds", args.l1_max_fetch_rounds))
    per_page_limit = str(override.get("per_site_limit", args.per_site_limit))
    cmd = [
        sys.executable,
        str(crawler_path),
        "--query",
        args.query,
        "--topic",
        args.topic,
        "--timeout",
        timeout,
        "--delay-ms",
        delay_ms,
        "--limit",
        limit,
        "--max-pages",
        max_pages,
        "--per-page-limit",
        per_page_limit,
    ]
    if output_root:
        cmd.extend(["--output-root", output_root])
    if output_subdir:
        cmd.extend(["--output-subdir", output_subdir])
    if crawl_all_pages:
        cmd.append("--crawl-all-pages")
    return cmd


def set_cli_arg(cmd: List[str], flag: str, value: str) -> List[str]:
    updated = list(cmd)
    for i, token in enumerate(updated):
        if token == flag:
            if i + 1 < len(updated):
                updated[i + 1] = value
            else:
                updated.append(value)
            return updated
    updated.extend([flag, value])
    return updated


def set_cli_flag(cmd: List[str], flag: str, enabled: bool) -> List[str]:
    updated = [token for token in cmd if token != flag]
    if enabled:
        updated.append(flag)
    return updated


def parse_iso_date(raw: str) -> date:
    return datetime.strptime(raw, "%Y-%m-%d").date()


def build_time_windows(
    start_raw: str,
    end_raw: str,
    window_days: int,
    recent_first: bool = False,
) -> List[Tuple[Optional[date], Optional[date]]]:
    if not start_raw or not end_raw:
        return [(None, None)]

    start_day = parse_iso_date(start_raw)
    end_day = parse_iso_date(end_raw)
    if start_day > end_day:
        raise ValueError(f"window-start-date ({start_raw}) must be <= window-end-date ({end_raw})")

    step = max(1, window_days)
    windows: List[Tuple[Optional[date], Optional[date]]] = []
    cur = start_day
    while cur <= end_day:
        cur_end = min(end_day, cur + timedelta(days=step - 1))
        windows.append((cur, cur_end))
        cur = cur_end + timedelta(days=1)
    if recent_first:
        windows.reverse()
    return windows


def source_uses_l2(source: str, override: Dict[str, Any]) -> bool:
    route, _platform = resolve_route(source, override)
    return route == "l2"


def render_window_label(start_day: Optional[date], end_day: Optional[date]) -> str:
    if start_day is None or end_day is None:
        return "ALL_TIME"
    if start_day == end_day:
        return start_day.isoformat()
    return f"{start_day.isoformat()}_to_{end_day.isoformat()}"


def augment_query_by_window(query: str, start_day: Optional[date], end_day: Optional[date]) -> str:
    if start_day is None or end_day is None:
        return query
    # Search engines usually index explicit date strings better than range operators.
    if start_day == end_day:
        return f"{query} {start_day.isoformat()}"
    return f"{query} {start_day.isoformat()} {end_day.isoformat()}"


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
    start_day: Optional[date],
    end_day: Optional[date],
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
    override: Dict[str, Any],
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


def build_l1_seen_urls_file(out_root: Path, topic: str, category: str, source: str, window_label: str) -> str:
    state_dir = (
        out_root
        / sanitize_path_part(topic)
        / "_state"
        / sanitize_path_part(category)
        / sanitize_path_part(source)
    )
    state_dir.mkdir(parents=True, exist_ok=True)
    return str((state_dir / f"{sanitize_path_part(window_label)}-seen-urls.txt").resolve())


def dedup_key_from_record(rec: Dict[str, Any]) -> str:
    for k in ("note_id", "aweme_id", "comment_id", "reply_id", "id", "content_id", "post_id"):
        v = rec.get(k)
        if v:
            return f"id:{v}"
    for k in ("url", "note_url", "detail_url", "post_url"):
        v = rec.get(k)
        if v:
            return f"url:{v}"
    title = str(rec.get("title", "")).strip()
    desc = str(rec.get("desc", "")).strip() or str(rec.get("content", "")).strip()[:120]
    if title or desc:
        return f"text:{title}|{desc}"
    return json.dumps(rec, ensure_ascii=False, sort_keys=True)


def normalize_title_for_dedup(title: str) -> str:
    t = (title or "").strip().lower()
    t = re.sub(r"\s+", "", t)
    t = re.sub(r"[^\w\u4e00-\u9fff]", "", t)
    return t


def title_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def is_title_near_duplicate(
    rec: Dict[str, Any],
    title_pool: List[str],
    threshold: float,
) -> bool:
    cur = normalize_title_for_dedup(str(rec.get("title", "")))
    if not cur:
        return False
    for old in title_pool:
        if title_similarity(cur, old) >= threshold:
            return True
    return False


def dedup_json_records_in_file(path: Path, title_threshold: float | None = None) -> Tuple[int, int]:
    if path.suffix.lower() == ".jsonl":
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        out_lines: List[str] = []
        seen: set[str] = set()
        title_pool: List[str] = []
        total = 0
        kept = 0
        for line in lines:
            s = line.strip()
            if not s:
                continue
            total += 1
            try:
                rec = json.loads(s)
            except Exception:
                out_lines.append(line)
                kept += 1
                continue
            if not isinstance(rec, dict):
                out_lines.append(line)
                kept += 1
                continue
            key = dedup_key_from_record(rec)
            if key in seen:
                continue
            if title_threshold is not None and is_title_near_duplicate(rec, title_pool, threshold=title_threshold):
                continue
            seen.add(key)
            if title_threshold is not None:
                title_pool.append(normalize_title_for_dedup(str(rec.get("title", ""))))
            out_lines.append(json.dumps(rec, ensure_ascii=False))
            kept += 1
        path.write_text("\n".join(out_lines) + ("\n" if out_lines else ""), encoding="utf-8")
        return total, kept

    if path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return 0, 0
        if not isinstance(data, list):
            return 0, 0
        total = len(data)
        out: List[Dict[str, Any]] = []
        seen: set[str] = set()
        title_pool: List[str] = []
        for rec in data:
            if not isinstance(rec, dict):
                continue
            key = dedup_key_from_record(rec)
            if key in seen:
                continue
            if title_threshold is not None and is_title_near_duplicate(rec, title_pool, threshold=title_threshold):
                continue
            seen.add(key)
            if title_threshold is not None:
                title_pool.append(normalize_title_for_dedup(str(rec.get("title", ""))))
            out.append(rec)
        path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        return total, len(out)

    return 0, 0


def count_l1_dedup_content_records(source_output_dir: Path) -> int:
    if not source_output_dir.exists():
        return 0

    seen: set[str] = set()
    title_pool: List[str] = []
    for p in source_output_dir.rglob("article.json"):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(rec, dict):
            continue
        key = dedup_key_from_record(rec)
        if key in seen:
            continue
        if is_title_near_duplicate(rec, title_pool, threshold=0.90):
            continue
        seen.add(key)
        title_pool.append(normalize_title_for_dedup(str(rec.get("title", ""))))
    return len(seen)


def dedup_l2_content_only(save_path: str) -> int:
    root = Path(save_path)
    if not root.exists():
        print(f"[L2 dedup] output path does not exist, skip: {root}")
        return 0
    content_paths: List[Path] = []
    comment_paths: List[Path] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in (".json", ".jsonl"):
            continue
        lowered_name = p.name.lower()
        if "content" in lowered_name:
            content_paths.append(p)
        elif "comment" in lowered_name:
            comment_paths.append(p)

    if not content_paths:
        print("[L2 dedup] no content files to process")
        return 0

    content_paths.sort()
    comment_paths.sort()

    seen_content_ids: set[str] = set()
    seen_content_urls: set[str] = set()
    seen_text_signatures: set[str] = set()
    title_pool: List[str] = []
    text_pool: List[str] = []
    retained_content_ids: set[str] = set()

    total_records = 0
    kept_records = 0
    touched_files = 0

    for path in content_paths:
        records = load_json_records(path)
        if not records:
            continue
        total_records += len(records)
        kept: List[Dict[str, Any]] = []
        for rec in records:
            if not isinstance(rec, dict):
                continue
            if l2_is_near_duplicate(
                rec,
                seen_ids=seen_content_ids,
                seen_urls=seen_content_urls,
                seen_text_signatures=seen_text_signatures,
                title_pool=title_pool,
                text_pool=text_pool,
            ):
                continue
            l2_register_dedup_tokens(
                rec,
                seen_ids=seen_content_ids,
                seen_urls=seen_content_urls,
                seen_text_signatures=seen_text_signatures,
                title_pool=title_pool,
                text_pool=text_pool,
            )
            kept.append(rec)
            content_id = l2_content_id(rec)
            if content_id:
                retained_content_ids.add(content_id)
        write_json_records(path, kept)
        kept_records += len(kept)
        touched_files += 1

    comment_touched = 0
    for path in comment_paths:
        records = load_json_records(path)
        if not records:
            continue
        kept_comments: List[Dict[str, Any]] = []
        for rec in records:
            if not isinstance(rec, dict):
                continue
            content_id = l2_content_id(rec) or str(rec.get("note_id", "")).strip()
            if content_id and content_id in retained_content_ids:
                kept_comments.append(rec)
        write_json_records(path, kept_comments)
        comment_touched += 1

    print(
        f"[L2 dedup] files={touched_files}, content records: {total_records} -> {kept_records}, "
        f"comment_files={comment_touched}"
    )
    return kept_records


def count_l2_final_content_records(save_path: str, require_semantic_filter: bool = False) -> int:
    root = Path(save_path)
    if not root.exists():
        return 0

    content_records: List[Dict[str, Any]] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in (".json", ".jsonl"):
            continue
        if "content" not in p.name.lower():
            continue
        content_records.extend(load_json_records(p))

    seen_content_ids: set[str] = set()
    seen_content_urls: set[str] = set()
    seen_text_signatures: set[str] = set()
    title_pool: List[str] = []
    text_pool: List[str] = []
    total = 0
    for rec in content_records:
        if not isinstance(rec, dict):
            continue
        if require_semantic_filter and not l2_record_passes_semantic_filter(rec):
            continue
        if l2_is_near_duplicate(
            rec,
            seen_ids=seen_content_ids,
            seen_urls=seen_content_urls,
            seen_text_signatures=seen_text_signatures,
            title_pool=title_pool,
            text_pool=text_pool,
        ):
            continue
        l2_register_dedup_tokens(
            rec,
            seen_ids=seen_content_ids,
            seen_urls=seen_content_urls,
            seen_text_signatures=seen_text_signatures,
            title_pool=title_pool,
            text_pool=text_pool,
        )
        total += 1
    return total


def l2_record_passes_semantic_filter(rec: Dict[str, Any]) -> bool:
    semantic_filter = rec.get("semanticFilter", {})
    if not isinstance(semantic_filter, dict) or not semantic_filter:
        return False
    return bool(semantic_filter.get("keep", False))


L2_NORMALIZED_MARKER = ".l2-normalized-entry"


def extract_primary_topic_label(topic: str) -> str:
    raw = str(topic or "").strip()
    if not raw:
        return raw
    for sep in ("-", "_", " "):
        if sep in raw:
            raw = raw.split(sep, 1)[0].strip()
    return raw


def load_json_records(path: Path) -> List[Dict[str, Any]]:
    if not path.exists() or not path.is_file():
        return []
    suffix = path.suffix.lower()
    records: List[Dict[str, Any]] = []
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return records

    if suffix == ".jsonl":
        for line in raw.splitlines():
            item = line.strip()
            if not item:
                continue
            try:
                payload = json.loads(item)
            except Exception:
                continue
            if isinstance(payload, dict):
                records.append(payload)
        return records

    if suffix == ".json":
        try:
            payload = json.loads(raw)
        except Exception:
            return records
        if isinstance(payload, dict):
            records.append(payload)
        elif isinstance(payload, list):
            records.extend(item for item in payload if isinstance(item, dict))
    return records


def write_json_records(path: Path, records: List[Dict[str, Any]]) -> None:
    suffix = path.suffix.lower()
    safe_records = [item for item in records if isinstance(item, dict)]
    if suffix == ".jsonl":
        lines = [json.dumps(item, ensure_ascii=False) for item in safe_records]
        content = "\n".join(lines)
        if content:
            content += "\n"
        path.write_text(content, encoding="utf-8")
        return

    if suffix == ".json":
        if len(safe_records) == 1:
            payload: Any = safe_records[0]
        else:
            payload = safe_records
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return

    path.write_text(json.dumps(safe_records, ensure_ascii=False, indent=2), encoding="utf-8")


def l2_content_id(rec: Dict[str, Any]) -> str:
    for key in ("note_id", "aweme_id", "id", "content_id", "post_id"):
        value = str(rec.get(key, "")).strip()
        if value:
            return value
    return ""


def l2_content_url(rec: Dict[str, Any]) -> str:
    for key in ("note_url", "url", "detail_url", "post_url", "jump_url", "share_url"):
        value = str(rec.get(key, "")).strip()
        if value:
            return value
    return ""


def l2_content_text(rec: Dict[str, Any]) -> str:
    for key in ("content", "desc", "text", "note_text", "article_text", "title"):
        value = str(rec.get(key, "")).strip()
        if value:
            return value
    return ""


def l2_content_title(rec: Dict[str, Any]) -> str:
    for key in ("title", "note_title", "desc", "content", "text"):
        value = str(rec.get(key, "")).strip()
        if value:
            compact = re.sub(r"\s+", " ", value)
            return compact[:60].strip() or "untitled"
    content_id = l2_content_id(rec)
    return content_id or "untitled"


def l2_author_name(rec: Dict[str, Any]) -> str:
    for key in ("nickname", "author", "user_name", "screen_name", "creator_name", "blogger_name"):
        value = str(rec.get(key, "")).strip()
        if value:
            return value
    return "unknown"


def l2_published_date(rec: Dict[str, Any]) -> str:
    for key in ("create_date_time", "published_at", "publish_time", "create_time", "publishedDate"):
        value = rec.get(key)
        if value in (None, ""):
            continue
        if isinstance(value, (int, float)):
            try:
                return datetime.fromtimestamp(float(value)).date().isoformat()
            except Exception:
                continue
        text = str(value).strip()
        if not text:
            continue
        match = re.match(r"(\d{4}-\d{2}-\d{2})", text)
        if match:
            return match.group(1)
    return ""


def l2_crawled_at(rec: Dict[str, Any]) -> str:
    for key in ("last_modify_ts", "crawl_time", "crawled_at"):
        value = rec.get(key)
        if value in (None, ""):
            continue
        if isinstance(value, (int, float)):
            try:
                ts = float(value)
                if ts > 10_000_000_000:
                    ts = ts / 1000.0
                return datetime.fromtimestamp(ts).isoformat(timespec="seconds")
            except Exception:
                continue
        text = str(value).strip()
        if text:
            return text
    return datetime.now().isoformat(timespec="seconds")


def l2_collect_media_urls(rec: Dict[str, Any]) -> List[str]:
    media_urls: List[str] = []

    def add_media_value(value: Any) -> None:
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return

            # Some L2 sources store multiple media URLs in one comma/newline-separated string,
            # and some may even serialize a JSON list into a string field.
            if text.startswith("[") and text.endswith("]"):
                try:
                    parsed = json.loads(text)
                except Exception:
                    parsed = None
                if isinstance(parsed, list):
                    for item in parsed:
                        add_media_value(item)
                    return

            parts = [part.strip() for part in re.split(r"[\r\n,]+", text) if part.strip()]
            if len(parts) > 1:
                for part in parts:
                    add_media_value(part)
                return

            if text not in media_urls:
                media_urls.append(text)
            return

        if isinstance(value, list):
            for item in value:
                add_media_value(item)
            return

        if isinstance(value, dict):
            for nested_key in ("url", "src", "image_url", "video_url"):
                nested_value = value.get(nested_key)
                if nested_value:
                    add_media_value(nested_value)

    candidate_keys = (
        "images",
        "image_urls",
        "image_list",
        "note_download_url",
        "pics",
        "pic_urls",
        "photos",
        "photo_urls",
        "cover_url",
        "video_cover",
        "video_url",
        "video_urls",
        "videos",
        "media_urls",
    )
    for key in candidate_keys:
        add_media_value(rec.get(key))
    return media_urls


def l2_collect_video_urls(rec: Dict[str, Any]) -> List[str]:
    video_urls: List[str] = []

    def add_video_value(value: Any) -> None:
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return
            if text.startswith("[") and text.endswith("]"):
                try:
                    parsed = json.loads(text)
                except Exception:
                    parsed = None
                if isinstance(parsed, list):
                    for item in parsed:
                        add_video_value(item)
                    return
            parts = [part.strip() for part in re.split(r"[\r\n,]+", text) if part.strip()]
            if len(parts) > 1:
                for part in parts:
                    add_video_value(part)
                return
            if text not in video_urls:
                video_urls.append(text)
            return

        if isinstance(value, list):
            for item in value:
                add_video_value(item)
            return

        if isinstance(value, dict):
            for nested_key in ("url", "src", "video_url"):
                nested_value = value.get(nested_key)
                if nested_value:
                    add_video_value(nested_value)

    for key in ("video_download_url", "video_addr", "video_url", "video_urls", "videos"):
        add_video_value(rec.get(key))
    return video_urls


def l2_media_type(rec: Dict[str, Any]) -> str:
    note_type = str(rec.get("note_type", "")).strip().lower()
    if note_type:
        if "视频" in note_type or note_type == "video":
            return "video"
        if "图" in note_type or note_type in {"normal", "image", "image_text", "text"}:
            return "image_text"

    note_images = str(rec.get("note_download_url", "")).strip()
    if note_images:
        return "image_text"

    if l2_collect_video_urls(rec):
        return "video"

    if l2_collect_media_urls(rec):
        return "image_text"
    return "unknown"


def l2_content_dedup_tokens(rec: Dict[str, Any]) -> Tuple[str, str, str]:
    content_id = l2_content_id(rec)
    content_url = l2_content_url(rec)
    title = normalize_title_for_dedup(l2_content_title(rec))
    text = normalize_title_for_dedup(l2_content_text(rec))
    text = text[:160]
    return content_id.strip(), content_url.strip(), f"{title}|{text}"


def l2_is_near_duplicate(
    rec: Dict[str, Any],
    seen_ids: set[str],
    seen_urls: set[str],
    seen_text_signatures: set[str],
    title_pool: List[str],
    text_pool: List[str],
) -> bool:
    content_id, content_url, text_signature = l2_content_dedup_tokens(rec)
    if content_id and content_id in seen_ids:
        return True
    if content_url and content_url in seen_urls:
        return True
    if text_signature and text_signature in seen_text_signatures:
        return True

    title_norm = normalize_title_for_dedup(l2_content_title(rec))
    if title_norm:
        for old_title in title_pool:
            if title_similarity(title_norm, old_title) >= 0.94:
                return True

    text_norm = normalize_title_for_dedup(l2_content_text(rec))
    if text_norm:
        text_head = text_norm[:200]
        for old_text in text_pool:
            if old_text == text_head:
                return True
            if old_text and text_head and title_similarity(text_head, old_text) >= 0.97:
                return True
    return False


def l2_register_dedup_tokens(
    rec: Dict[str, Any],
    seen_ids: set[str],
    seen_urls: set[str],
    seen_text_signatures: set[str],
    title_pool: List[str],
    text_pool: List[str],
) -> None:
    content_id, content_url, text_signature = l2_content_dedup_tokens(rec)
    if content_id:
        seen_ids.add(content_id)
    if content_url:
        seen_urls.add(content_url)
    if text_signature:
        seen_text_signatures.add(text_signature)

    title_norm = normalize_title_for_dedup(l2_content_title(rec))
    if title_norm:
        title_pool.append(title_norm)

    text_norm = normalize_title_for_dedup(l2_content_text(rec))
    if text_norm:
        text_pool.append(text_norm[:200])


def l2_record_quality_score(rec: Dict[str, Any], comments: List[Dict[str, Any]]) -> Tuple[int, int, int, int]:
    text_len = len(l2_content_text(rec))
    image_count = len(l2_collect_media_urls(rec))
    comment_count = len(comments)
    title_len = len(l2_content_title(rec))
    return (text_len, image_count, comment_count, title_len)


def l2_payload_contains_crop_alias(title: str, full_text: str, topic: str) -> bool:
    haystack = f"{title}\n{full_text}".lower()
    topic_text = str(topic or "").strip()
    aliases = {
        "玉米": ("玉米", "苞米", "青贮玉米", "水果玉米", "甜玉米", "糯玉米", "黑玉米", "花玉米"),
    }
    candidates = aliases.get(topic_text, (topic_text,)) if topic_text else tuple()
    normalized = tuple(alias.lower() for alias in candidates if alias)
    return any(alias in haystack for alias in normalized)


def l2_payload_has_professional_corn_signal(title: str, full_text: str) -> bool:
    haystack = f"{title}\n{full_text}".lower()
    signal_tokens = (
        "玉米田",
        "农田",
        "地块",
        "田间",
        "播种",
        "出苗",
        "苗情",
        "长势",
        "拔节",
        "抽雄",
        "吐丝",
        "灌浆",
        "成熟",
        "收获",
        "青贮",
        "病虫害",
        "虫害",
        "病害",
        "倒伏",
        "干旱",
        "墒情",
        "灌溉",
        "施肥",
        "植保",
        "穗",
        "籽粒",
        "亩产",
        "产量",
        "收购",
        "粮站",
        "行情",
        "价格",
        "现货",
        "期货",
        "仓储",
        "烘干",
        "深加工",
        "淀粉",
        "酒精",
        "饲料",
        "采购",
        "入库",
        "流通",
        "贸易",
    )
    return any(token in haystack for token in signal_tokens)


def l2_payload_is_alias_only_noise(title: str, full_text: str) -> bool:
    haystack = f"{title}\n{full_text}".lower()
    reject_patterns = (
        "玉米症",
        "笑得都有玉米症",
        "这个点才收到",
        "死微博",
        "没给我题",
        "上次聊天",
        "今天聊天",
        "微博延迟",
        "哈哈哈",
        "笑晕",
        "晚安",
    )
    return any(token in haystack for token in reject_patterns)


def l2_payload_looks_like_social_noise(title: str, full_text: str) -> bool:
    haystack = f"{title}\n{full_text}".lower()
    noise_tokens = (
        "微博",
        "消息",
        "你坤",
        "笑死",
        "笑晕",
        "晚安",
        "哈哈",
        "给我买",
        "我不行了",
        "大半夜",
        "这个点才收到",
        "投诉是啥意思",
        "题啊啊啊",
        "聊天",
    )
    return any(token in haystack for token in noise_tokens)


def should_keep_l2_payload(payload: Dict[str, Any], topic: str) -> bool:
    topic = extract_primary_topic_label(topic)
    title = str(payload.get("title", "")).strip()
    full_content = payload.get("fullContent", {})
    if not isinstance(full_content, dict):
        full_content = {}
    full_text = str(full_content.get("fullText", "")).strip()
    semantic_filter = payload.get("semanticFilter", {})
    if not isinstance(semantic_filter, dict):
        semantic_filter = {}
    matched_aspects = semantic_filter.get("matchedAspects", [])
    if not isinstance(matched_aspects, list):
        matched_aspects = []
    feature_signals = semantic_filter.get("featureSignals", {})
    has_semantic_crop_signal = False
    if isinstance(feature_signals, dict):
        crop_values = feature_signals.get("crop", [])
        if isinstance(crop_values, list):
            has_semantic_crop_signal = any(str(item).strip() for item in crop_values)
    has_crop_alias = l2_payload_contains_crop_alias(title, full_text, topic)
    has_crop_label = any("玉米" in str(item) for item in matched_aspects) or has_semantic_crop_signal
    has_professional_signal = l2_payload_has_professional_corn_signal(title, full_text)

    if semantic_filter and not bool(semantic_filter.get("keep", True)):
        return False

    if l2_payload_is_alias_only_noise(title, full_text):
        return False

    if l2_payload_looks_like_social_noise(title, full_text):
        return False

    if not (has_crop_alias or has_crop_label):
        return False

    if not has_professional_signal and not has_semantic_crop_signal:
        return False

    if len(f"{title} {full_text}".strip()) < 20:
        return False

    return True


def build_l2_article_payload(
    topic: str,
    source: str,
    platform: str,
    content_rec: Dict[str, Any],
    comments: List[Dict[str, Any]],
) -> Dict[str, Any]:
    full_text = l2_content_text(content_rec)
    media_urls = l2_collect_media_urls(content_rec)
    video_urls = l2_collect_video_urls(content_rec)
    media_type = l2_media_type(content_rec)
    payload: Dict[str, Any] = {
        "id": l2_content_id(content_rec) or dedup_key_from_record(content_rec),
        "title": l2_content_title(content_rec),
        "topic": topic,
        "url": l2_content_url(content_rec),
        "source": source,
        "platform": platform,
        "mediaType": media_type,
        "isVideo": media_type == "video",
        "publishedDate": l2_published_date(content_rec),
        "crawledAt": l2_crawled_at(content_rec),
        "fetchMode": f"self_media_{platform}",
        "snippet": full_text[:220],
        "fullContent": {
            "fullText": full_text,
            "images": media_urls,
            "videos": video_urls,
            "author": l2_author_name(content_rec),
            "publishedAt": l2_published_date(content_rec),
            "comments": comments,
        },
        "comments": comments,
        "rawContent": content_rec,
    }
    semantic_filter = content_rec.get("semanticFilter", {})
    if isinstance(semantic_filter, dict) and semantic_filter:
        payload["semanticFilter"] = semantic_filter
    return payload


def build_l2_article_markdown(payload: Dict[str, Any]) -> str:
    full_content = payload.get("fullContent", {})
    if not isinstance(full_content, dict):
        full_content = {}
    comments = full_content.get("comments", [])
    if not isinstance(comments, list):
        comments = []
    images = full_content.get("images", [])
    if not isinstance(images, list):
        images = []

    lines = [
        f"# {payload.get('title', 'untitled')}",
        "",
        f"- 来源: {payload.get('url', '')}",
        f"- 来源域名: {payload.get('source', '')}",
        f"- 发布时间: {payload.get('publishedDate', '')}",
        f"- 抓取时间: {payload.get('crawledAt', '')}",
        f"- 抓取模式: {payload.get('fetchMode', '')}",
        f"- 作者: {full_content.get('author', 'unknown')}",
        f"- 评论数: {len(comments)}",
        "",
        "## 正文",
        "",
        str(full_content.get("fullText", "")),
        "",
        f"## 配图 ({len(images)})",
        "",
    ]
    lines.extend([f"{idx + 1}. {img}" for idx, img in enumerate(images)])
    lines.extend(["", f"## 评论 ({len(comments)})", ""])
    for idx, comment in enumerate(comments, start=1):
        if not isinstance(comment, dict):
            continue
        commenter = (
            str(comment.get("nickname", "")).strip()
            or str(comment.get("author", "")).strip()
            or str(comment.get("user_name", "")).strip()
            or "unknown"
        )
        created_at = str(comment.get("create_date_time", "")).strip() or str(comment.get("create_time", "")).strip()
        content = str(comment.get("content", "")).strip() or str(comment.get("text", "")).strip()
        lines.append(f"{idx}. {commenter} | {created_at}")
        if content:
            lines.append(content)
        lines.append("")
    return "\n".join(lines)


def build_l2_article_markdown_v2(payload: Dict[str, Any]) -> str:
    full_content = payload.get("fullContent", {})
    if not isinstance(full_content, dict):
        full_content = {}
    semantic_filter = payload.get("semanticFilter", {})
    if not isinstance(semantic_filter, dict):
        semantic_filter = {}
    comments = full_content.get("comments", [])
    if not isinstance(comments, list):
        comments = []
    images = full_content.get("images", [])
    if not isinstance(images, list):
        images = []

    lines = [
        f"# {payload.get('title', 'untitled')}",
        "",
        f"- 来源: {payload.get('url', '')}",
        f"- 来源域名: {payload.get('source', '')}",
        f"- 发布时间: {payload.get('publishedDate', '')}",
        f"- 抓取时间: {payload.get('crawledAt', '')}",
        f"- 抓取模式: {payload.get('fetchMode', '')}",
        f"- 作者: {full_content.get('author', 'unknown')}",
        f"- 评论数: {len(comments)}",
    ]

    if semantic_filter:
        matched_aspects = semantic_filter.get("matchedAspects", [])
        if not isinstance(matched_aspects, list):
            matched_aspects = []
        lines.extend(
            [
                f"- 语义筛选保留: {semantic_filter.get('keep', '')}",
                f"- 语义筛分数: {semantic_filter.get('score', '')}",
                f"- 语义筛标签: {', '.join(str(item).strip() for item in matched_aspects if str(item).strip())}",
                f"- 语义筛原因: {semantic_filter.get('reason', '')}",
            ]
        )

    lines.extend(["", "## 正文", "", str(full_content.get("fullText", "")), "", f"## 配图 ({len(images)})", ""])

    feature_signals = semantic_filter.get("featureSignals", {})
    if isinstance(feature_signals, dict) and feature_signals:
        lines.extend(["## 特征标签", ""])
        for key, value in feature_signals.items():
            if isinstance(value, list):
                rendered = ", ".join(str(item).strip() for item in value if str(item).strip())
            else:
                rendered = str(value).strip()
            if rendered:
                lines.append(f"- {key}: {rendered}")
        lines.append("")

    lines.extend([f"{idx + 1}. {img}" for idx, img in enumerate(images)])
    lines.extend(["", f"## 评论 ({len(comments)})", ""])
    for idx, comment in enumerate(comments, start=1):
        if not isinstance(comment, dict):
            continue
        commenter = (
            str(comment.get("nickname", "")).strip()
            or str(comment.get("author", "")).strip()
            or str(comment.get("user_name", "")).strip()
            or "unknown"
        )
        created_at = str(comment.get("create_date_time", "")).strip() or str(comment.get("create_time", "")).strip()
        content = str(comment.get("content", "")).strip() or str(comment.get("text", "")).strip()
        lines.append(f"{idx}. {commenter} | {created_at}")
        if content:
            lines.append(content)
        lines.append("")
    return "\n".join(lines)


def normalize_l2_output_to_article_dirs(
    save_path: str,
    topic: str,
    source: str,
    platform: str,
    require_semantic_filter: bool = False,
) -> int:
    root = Path(save_path)
    if not root.exists():
        return 0

    for child in root.iterdir():
        if child.is_dir() and (
            (child / L2_NORMALIZED_MARKER).exists()
            or (child / "article.json").exists()
            or (child / "article.md").exists()
        ):
            shutil.rmtree(child, ignore_errors=True)

    content_records: List[Dict[str, Any]] = []
    comments_by_content_id: Dict[str, List[Dict[str, Any]]] = {}

    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in (".json", ".jsonl"):
            continue
        lowered_name = path.name.lower()
        records = load_json_records(path)
        if "content" in lowered_name:
            content_records.extend(records)
        elif "comment" in lowered_name:
            for rec in records:
                content_id = l2_content_id(rec)
                if not content_id:
                    note_id = str(rec.get("note_id", "")).strip()
                    content_id = note_id
                if not content_id:
                    continue
                comments_by_content_id.setdefault(content_id, []).append(rec)

    written = 0
    used_dir_names: set[str] = set()
    seen_content_ids: set[str] = set()
    seen_content_urls: set[str] = set()
    seen_text_signatures: set[str] = set()
    title_pool: List[str] = []
    text_pool: List[str] = []
    candidate_records: List[Tuple[Dict[str, Any], List[Dict[str, Any]]]] = []

    for rec in content_records:
        if require_semantic_filter and not l2_record_passes_semantic_filter(rec):
            continue
        content_id = l2_content_id(rec)
        comments = comments_by_content_id.get(content_id, []) if content_id else []
        if l2_is_near_duplicate(
            rec,
            seen_ids=seen_content_ids,
            seen_urls=seen_content_urls,
            seen_text_signatures=seen_text_signatures,
            title_pool=title_pool,
            text_pool=text_pool,
        ):
            continue
        l2_register_dedup_tokens(
            rec,
            seen_ids=seen_content_ids,
            seen_urls=seen_content_urls,
            seen_text_signatures=seen_text_signatures,
            title_pool=title_pool,
            text_pool=text_pool,
        )
        candidate_records.append((rec, comments))

    candidate_records.sort(
        key=lambda item: l2_record_quality_score(item[0], item[1]),
        reverse=True,
    )

    for rec, comments in candidate_records:
        content_id = l2_content_id(rec) or dedup_key_from_record(rec)

        payload = build_l2_article_payload(topic=topic, source=source, platform=platform, content_rec=rec, comments=comments)

        base_name = sanitize_path_part(str(payload.get("title", "")).strip()) or sanitize_path_part(content_id)
        folder_name = base_name
        if folder_name in used_dir_names:
            suffix = sanitize_path_part(content_id)[-12:] or str(len(used_dir_names) + 1)
            folder_name = f"{base_name}_{suffix}"
        seq = 2
        while folder_name in used_dir_names:
            folder_name = f"{base_name}_{seq}"
            seq += 1
        used_dir_names.add(folder_name)

        article_dir = root / folder_name
        article_dir.mkdir(parents=True, exist_ok=True)
        (article_dir / L2_NORMALIZED_MARKER).write_text("generated\n", encoding="utf-8")
        (article_dir / "article.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        (article_dir / "article.md").write_text(build_l2_article_markdown_v2(payload), encoding="utf-8")
        (article_dir / "comments.json").write_text(json.dumps(comments, ensure_ascii=False, indent=2), encoding="utf-8")
        images = payload.get("fullContent", {}).get("images", []) if isinstance(payload.get("fullContent"), dict) else []
        videos = payload.get("fullContent", {}).get("videos", []) if isinstance(payload.get("fullContent"), dict) else []
        (article_dir / "images.txt").write_text(
            "\n".join(item for item in images if isinstance(item, str)),
            encoding="utf-8",
        )
        (article_dir / "videos.txt").write_text(
            "\n".join(item for item in videos if isinstance(item, str)),
            encoding="utf-8",
        )
        written += 1

    if written > 0:
        print(f"[L2 sync] article dirs refreshed: {written}")
    else:
        print("[L2 sync] no content records converted")
    return written


def apply_crop_tags_to_l2_output(save_path: str, query: str, topic: str) -> None:
    files, records, tagged = annotate_crop_tags_in_output_dir(save_path, query=query, topic=topic)
    if files > 0:
        print(f"[L2 crop tags] files={files}, records={records}, updated={tagged}")
    else:
        print("[L2 crop tags] no json/jsonl files to process")


def apply_self_media_tag_filter_to_l2_output(
    save_path: str,
    tag_keywords: List[str],
    match_mode: str = "any",
    keep_unmatched: bool = False,
) -> None:
    files, records, tagged, kept = annotate_and_filter_self_media_tags_in_output_dir(
        save_path,
        tag_keywords=tag_keywords,
        match_mode=match_mode,
        keep_unmatched=keep_unmatched,
    )
    if files > 0:
        print(
            f"[L2 self-media tags] files={files}, records={records}, "
            f"tagged={tagged}, kept={kept}, mode={match_mode}, keep_unmatched={keep_unmatched}"
        )
    else:
        print("[L2 self-media tags] no json/jsonl files to process")


def apply_crop_relevance_filter_to_l2_output(
    save_path: str,
    crop_targets: List[str],
) -> None:
    files, records, tagged, kept = annotate_and_filter_crop_relevance_in_output_dir(
        save_path,
        crop_targets=crop_targets,
    )
    if files > 0:
        print(
            f"[L2 crop relevance] files={files}, records={records}, "
            f"tagged={tagged}, kept={kept}, crop_targets={crop_targets}"
        )
    else:
        print("[L2 crop relevance] no content/comment files to process")


def apply_exclude_keyword_filter_to_l2_output(
    save_path: str,
    exclude_keywords: List[str],
    keep_unmatched: bool = False,
) -> None:
    files, records, tagged, kept = annotate_and_filter_exclude_keywords_in_output_dir(
        save_path,
        exclude_keywords=exclude_keywords,
        keep_unmatched=keep_unmatched,
    )
    if files > 0:
        print(
            f"[L2 exclude keywords] files={files}, records={records}, "
            f"tagged={tagged}, kept={kept}, keep_unmatched={keep_unmatched}"
        )
    else:
        print("[L2 exclude keywords] no json/jsonl files to process")


def apply_semantic_filter_to_l2_output(
    save_path: str,
    topic: str,
    query: str,
    source: str,
    semantic_cfg: Dict[str, Any],
) -> None:
    files, records, kept, errors = apply_semantic_filter_to_output_dir(
        save_path,
        topic=topic,
        query=query,
        source=source,
        cfg=semantic_cfg,
    )
    if files > 0:
        print(
            f"[L2 semantic filter] files={files}, records={records}, "
            f"kept={kept}, errors={errors}, method={semantic_cfg.get('method', '')}, "
            f"model={semantic_cfg.get('model', '')}, rerank_model={semantic_cfg.get('rerankModel', '')}"
        )
    else:
        print("[L2 semantic filter] no content/comment files to process")


def run_and_echo(cmd: List[str], cwd: Optional[str], interactive: bool = False) -> Tuple[int, str]:
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    if interactive:
        res = subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
        )
        return res.returncode, ""
    res = subprocess.run(
        cmd,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.stdout:
        print(res.stdout.rstrip())
    if res.stderr:
        print(res.stderr.rstrip(), file=sys.stderr)
    return res.returncode, f"{res.stdout}\n{res.stderr}"


def parse_l1_success_count(output: str) -> int:
    patterns = [
        r"Crawled successfully:\s*(\d+)\s*/\s*(\d+)",
        r"(\d+)\s*/\s*(\d+)",
    ]
    for pat in patterns:
        m = re.search(pat, output, flags=re.IGNORECASE)
        if m:
            return int(m.group(1))
    return 0


def is_l2_empty_window_output(output: str) -> bool:
    text = (output or "").strip()
    if not text:
        return False
    markers = (
        "这里还没有内容",
        "cards': []",
        '"cards": []',
        "no content",
        "empty cards",
    )
    lowered = text.lower()
    return any(marker in text for marker in markers) or any(marker in lowered for marker in ("no content", "empty cards"))

def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Multi-source crawler router with source classification")
    parser.add_argument("--params-file", default="", help="JSON file for run parameters")
    parser.add_argument("--query", default="", help="search query")
    parser.add_argument("--topic", default="", help="topic name (default=query)")
    parser.add_argument("--sources", default="", help="comma-separated sources")
    parser.add_argument("--output-root", default="", help="unified output root (default: current working directory)")
    parser.add_argument("--per-site-limit", type=int, default=10, help="L1 candidate URLs per source per round")
    parser.add_argument("--limit", type=int, default=50, help="L1 target records per source")
    parser.add_argument("--l1-web-fetch-limit", type=int, default=20, help="L1 max candidate URLs fetched per round")
    parser.add_argument("--l1-max-fetch-rounds", type=int, default=12, help="L1 max discovery rounds per run")
    parser.add_argument("--l1-max-stagnant-rounds", type=int, default=2, help="L1 stop a run after consecutive no-new-URL rounds")
    parser.add_argument("--l1-candidate-multiplier", type=int, default=2, help="L1 candidate multiplier for web fetch")
    parser.add_argument("--required-per-source", type=int, default=0, help="minimum achieved count per source in non-continuous mode")
    parser.add_argument("--timeout", type=int, default=30, help="L1 request timeout seconds")
    parser.add_argument("--delay-ms", type=int, default=900, help="L1 delay between fetches in ms")
    parser.add_argument("--continuous", action="store_true", help="keep crawling until no new content appears or manually stopped")
    parser.add_argument("--continuous-idle-rounds", type=int, default=2, help="stop after N continuous rounds with no growth")
    parser.add_argument("--continuous-growth-min", type=int, default=1, help="minimum new records to count as growth in one round")
    parser.add_argument("--continuous-sleep-sec", type=int, default=3, help="sleep seconds between continuous rounds")
    parser.add_argument("--continuous-round-step", type=int, default=8, help="extra L1 max-fetch-rounds added per continuous round")
    parser.add_argument("--continuous-max-rounds", type=int, default=0, help="max rounds per source in continuous mode, 0 means unlimited")
    parser.add_argument("--window-start-date", default="", help="time-window start date (YYYY-MM-DD)")
    parser.add_argument("--window-end-date", default="", help="time-window end date (YYYY-MM-DD)")
    parser.add_argument("--window-size-days", type=int, default=1, help="window size in days")
    parser.add_argument("--window-recent-first", action="store_true", help="process time windows from recent to older")
    parser.add_argument("--window-auto-backfill", action="store_true", help="if no window dates are given, build windows from today backward")
    parser.add_argument("--disable-window-auto-backfill", action="store_true", help="disable implicit auto backfill for L2/self_media sources")
    parser.add_argument("--window-lookback-days", type=int, default=30, help="days to look back when --window-auto-backfill is enabled")
    parser.add_argument("--source-config", default="", help="source-level override config JSON")
    parser.add_argument("--l2-project-path", default="", help="L2 MediaCrawler project path (default: local workflow-complex/scripts/MediaCrawler)")
    parser.add_argument("--l2-cookie", default="", help="external cookie string for self_media/L2 sources")
    parser.add_argument("--l2-cookie-file", default="", help="external cookie file path for self_media/L2 sources")
    parser.add_argument("--l2-cookie-env", default="", help="environment variable name that stores cookie text for self_media/L2 sources")
    parser.add_argument(
        "--l2-max-notes-count",
        type=int,
        default=None,
        help="override L2 max notes count regardless of source-config limit",
    )
    parser.add_argument(
        "--l2-max-comments-count-singlenotes",
        type=int,
        default=None,
        help="override L2 max comments fetched per single note; use 0 to disable comment fetching",
    )
    parser.add_argument(
        "--l2-sleep-sec",
        type=float,
        default=None,
        help="override L2 per-note sleep seconds; use a larger value when comment crawling needs a slower pace",
    )
    parser.add_argument(
        "--l2-extra-arg",
        action="append",
        default=None,
        help="append one extra raw argument to the underlying L2 crawler command; repeat for multiple values",
    )
    parser.add_argument("--disable-semantic-filter", action="store_true", help="disable semantic filtering for this run")
    parser.add_argument("--max-attempts-per-source", type=int, default=10, help="hard cap attempts per source (default: 10, 0 = no cap)")
    parser.add_argument("--retry-interval-sec", type=int, default=3, help="retry interval in non-continuous mode")
    parser.add_argument("--continue-on-error", action="store_true", help="continue to next source on failure")
    parser.add_argument("--dry-run", action="store_true", help="print commands only")
    cli_dests = collect_cli_dests(parser, sys.argv[1:])
    args = parser.parse_args()
    params = load_params_file(args.params_file)
    args = apply_params_file(args, params, cli_dests)

    if not args.query:
        print("Missing required parameter: --query or params-file.query")
        return 1
    if not args.sources:
        print("Missing required parameter: --sources or params-file.sources")
        return 1

    args.topic = args.topic or args.query
    sources = parse_sources(args.sources)
    if not sources:
        print("Invalid --sources")
        return 1
    unsupported = [source for source in sources if source in UNSUPPORTED_SOURCES]
    if unsupported:
        print(f"Unsupported source(s): {', '.join(unsupported)}")
        return 1

    cfg = load_source_config(args.source_config)
    l1_crawler = Path(__file__).resolve().parents[1] / "reference" / "workflow-simple" / "scripts" / "site_search_crawler.py"
    people_crawler = Path(__file__).resolve().parents[1] / "scripts" / "people_crawler.py"
    news_cn_crawler = Path(__file__).resolve().parents[1] / "scripts" / "news_cn_crawler.py"
    farmer_crawler = Path(__file__).resolve().parents[1] / "scripts" / "farmer_crawler.py"
    sohu_crawler = Path(__file__).resolve().parents[1] / "scripts" / "sohu_crawler.py"
    paper_people_crawler = Path(__file__).resolve().parents[1] / "scripts" / "paper_people_crawler.py"
    default_l2_project = str(
        (Path(__file__).resolve().parents[1] / "reference" / "workflow-complex" / "scripts" / "MediaCrawler").resolve()
    )
    l2_project_path = args.l2_project_path or os.environ.get("PROJECT_PATH", "") or default_l2_project
    semantic_filter_cfg = build_semantic_filter_config(ROOT_DIR, l2_project_path=l2_project_path)
    if args.disable_semantic_filter:
        semantic_filter_cfg["enabled"] = False
        semantic_filter_cfg["rawEnabled"] = False
        print("[semantic filter] disabled by --disable-semantic-filter")
    if semantic_filter_cfg.get("rawEnabled") and not semantic_filter_cfg.get("enabled"):
        print(
            "[semantic filter] configured but incomplete; "
            "need SEMANTIC_FILTER_BASE_URL/CHAT_URL and SEMANTIC_FILTER_MODEL"
        )
    elif semantic_filter_cfg.get("enabled"):
        print(
            f"[semantic filter] enabled: model={semantic_filter_cfg.get('model', '')}, "
            f"url={semantic_filter_cfg.get('chatUrl', '')}"
        )
    out_root = Path(args.output_root) if args.output_root else default_output_root()
    window_start_raw = args.window_start_date
    window_end_raw = args.window_end_date
    auto_backfill_enabled = bool(args.window_auto_backfill)
    if not window_start_raw and not window_end_raw and not args.disable_window_auto_backfill:
        has_l2_source = any(source_uses_l2(source, cfg.get(source, {}) if isinstance(cfg, dict) else {}) for source in sources)
        if has_l2_source:
            auto_backfill_enabled = True
    if auto_backfill_enabled and not window_start_raw and not window_end_raw:
        auto_end = datetime.now().date()
        lookback_days = max(1, int(args.window_lookback_days))
        auto_start = auto_end - timedelta(days=lookback_days - 1)
        window_start_raw = auto_start.isoformat()
        window_end_raw = auto_end.isoformat()
        print(
            f"[time windows] auto backfill enabled: start={window_start_raw}, "
            f"end={window_end_raw}, recent_first={args.window_recent_first or True}"
        )
    windows = build_time_windows(
        window_start_raw,
        window_end_raw,
        args.window_size_days,
        recent_first=(args.window_recent_first or auto_backfill_enabled),
    )

    total = len(sources)
    success = 0
    failed = 0
    l1_count = 0
    l2_count = 0
    user_stopped = False
    topic_source_results: List[Dict[str, Any]] = []

    def record_topic_source_result(result: Dict[str, Any]) -> None:
        source_key = str(result.get("source", "")).strip().lower()
        for i, item in enumerate(topic_source_results):
            if str(item.get("source", "")).strip().lower() == source_key:
                topic_source_results[i] = result
                break
        else:
            topic_source_results.append(result)
        summary_path = write_topic_summary(
            out_root,
            args.topic,
            topic_source_results,
            success_count=success,
            failed_count=failed,
        )
        print(f"[topic] summary updated: {summary_path}")

    try:
        for idx, source in enumerate(sources, start=1):
            override = cfg.get(source, {}) if isinstance(cfg, dict) else {}
            if not isinstance(override, dict):
                override = {}

            route, platform = resolve_route(source, override)
            category = resolve_source_category(source, route, override)
            source_output_dir = build_classified_output_dir(out_root, args.topic, category, source)
            source_result: Dict[str, Any] = {
                "source": source,
                "category": category,
                "route": route,
                "platform": platform,
                "outputPath": str(source_output_dir.resolve()),
                "status": "pending",
                "required": 0,
                "achieved": 0,
                "attempts": 0,
                "windows": [render_window_label(start, end) for start, end in windows],
                "message": "",
                "exitCode": 0,
                "summaryPath": "",
            }
            if route == "l2":
                l2_count += 1
                if not platform:
                    print(f"\n[{idx}/{total}] source={source} missing L2 platform")
                    print('set source-config like {"route":"l2","platform":"wb|xhs|dy..."}')
                    failed += 1
                    source_result["status"] = "failed"
                    source_result["message"] = "missing L2 platform"
                    source_result["exitCode"] = 2
                    record_topic_source_result(source_result)
                    continue

                if str(override.get("l2_lt", "qrcode")).strip().lower() == "cookie":
                    has_external_cookie_cfg = any(
                        str(getattr(args, k, "") or "").strip()
                        for k in ("l2_cookie", "l2_cookie_file", "l2_cookie_env")
                    )
                    has_cookie_cfg = any(
                        str(override.get(k, "")).strip()
                        for k in ("l2_cookie", "l2_cookie_file", "l2_cookie_env")
                    )
                    if not has_external_cookie_cfg and not has_cookie_cfg and not default_l2_cookie_file(source).exists():
                        failed += 1
                        print(
                            f"\n[{idx}/{total}] source={source} uses cookie login but no cookie config found "
                            f"(expected default file: {default_l2_cookie_file(source)})"
                        )
                        source_result["status"] = "failed"
                        source_result["message"] = f"missing cookie config: {default_l2_cookie_file(source)}"
                        source_result["exitCode"] = 2
                        record_topic_source_result(source_result)
                        continue

                cmd, l2_save_path = build_l2_command(source, platform, args, override, source_output_dir)
                cwd = l2_project_path
            elif route == "people":
                l1_count += 1
                cmd = build_people_command(
                    args,
                    override,
                    people_crawler,
                    output_root=str((out_root / sanitize_path_part(args.topic)).resolve()),
                    output_subdir=str(Path(category) / sanitize_path_part(source)),
                    crawl_all_pages=args.continuous,
                )
                l2_save_path = ""
                cwd = None
            elif route == "news_cn":
                l1_count += 1
                cmd = build_news_cn_command(
                    args,
                    override,
                    news_cn_crawler,
                    output_root=str((out_root / sanitize_path_part(args.topic)).resolve()),
                    output_subdir=str(Path(category) / sanitize_path_part(source)),
                    crawl_all_pages=args.continuous,
                )
                l2_save_path = ""
                cwd = None
            elif route == "farmer":
                l1_count += 1
                cmd = build_farmer_command(
                    args,
                    override,
                    farmer_crawler,
                    output_root=str((out_root / sanitize_path_part(args.topic)).resolve()),
                    output_subdir=str(Path(category) / sanitize_path_part(source)),
                    crawl_all_pages=args.continuous,
                )
                l2_save_path = ""
                cwd = None
            elif route == "sohu":
                l1_count += 1
                cmd = build_sohu_command(
                    args,
                    override,
                    sohu_crawler,
                    output_root=str((out_root / sanitize_path_part(args.topic)).resolve()),
                    output_subdir=str(Path(category) / sanitize_path_part(source)),
                    crawl_all_pages=args.continuous,
                )
                l2_save_path = ""
                cwd = None
            elif route == "paper_people":
                l1_count += 1
                cmd = build_paper_people_command(
                    args,
                    override,
                    paper_people_crawler,
                    output_root=str((out_root / sanitize_path_part(args.topic)).resolve()),
                    output_subdir=str(Path(category) / sanitize_path_part(source)),
                )
                l2_save_path = ""
                cwd = None
            else:
                l1_count += 1
                cmd = build_l1_command(
                    source,
                    args,
                    override,
                    l1_crawler,
                    output_root=str((out_root / sanitize_path_part(args.topic)).resolve()),
                    output_subdir=str(Path(category) / sanitize_path_part(source)),
                )
                l2_save_path = ""
                cwd = None

            required = int(override.get("required_count", args.required_per_source))
            if required <= 0:
                required = int(override.get("limit", args.limit))
            source_result["required"] = required
            source_success = True
            for window_idx, (window_start, window_end) in enumerate(windows, start=1):
                window_label = render_window_label(window_start, window_end)
                window_query = augment_query_by_window(args.query, window_start, window_end)
                continuous_mode = args.continuous or (window_start is not None and window_end is not None)
                l1_seen_urls_file = ""
                current_l2_raw_path = ""
                current_l2_processed_path = ""

                if route == "l1":
                    l1_seen_urls_file = build_l1_seen_urls_file(out_root, args.topic, category, source, window_label)
                elif route == "l2":
                    current_l2_raw_dir = build_l2_raw_dir(source_output_dir, window_label)
                    current_l2_processed_dir = build_l2_processed_dir(source_output_dir, window_label)
                    current_l2_raw_dir.mkdir(parents=True, exist_ok=True)
                    current_l2_processed_dir.parent.mkdir(parents=True, exist_ok=True)
                    current_l2_raw_path = str(current_l2_raw_dir.resolve())
                    current_l2_processed_path = str(current_l2_processed_dir.resolve())

                if route == "l2" and not args.dry_run:
                    apply_l2_window_to_mediacrawler_config(
                        l2_project_path=l2_project_path,
                        platform=platform,
                        start_day=window_start,
                        end_day=window_end,
                    )
                    apply_l2_runtime_overrides_to_mediacrawler_config(
                        l2_project_path=l2_project_path,
                        override=override,
                    )

                attempt = 1
                source_done = False
                last_achieved = -1
                idle_rounds = 0
                keyword_batch_idx = 0
                base_l1_limit = int(override.get("limit", args.limit))
                base_l1_fetch_rounds = int(override.get("max_fetch_rounds", args.l1_max_fetch_rounds))
                l2_page_size = estimate_l2_page_size(platform)
                base_l2_pages = int(
                    override.get(
                        "l2_start_pages",
                        max(1, math.ceil(max(1, int(override.get("limit", args.limit))) / max(1, l2_page_size))),
                    )
                )
                l2_page_growth_step = int(override.get("l2_page_growth_step", 1))
                if window_start is not None and window_end is not None and route == "l1":
                    # Make windowed L1 crawl aggressive by default to reduce manual tuning.
                    base_l1_limit = max(base_l1_limit, 1000)
                    base_l1_fetch_rounds = max(base_l1_fetch_rounds, 80)

                single_pass_l2_window = route == "l2" and window_start is not None and window_end is not None
                l2_keyword_batches = (
                    build_l2_keyword_batches(
                        base_query=window_query,
                        topic=args.topic,
                        override=override,
                    )
                    if route == "l2"
                    else []
                )
                if route == "l2" and not l2_keyword_batches:
                    l2_keyword_batches = [build_l2_keywords_value(base_query=window_query, topic=args.topic, override=override)]

                while not source_done:
                    source_result["attempts"] = attempt
                    run_cmd = list(cmd)

                    if route == "l1":
                        run_cmd = set_cli_arg(run_cmd, "--seen-urls-file", l1_seen_urls_file)
                        if window_start is not None and window_end is not None:
                            run_cmd = set_cli_arg(run_cmd, "--start-date", window_start.isoformat())
                            run_cmd = set_cli_arg(run_cmd, "--end-date", window_end.isoformat())
                        else:
                            run_cmd = set_cli_arg(run_cmd, "--start-date", "")
                            run_cmd = set_cli_arg(run_cmd, "--end-date", "")
                        l1_query = args.query if (source == "paper.people.com.cn" and window_start is not None and window_end is not None) else window_query
                        run_cmd = set_cli_arg(run_cmd, "--query", l1_query)
                        run_cmd = set_cli_arg(run_cmd, "--topic", args.topic)
                        run_cmd = set_cli_flag(run_cmd, "--crawl-all-pages", source == "people.com.cn" and continuous_mode)
                    elif route == "people":
                        run_cmd = set_cli_arg(run_cmd, "--query", window_query)
                        run_cmd = set_cli_arg(run_cmd, "--topic", args.topic)
                        run_cmd = set_cli_flag(run_cmd, "--crawl-all-pages", continuous_mode)
                    elif route == "news_cn":
                        run_cmd = set_cli_arg(run_cmd, "--query", window_query)
                        run_cmd = set_cli_arg(run_cmd, "--topic", args.topic)
                        run_cmd = set_cli_flag(run_cmd, "--crawl-all-pages", continuous_mode)
                    elif route == "farmer":
                        run_cmd = set_cli_arg(run_cmd, "--query", window_query)
                        run_cmd = set_cli_arg(run_cmd, "--topic", args.topic)
                        run_cmd = set_cli_flag(run_cmd, "--crawl-all-pages", continuous_mode)
                    elif route == "sohu":
                        run_cmd = set_cli_arg(run_cmd, "--query", window_query)
                        run_cmd = set_cli_arg(run_cmd, "--topic", args.topic)
                        run_cmd = set_cli_flag(run_cmd, "--crawl-all-pages", continuous_mode)
                    elif route == "paper_people":
                        effective_start = window_start.isoformat() if window_start is not None else datetime.now().date().isoformat()
                        effective_end = window_end.isoformat() if window_end is not None else effective_start
                        run_cmd = set_cli_arg(run_cmd, "--start-date", effective_start)
                        run_cmd = set_cli_arg(run_cmd, "--end-date", effective_end)
                        run_cmd = set_cli_arg(run_cmd, "--query", window_query)
                        run_cmd = set_cli_arg(run_cmd, "--topic", args.topic)
                    else:
                        current_keywords = l2_keyword_batches[min(keyword_batch_idx, len(l2_keyword_batches) - 1)]
                        run_cmd = set_cli_arg(
                            run_cmd,
                            "--keywords",
                            current_keywords,
                        )
                        if current_l2_raw_path:
                            run_cmd = set_cli_arg(
                                run_cmd,
                                "--save_data_path",
                                current_l2_raw_path,
                            )

                    if continuous_mode and route == "l1":
                        dynamic_limit = max(1, base_l1_limit) * attempt
                        dynamic_fetch_rounds = max(1, base_l1_fetch_rounds + (attempt - 1) * args.continuous_round_step)
                        run_cmd = set_cli_arg(run_cmd, "--limit", str(dynamic_limit))
                        run_cmd = set_cli_arg(run_cmd, "--max-fetch-rounds", str(dynamic_fetch_rounds))
                    elif route == "l2":
                        dynamic_l2_pages = max(1, base_l2_pages)
                        if attempt > 1:
                            dynamic_l2_pages += max(1, l2_page_growth_step) * (attempt - 1)
                        cli_l2_limit = getattr(args, "l2_max_notes_count", None)
                        if cli_l2_limit is None:
                            dynamic_l2_limit = max(1, dynamic_l2_pages) * max(1, l2_page_size)
                        else:
                            dynamic_l2_limit = max(1, int(cli_l2_limit))
                        run_cmd = set_cli_arg(run_cmd, "--max_notes_count", str(dynamic_l2_limit))
                        if str(platform).strip().lower() == "xhs":
                            page_batch_size = int(override.get("l2_pages_per_attempt", dynamic_l2_pages))
                            page_batch_size = max(1, page_batch_size)
                            start_page = 1 + (attempt - 1) * page_batch_size
                            run_cmd = set_cli_arg(run_cmd, "--start-page", str(start_page))
                            run_cmd = set_cli_arg(run_cmd, "--max-pages", str(page_batch_size))

                    print(
                        f"\n[{idx}/{total}] source={source} category={category} "
                        f"route={route.upper()}{(':'+platform) if platform else ''} "
                        f"window={window_idx}/{len(windows)}({window_label}) attempt={attempt}"
                    )
                    if route == "l2":
                        print(
                            f"keyword-batch: {keyword_batch_idx + 1}/{max(1, len(l2_keyword_batches))}"
                        )
                    if route == "l2" and current_l2_raw_path:
                        print("output(raw):", current_l2_raw_path)
                        print("output(processed):", current_l2_processed_path)
                    else:
                        print("output:", str(source_output_dir.resolve()))
                    print("cmd:", " ".join(run_cmd))
                    if cwd:
                        print("cwd:", cwd)

                    if args.dry_run:
                        source_result["status"] = "dry_run"
                        source_result["message"] = f"dry run only, window={window_label}"
                        source_result["exitCode"] = 0
                        source_done = True
                        continue

                    interactive_verification = route == "l2" and bool(override.get("l2_interactive_verification", False))
                    code, combined_output = run_and_echo(run_cmd, cwd=cwd, interactive=interactive_verification)
                    if code == 0:
                        source_output_root = str((out_root / sanitize_path_part(args.topic)).resolve())
                        source_output_subdir = str(Path(category) / sanitize_path_part(source))
                        achieved = 0
                        if route == "l2":
                            if not current_l2_raw_path or not current_l2_processed_path:
                                raise RuntimeError(f"missing L2 window paths for source={source} window={window_label}")
                            refresh_l2_processed_dir(
                                Path(current_l2_raw_path),
                                Path(current_l2_processed_path),
                            )
                            dedup_l2_content_only(current_l2_processed_path)
                            apply_crop_tags_to_l2_output(current_l2_processed_path, query=window_query, topic=args.topic)
                            if bool(override.get("self_media_require_crop_relevance", False)):
                                crop_targets = detect_crop_targets(query=window_query, topic=args.topic)
                                if crop_targets:
                                    apply_crop_relevance_filter_to_l2_output(
                                        current_l2_processed_path,
                                        crop_targets=crop_targets,
                                    )
                            raw_exclude_keywords = override.get("self_media_exclude_keywords", [])
                            exclude_keywords = [str(item).strip() for item in raw_exclude_keywords if str(item).strip()] if isinstance(raw_exclude_keywords, list) else []
                            if exclude_keywords:
                                apply_exclude_keyword_filter_to_l2_output(
                                    current_l2_processed_path,
                                    exclude_keywords=exclude_keywords,
                                    keep_unmatched=False,
                                )
                            raw_self_media_tags = override.get("self_media_tags", [])
                            self_media_tags = [str(item).strip() for item in raw_self_media_tags if str(item).strip()] if isinstance(raw_self_media_tags, list) else []
                            if self_media_tags:
                                apply_self_media_tag_filter_to_l2_output(
                                    current_l2_processed_path,
                                    tag_keywords=self_media_tags,
                                    match_mode=str(override.get("self_media_tag_match_mode", "any")).strip().lower() or "any",
                                    keep_unmatched=bool(override.get("self_media_keep_unmatched", False)),
                                )
                            if semantic_filter_cfg.get("enabled"):
                                apply_semantic_filter_to_l2_output(
                                    current_l2_processed_path,
                                    topic=args.topic,
                                    query=window_query,
                                    source=source,
                                    semantic_cfg=semantic_filter_cfg,
                                )
                            normalize_l2_output_to_article_dirs(
                                current_l2_processed_path,
                                topic=args.topic,
                                source=source,
                                platform=platform,
                                require_semantic_filter=bool(semantic_filter_cfg.get("enabled")),
                            )
                            achieved = count_l1_dedup_content_records(source_output_dir / "processed")
                        else:
                            overview_records, _, _, _, _ = load_existing_overview(
                                args.topic,
                                output_root=source_output_root,
                                output_subdir=source_output_subdir,
                            )
                            achieved = len(overview_records)
                            if achieved == 0:
                                achieved = count_l1_dedup_content_records(source_output_dir)
                            if achieved == 0:
                                achieved = parse_l1_success_count(combined_output)
                        summary_path = write_source_summary(
                            args.topic,
                            output_root=source_output_root,
                            output_subdir=source_output_subdir,
                            article_count=achieved,
                        )
                        print(f"[{idx}/{total}] summary updated: {summary_path}")
                        source_result["achieved"] = achieved
                        source_result["summaryPath"] = str(summary_path)

                        if achieved >= required:
                            source_done = True
                            source_result["status"] = "succeeded"
                            source_result["message"] = f"reached limit: {achieved}/{required}"
                            source_result["exitCode"] = 0
                            print(
                                f"[{idx}/{total}] stop window={window_label}: "
                                f"reached limit, achieved={achieved}, required={required}"
                            )
                            continue

                        # Page-scanning special routes determine exhaustion inside their own crawler.
                        if route in {"people", "news_cn", "farmer", "sohu", "paper_people"}:
                            source_done = True
                            source_result["status"] = "partial"
                            source_result["message"] = (
                                f"exhausted available pages/content before reaching limit: {achieved}/{required}"
                            )
                            source_result["exitCode"] = 0
                            print(
                                f"[{idx}/{total}] stop window={window_label}: "
                                f"exhausted available pages/content before reaching limit, "
                                f"achieved={achieved}, required={required}"
                            )
                            continue

                        if single_pass_l2_window:
                            source_done = True
                            source_result["status"] = "partial"
                            source_result["message"] = (
                                f"window scanned once: {window_label}, achieved={achieved}/{required}"
                            )
                            source_result["exitCode"] = 0
                            print(
                                f"[{idx}/{total}] advance to next window={window_label}: "
                                f"single-pass L2 window mode, achieved={achieved}, required={required}"
                            )
                            continue

                        if continuous_mode:
                            growth = achieved if last_achieved < 0 else max(0, achieved - last_achieved)
                            if growth >= max(1, args.continuous_growth_min):
                                idle_rounds = 0
                            else:
                                idle_rounds += 1
                            last_achieved = achieved
                            print(
                                f"[{idx}/{total}] continuous status: achieved={achieved}, growth={growth}, "
                                f"idle_rounds={idle_rounds}/{args.continuous_idle_rounds}"
                            )

                            if args.continuous_max_rounds > 0 and attempt >= args.continuous_max_rounds:
                                source_done = True
                                source_result["status"] = "partial"
                                source_result["message"] = (
                                    f"reached continuous-max-rounds={args.continuous_max_rounds}, achieved={achieved}"
                                )
                                source_result["exitCode"] = 0
                                print(f"[{idx}/{total}] stop window={window_label}: reached continuous-max-rounds={args.continuous_max_rounds}")
                                continue

                            if idle_rounds >= max(1, args.continuous_idle_rounds):
                                source_done = True
                                source_result["status"] = "partial"
                                source_result["message"] = f"no growth for {idle_rounds} rounds, achieved={achieved}"
                                source_result["exitCode"] = 0
                                print(f"[{idx}/{total}] stop window={window_label}: no growth for {idle_rounds} rounds")
                                continue
                        else:
                            if achieved >= required:
                                source_done = True
                                source_result["status"] = "succeeded"
                                source_result["message"] = f"reached limit: {achieved}/{required}"
                                source_result["exitCode"] = 0
                                print(
                                    f"[{idx}/{total}] stop window={window_label}: "
                                    f"reached limit, achieved={achieved}, required={required}"
                                )
                                continue
                            if route == "l2" and keyword_batch_idx + 1 < len(l2_keyword_batches):
                                keyword_batch_idx += 1
                                print(
                                    f"[{idx}/{total}] advance keyword-batch: "
                                    f"{keyword_batch_idx + 1}/{len(l2_keyword_batches)}, achieved={achieved}, required={required}"
                                )
                                continue
                            print(
                                f"[{idx}/{total}] continue window={window_label}: "
                                f"not yet at limit, achieved={achieved}, required={required}"
                            )
                    else:
                        if route == "l1" and code == 4:
                            source_output_root = str((out_root / sanitize_path_part(args.topic)).resolve())
                            source_output_subdir = str(Path(category) / sanitize_path_part(source))
                            achieved = count_l1_dedup_content_records(source_output_dir)
                            summary_path = write_source_summary(
                                args.topic,
                                output_root=source_output_root,
                                output_subdir=source_output_subdir,
                                article_count=achieved,
                            )
                            source_result["achieved"] = achieved
                            source_result["summaryPath"] = str(summary_path)
                            source_result["status"] = "partial"
                            source_result["message"] = f"exhausted source without new content: {window_label}, achieved={achieved}"
                            source_result["exitCode"] = 0
                            print(
                                f"[{idx}/{total}] stop window={window_label}: "
                                f"L1 source exhausted without new content, achieved={achieved}"
                            )
                            source_done = True
                            continue
                        if route == "l2" and is_l2_empty_window_output(combined_output):
                            source_output_root = str((out_root / sanitize_path_part(args.topic)).resolve())
                            source_output_subdir = str(Path(category) / sanitize_path_part(source))
                            achieved = count_l1_dedup_content_records(source_output_dir / "processed")
                            summary_path = write_source_summary(
                                args.topic,
                                output_root=source_output_root,
                                output_subdir=source_output_subdir,
                                article_count=achieved,
                            )
                            source_result["achieved"] = achieved
                            source_result["summaryPath"] = str(summary_path)
                            source_result["status"] = "partial"
                            source_result["message"] = f"empty window: {window_label}, achieved={achieved}"
                            source_result["exitCode"] = 0
                            print(f"[{idx}/{total}] empty window={window_label}: no content, continue to older window")
                            source_done = True
                            continue
                        print(f"[{idx}/{total}] run failed: source={source}, exit={code}")
                        source_result["status"] = "failed"
                        source_result["message"] = f"run failed, exit={code}"
                        source_result["exitCode"] = code
                        if route == "l2" and keyword_batch_idx + 1 < len(l2_keyword_batches):
                            keyword_batch_idx += 1
                            source_result["status"] = "pending"
                            source_result["message"] = ""
                            source_result["exitCode"] = 0
                            print(
                                f"[{idx}/{total}] skip failed keyword-batch and continue: "
                                f"{keyword_batch_idx + 1}/{len(l2_keyword_batches)}"
                            )
                            continue

                    if args.max_attempts_per_source > 0 and attempt >= args.max_attempts_per_source:
                        failed += 1
                        source_success = False
                        source_result["status"] = "failed"
                        source_result["message"] = f"reached max-attempts-per-source={args.max_attempts_per_source}"
                        if not source_result["exitCode"]:
                            source_result["exitCode"] = 3
                        print(f"[{idx}/{total}] give up source={source} window={window_label}: reached max-attempts-per-source")
                        source_done = True
                        continue

                    sleep_sec = args.continuous_sleep_sec if continuous_mode else max(1, args.retry_interval_sec)
                    time.sleep(max(1, sleep_sec))
                    attempt += 1
                    keyword_batch_idx = 0

                if not source_success:
                    break
                if int(source_result.get("achieved", 0)) >= required:
                    print(
                        f"[{idx}/{total}] stop source={source}: "
                        f"target reached after window {window_label}, achieved={source_result['achieved']}, required={required}"
                    )
                    break

            if source_success:
                final_achieved = int(source_result.get("achieved", 0))
                if final_achieved >= required:
                    source_result["status"] = "succeeded"
                    source_result["message"] = f"reached limit after window scan: {final_achieved}/{required}"
                    source_result["exitCode"] = 0
                elif source_result["status"] == "pending":
                    if final_achieved >= required:
                        source_result["status"] = "succeeded"
                        source_result["message"] = f"reached limit after all windows: {final_achieved}/{required}"
                    else:
                        source_result["status"] = "partial"
                        source_result["message"] = (
                            f"exhausted all windows without reaching limit: {final_achieved}/{required}"
                        )
                    source_result["exitCode"] = 0
                success += 1
            else:
                source_result["status"] = "failed"
                if not source_result["message"]:
                    source_result["message"] = "source failed"
                if not source_result["exitCode"]:
                    source_result["exitCode"] = 3
            record_topic_source_result(source_result)
    except KeyboardInterrupt:
        user_stopped = True
        print("\nInterrupted by user, exiting gracefully...")

    write_topic_summary(
        out_root,
        args.topic,
        topic_source_results,
        success_count=success,
        failed_count=failed,
    )

    print("\nAll sources finished")
    print(f"Total sources: {total}")
    print(f"L1 route count: {l1_count}")
    print(f"L2 route count: {l2_count}")
    print(f"Succeeded: {success}")
    print(f"Failed: {failed}")

    if user_stopped:
        return 130
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())



