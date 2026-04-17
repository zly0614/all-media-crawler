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
import os
import re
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
    "paper.people.com.cn": "paper_people",
}

SOURCE_CATEGORY_LABELS = {
    "people": "people",
    "news_cn": "news_cn",
    "sohu": "sohu",
    "paper_people": "paper_people",
    "public_sites": "public_sites",
    "self_media": "self_media",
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
    if source == "paper.people.com.cn":
        return "paper_people", ""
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
    enable_cdp_mode = ""
    if "l2_enable_cdp_mode" in override:
        enable_cdp_mode = str(override.get("l2_enable_cdp_mode", "")).strip()
    keywords = str(override.get("keywords", args.query)).strip() or args.query
    max_comments_count_singlenotes = str(override.get("l2_max_comments_count_singlenotes", 20))

    cmd = [
        "uv",
        "run",
        "main.py",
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
        "--max_comments_count_singlenotes",
        max_comments_count_singlenotes,
        "--save_data_path",
        str(save_path.resolve()),
    ]
    if enable_cdp_mode:
        cmd.extend(["--enable_cdp_mode", enable_cdp_mode])

    # Cookie login support (priority: explicit cookie > cookie_file > cookie_env)
    cookie = str(override.get("l2_cookie", "")).strip()
    cookie_file = str(override.get("l2_cookie_file", "")).strip()
    cookie_env = str(override.get("l2_cookie_env", "")).strip()
    if not cookie and not cookie_file and not cookie_env:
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

    extra = override.get("l2_extra_args", [])
    if isinstance(extra, list):
        cmd.extend([str(x) for x in extra])
    use_xvfb = bool(override.get("l2_use_xvfb", False))
    if use_xvfb:
        cmd = ["xvfb-run", "-a"] + cmd
    return cmd, str(save_path.resolve())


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
    extra = override.get("extra_args", [])
    if isinstance(extra, list):
        cmd.extend([str(x) for x in extra])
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
    return windows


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
    total_records = 0
    kept_records = 0
    touched_files = 0
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in (".json", ".jsonl"):
            continue
        name = p.name.lower()
        title_threshold: float | None = None
        if "content" in name:
            title_threshold = 0.90
        elif "comment" in name:
            title_threshold = None
        else:
            continue
        t, k = dedup_json_records_in_file(p, title_threshold=title_threshold)
        if t == 0 and k == 0:
            continue
        touched_files += 1
        total_records += t
        kept_records += k
    if touched_files > 0:
        print(f"[L2 dedup] files={touched_files}, content records: {total_records} -> {kept_records}")
    else:
        print("[L2 dedup] no content files to process")
    return kept_records


def count_l2_final_content_records(save_path: str) -> int:
    root = Path(save_path)
    if not root.exists():
        return 0

    total = 0
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in (".json", ".jsonl"):
            continue
        if "content" not in p.name.lower():
            continue

        if p.suffix.lower() == ".jsonl":
            try:
                lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
            except Exception:
                continue
            total += sum(1 for line in lines if line.strip())
            continue

        if p.suffix.lower() == ".json":
            try:
                payload = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(payload, list):
                total += sum(1 for item in payload if isinstance(item, dict))
            elif isinstance(payload, dict) and payload:
                total += 1

    return total


def apply_crop_tags_to_l2_output(save_path: str, query: str, topic: str) -> None:
    files, records, tagged = annotate_crop_tags_in_output_dir(save_path, query=query, topic=topic)
    if files > 0:
        print(f"[L2 crop tags] files={files}, records={records}, updated={tagged}")
    else:
        print("[L2 crop tags] no json/jsonl files to process")


def apply_crop_relevance_filter_to_l2_output(save_path: str, crop_targets: List[str]) -> None:
    files, records, tagged, kept = annotate_and_filter_crop_relevance_in_output_dir(
        save_path,
        crop_targets=crop_targets,
    )
    if files > 0:
        print(
            f"[L2 crop relevance] files={files}, records={records}, "
            f"tagged={tagged}, kept={kept}, targets={','.join(crop_targets)}"
        )
    else:
        print("[L2 crop relevance] no json/jsonl files to process")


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


def run_and_echo(cmd: List[str], cwd: Optional[str]) -> Tuple[int, str]:
    res = subprocess.run(
        cmd,
        cwd=cwd,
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

def main() -> int:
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
    parser.add_argument("--source-config", default="", help="source-level override config JSON")
    parser.add_argument("--l2-project-path", default="", help="L2 MediaCrawler project path (default: local workflow-complex/scripts/MediaCrawler)")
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
    out_root = Path(args.output_root) if args.output_root else default_output_root()
    windows = build_time_windows(args.window_start_date, args.window_end_date, args.window_size_days)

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
                    has_cookie_cfg = any(
                        str(override.get(k, "")).strip()
                        for k in ("l2_cookie", "l2_cookie_file", "l2_cookie_env")
                    )
                    if not has_cookie_cfg and not default_l2_cookie_file(source).exists():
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

                if route == "l1":
                    l1_seen_urls_file = build_l1_seen_urls_file(out_root, args.topic, category, source, window_label)

                if route == "l2" and not args.dry_run:
                    apply_l2_window_to_mediacrawler_config(
                        l2_project_path=l2_project_path,
                        platform=platform,
                        start_day=window_start,
                        end_day=window_end,
                    )

                attempt = 0
                source_done = False
                last_achieved = -1
                idle_rounds = 0
                base_l1_limit = int(override.get("limit", args.limit))
                base_l1_fetch_rounds = int(override.get("max_fetch_rounds", args.l1_max_fetch_rounds))
                if window_start is not None and window_end is not None and route == "l1":
                    # Make windowed L1 crawl aggressive by default to reduce manual tuning.
                    base_l1_limit = max(base_l1_limit, 1000)
                    base_l1_fetch_rounds = max(base_l1_fetch_rounds, 80)

                while not source_done:
                    attempt += 1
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
                        run_cmd = set_cli_arg(run_cmd, "--keywords", window_query)

                    if continuous_mode and route == "l1":
                        dynamic_limit = max(1, base_l1_limit) * attempt
                        dynamic_fetch_rounds = max(1, base_l1_fetch_rounds + (attempt - 1) * args.continuous_round_step)
                        run_cmd = set_cli_arg(run_cmd, "--limit", str(dynamic_limit))
                        run_cmd = set_cli_arg(run_cmd, "--max-fetch-rounds", str(dynamic_fetch_rounds))

                    print(
                        f"\n[{idx}/{total}] source={source} category={category} "
                        f"route={route.upper()}{(':'+platform) if platform else ''} "
                        f"window={window_idx}/{len(windows)}({window_label}) attempt={attempt}"
                    )
                    print("output:", str(source_output_dir.resolve()))
                    print("cmd:", " ".join(run_cmd))
                    if cwd:
                        print("cwd:", cwd)

                    if args.dry_run:
                        source_done = True
                        continue

                    code, combined_output = run_and_echo(run_cmd, cwd=cwd)
                    if code == 0:
                        source_output_root = str((out_root / sanitize_path_part(args.topic)).resolve())
                        source_output_subdir = str(Path(category) / sanitize_path_part(source))
                        achieved = 0
                        if route == "l2":
                            dedup_l2_content_only(l2_save_path)
                            apply_crop_tags_to_l2_output(l2_save_path, query=window_query, topic=args.topic)
                            crop_targets = detect_crop_targets(query=window_query, topic=args.topic)
                            require_crop_relevance = bool(override.get("self_media_require_crop_relevance", True))
                            if require_crop_relevance and crop_targets:
                                apply_crop_relevance_filter_to_l2_output(
                                    l2_save_path,
                                    crop_targets=crop_targets,
                                )
                            raw_exclude_keywords = override.get("self_media_exclude_keywords", [])
                            exclude_keywords = [str(item).strip() for item in raw_exclude_keywords if str(item).strip()] if isinstance(raw_exclude_keywords, list) else []
                            if exclude_keywords:
                                apply_exclude_keyword_filter_to_l2_output(
                                    l2_save_path,
                                    exclude_keywords=exclude_keywords,
                                    keep_unmatched=False,
                                )
                            raw_self_media_tags = override.get("self_media_tags", [])
                            self_media_tags = [str(item).strip() for item in raw_self_media_tags if str(item).strip()] if isinstance(raw_self_media_tags, list) else []
                            if self_media_tags:
                                apply_self_media_tag_filter_to_l2_output(
                                    l2_save_path,
                                    tag_keywords=self_media_tags,
                                    match_mode=str(override.get("self_media_tag_match_mode", "any")).strip().lower() or "any",
                                    keep_unmatched=bool(override.get("self_media_keep_unmatched", False)),
                                )
                            achieved = count_l2_final_content_records(l2_save_path)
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
                            print(
                                f"[{idx}/{total}] continue window={window_label}: "
                                f"not yet at limit, achieved={achieved}, required={required}"
                            )
                    else:
                        print(f"[{idx}/{total}] run failed: source={source}, exit={code}")
                        source_result["status"] = "failed"
                        source_result["message"] = f"run failed, exit={code}"
                        source_result["exitCode"] = code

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

                if not source_success:
                    break

            if source_success:
                success += 1
                if source_result["status"] == "pending":
                    source_result["status"] = "succeeded"
                    source_result["message"] = f"finished with achieved={source_result['achieved']}"
                    source_result["exitCode"] = 0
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
