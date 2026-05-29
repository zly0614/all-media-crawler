#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
External website crawler entry.

This wrapper keeps the user-facing topic in Chinese when needed, but sends an
English query to external L1 site-search crawlers.

Config files:
- config/source-config.external.json: combined foreign sources
- config/source-config.external.en.json: English foreign sources
- config/source-config.external.zh.json: reserved for future Chinese-language foreign sources
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Dict, List


ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE_CONFIG = ROOT_DIR / "config" / "source-config.external.json"


TOPIC_ENGLISH_QUERY_MAP: Dict[str, str] = {
    "玉米": "corn",
    "大豆": "soybeans",
    "小麦": "wheat",
    "水稻": "rice",
    "棉花": "cotton",
    "油菜": "rapeseed OR canola",
    "高粱": "sorghum",
    "马铃薯": "potatoes",
    "土豆": "potatoes",
}

RESTRICTED_SOURCES: Dict[str, str] = {
    "reuters.com": "blocked in current environment: Reuters article/search pages are intercepted by DataDome CAPTCHA (401/challenge shell) even under Playwright browser simulation",
    "www.reuters.com": "blocked in current environment: Reuters article/search pages are intercepted by DataDome CAPTCHA (401/challenge shell) even under Playwright browser simulation",
}


def normalize_sources(raw: str) -> str:
    items: List[str] = []
    for item in (raw or "").split(","):
        value = item.strip().lower()
        if value and value not in items:
            items.append(value)
    return ",".join(items)


def resolve_english_query(query: str, english_query: str) -> str:
    explicit = str(english_query or "").strip()
    if explicit:
        return explicit

    raw = str(query or "").strip()
    if not raw:
        return raw
    if raw in TOPIC_ENGLISH_QUERY_MAP:
        return TOPIC_ENGLISH_QUERY_MAP[raw]
    return raw


def validate_sources(raw_sources: str) -> None:
    for source in [item.strip().lower() for item in raw_sources.split(",") if item.strip()]:
        reason = RESTRICTED_SOURCES.get(source, "")
        if reason:
            raise ValueError(f"restricted external source: {source}; {reason}")


def build_command(args: argparse.Namespace) -> List[str]:
    runner = ROOT_DIR / "scripts" / "run_by_source.py"
    external_query = resolve_english_query(args.query, args.english_query)
    topic = args.topic.strip() or args.query.strip() or external_query
    sources = normalize_sources(args.sources) or "brownfieldagnews.com"
    validate_sources(sources)
    source_config = args.source_config.strip() or str(DEFAULT_SOURCE_CONFIG)

    cmd: List[str] = [
        sys.executable,
        str(runner),
        "--query",
        external_query,
        "--topic",
        topic,
        "--sources",
        sources,
        "--source-config",
        source_config,
        "--output-root",
        args.output_root,
        "--limit",
        str(args.limit),
        "--per-site-limit",
        str(args.per_site_limit),
        "--l1-web-fetch-limit",
        str(args.l1_web_fetch_limit),
        "--l1-max-fetch-rounds",
        str(args.l1_max_fetch_rounds),
        "--l1-max-stagnant-rounds",
        str(args.l1_max_stagnant_rounds),
        "--l1-candidate-multiplier",
        str(args.l1_candidate_multiplier),
        "--timeout",
        str(args.timeout),
        "--delay-ms",
        str(args.delay_ms),
    ]

    if args.continue_on_error:
        cmd.append("--continue-on-error")
    if args.required_per_source > 0:
        cmd.extend(["--required-per-source", str(args.required_per_source)])
    if args.max_attempts_per_source > 0:
        cmd.extend(["--max-attempts-per-source", str(args.max_attempts_per_source)])
    if args.retry_interval_sec > 0:
        cmd.extend(["--retry-interval-sec", str(args.retry_interval_sec)])
    if args.window_start_date:
        cmd.extend(["--window-start-date", args.window_start_date])
    if args.window_end_date:
        cmd.extend(["--window-end-date", args.window_end_date])
    if args.window_size_days:
        cmd.extend(["--window-size-days", str(args.window_size_days)])
    if args.window_recent_first:
        cmd.append("--window-recent-first")
    if args.window_auto_backfill:
        cmd.append("--window-auto-backfill")
        cmd.extend(["--window-lookback-days", str(args.window_lookback_days)])
    if args.continuous:
        cmd.append("--continuous")
    if args.dry_run:
        cmd.append("--dry-run")
    return cmd


def main() -> int:
    parser = argparse.ArgumentParser(description="Run external English website crawling with an English search query.")
    parser.add_argument("--query", required=True, help="Chinese or English topic, e.g. 玉米")
    parser.add_argument("--english-query", default="", help="English query sent to external sites, e.g. corn")
    parser.add_argument("--topic", default="", help="output topic name; default keeps --query")
    parser.add_argument(
        "--sources",
        default="brownfieldagnews.com",
        help="comma-separated external source domains, e.g. brownfieldagnews.com,agriculture.com,timesofindia.indiatimes.com",
    )
    parser.add_argument(
        "--source-config",
        default="",
        help="external source config JSON (default: config/source-config.external.json; English-only: .external.en.json)",
    )
    parser.add_argument("--output-root", default="output", help="unified output root")
    parser.add_argument("--limit", type=int, default=10, help="target records per source")
    parser.add_argument("--required-per-source", type=int, default=0, help="minimum accepted records per source")
    parser.add_argument("--per-site-limit", type=int, default=10, help="candidate URLs per source per round")
    parser.add_argument("--l1-web-fetch-limit", type=int, default=20, help="L1 max candidate URLs fetched per round")
    parser.add_argument("--l1-max-fetch-rounds", type=int, default=12, help="L1 max discovery rounds per run")
    parser.add_argument("--l1-max-stagnant-rounds", type=int, default=2, help="L1 stop after consecutive no-new-URL rounds")
    parser.add_argument("--l1-candidate-multiplier", type=int, default=2, help="L1 candidate multiplier for web fetch")
    parser.add_argument("--timeout", type=int, default=60, help="request timeout seconds")
    parser.add_argument("--delay-ms", type=int, default=900, help="delay between fetches in ms")
    parser.add_argument("--max-attempts-per-source", type=int, default=10, help="hard cap attempts per source")
    parser.add_argument("--retry-interval-sec", type=int, default=3, help="retry interval between attempts")
    parser.add_argument("--window-start-date", default="", help="time-window start date (YYYY-MM-DD)")
    parser.add_argument("--window-end-date", default="", help="time-window end date (YYYY-MM-DD)")
    parser.add_argument("--window-size-days", type=int, default=1, help="window size in days")
    parser.add_argument("--window-recent-first", action="store_true", help="process windows from recent to older")
    parser.add_argument("--window-auto-backfill", action="store_true", help="build windows from today backward")
    parser.add_argument("--window-lookback-days", type=int, default=30, help="lookback days for auto backfill")
    parser.add_argument("--continue-on-error", action="store_true", default=True, help="continue remaining sources when one source fails")
    parser.add_argument("--continuous", action="store_true", help="continue until target/no-growth stop")
    parser.add_argument("--dry-run", action="store_true", help="print delegated command only")
    args = parser.parse_args()

    try:
        cmd = build_command(args)
    except ValueError as exc:
        print(str(exc))
        return 2

    external_query = resolve_english_query(args.query, args.english_query)
    print(f"external query: {external_query}")
    print("cmd:", " ".join(cmd))
    if args.dry_run:
        return 0
    return subprocess.run(cmd, cwd=str(ROOT_DIR)).returncode


if __name__ == "__main__":
    raise SystemExit(main())
