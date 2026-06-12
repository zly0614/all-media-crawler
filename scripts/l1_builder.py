"""L1 / people / news_cn / farmer / sohu command builders."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any


def build_l1_command(
    source: str,
    args: argparse.Namespace,
    override: dict[str, Any],
    crawler_path: Path,
    output_root: str = "",
    output_subdir: str = "",
    seen_urls_file: str = "",
) -> list[str]:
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


def build_people_command(
    args: argparse.Namespace,
    override: dict[str, Any],
    crawler_path: Path,
    output_root: str = "",
    output_subdir: str = "",
    crawl_all_pages: bool = False,
) -> list[str]:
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
    override: dict[str, Any],
    crawler_path: Path,
    output_root: str = "",
    output_subdir: str = "",
    crawl_all_pages: bool = False,
) -> list[str]:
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


def build_farmer_command(
    args: argparse.Namespace,
    override: dict[str, Any],
    crawler_path: Path,
    output_root: str = "",
    output_subdir: str = "",
    crawl_all_pages: bool = False,
) -> list[str]:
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
    override: dict[str, Any],
    crawler_path: Path,
    output_root: str = "",
    output_subdir: str = "",
    crawl_all_pages: bool = False,
) -> list[str]:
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
