#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Route crawler tasks by source — CLI entry point.

Module split (2026-06):
  - scripts/router.py        route resolution & source classification
  - scripts/l1_builder.py     L1 / people / news_cn / farmer / sohu command builders
  - scripts/l2_builder.py     L2 command builders & config override injection
  - scripts/dedup.py          L1/L2 deduplication logic & L2 content helpers
  - scripts/l2_normalizer.py  L2 output normalization → article directories
  - scripts/pipeline.py       orchestration utilities shared by the above
"""

from __future__ import annotations

import argparse
import concurrent.futures
import math
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# ── re-exports for external callers (run_news_sources_parallel.py) ──────────
from scripts.pipeline import (
    load_params_file,
    load_source_config,
    write_topic_summary,
)
from scripts.router import (
    parse_sources,
    resolve_route,
    resolve_source_category,
)

# ── internal imports ───────────────────────────────────────────────────────
from scripts.content_tagging import (
    annotate_and_filter_crop_relevance_in_output_dir,
    annotate_and_filter_exclude_keywords_in_output_dir,
    annotate_and_filter_self_media_tags_in_output_dir,
    annotate_crop_tags_in_output_dir,
    detect_crop_targets,
)
from scripts.output_paths import (
    build_topic_source_dir_name,
    build_topic_summary_file_name,
)
from scripts.output_overview import (
    load_existing_overview,
    write_source_summary,
)
from scripts.semantic_filtering import (
    apply_semantic_filter_to_output_dir,
    build_semantic_filter_config,
)

from scripts.router import (
    UNSUPPORTED_SOURCES,
    sanitize_path_part,
    source_uses_l2,
)
from scripts.l1_builder import (
    build_farmer_command,
    build_l1_command,
    build_news_cn_command,
    build_people_command,
    build_sohu_command,
)
from scripts.l2_builder import (
    build_l2_command,
    build_l2_keyword_batches,
    build_l2_keywords_value,
    default_l2_cookie_file,
    estimate_l2_page_size,
    apply_l2_window_to_mediacrawler_config,
    apply_l2_runtime_overrides_to_mediacrawler_config,
)
from scripts.dedup import (
    count_l1_dedup_content_records,
    dedup_l2_content_only,
)
from scripts.l2_normalizer import (
    normalize_l2_output_to_article_dirs,
)
from scripts.output_paths import (
    build_classified_output_dir,
    build_l1_seen_urls_file,
    build_l2_processed_dir,
    build_l2_raw_dir,
)
from scripts.pipeline import (
    apply_params_file,
    augment_query_by_window,
    build_time_windows,
    collect_cli_dests,
    default_output_root,
    is_l2_empty_window_output,
    parse_l1_success_count,
    refresh_l2_processed_dir,
    render_window_label,
    run_and_echo,
    set_cli_arg,
    set_cli_flag,
)


# ── output post-processing thin wrappers (route-agnostic) ─────────────────


def apply_crop_tags_to_output(save_path: str, query: str, topic: str) -> None:
    files, records, tagged = annotate_crop_tags_in_output_dir(save_path, query=query, topic=topic)
    if files > 0:
        print(f"[crop tags] files={files}, records={records}, updated={tagged}")
    else:
        print("[crop tags] no json/jsonl files to process")


def apply_self_media_tag_filter_to_output(
    save_path: str,
    tag_keywords: list[str],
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
            f"[self-media tags] files={files}, records={records}, "
            f"tagged={tagged}, kept={kept}, mode={match_mode}, keep_unmatched={keep_unmatched}"
        )
    else:
        print("[self-media tags] no json/jsonl files to process")


def apply_crop_relevance_filter_to_output(
    save_path: str,
    crop_targets: list[str],
) -> None:
    files, records, tagged, kept = annotate_and_filter_crop_relevance_in_output_dir(
        save_path,
        crop_targets=crop_targets,
    )
    if files > 0:
        print(
            f"[crop relevance] files={files}, records={records}, "
            f"tagged={tagged}, kept={kept}, crop_targets={crop_targets}"
        )
    else:
        print("[crop relevance] no content/comment files to process")


def apply_exclude_keyword_filter_to_output(
    save_path: str,
    exclude_keywords: list[str],
    keep_unmatched: bool = False,
) -> None:
    files, records, tagged, kept = annotate_and_filter_exclude_keywords_in_output_dir(
        save_path,
        exclude_keywords=exclude_keywords,
        keep_unmatched=keep_unmatched,
    )
    if files > 0:
        print(
            f"[exclude keywords] files={files}, records={records}, "
            f"tagged={tagged}, kept={kept}, keep_unmatched={keep_unmatched}"
        )
    else:
        print("[exclude keywords] no json/jsonl files to process")


def apply_semantic_filter_to_output(
    save_path: str,
    topic: str,
    query: str,
    source: str,
    semantic_cfg: dict[str, Any],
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
            f"[semantic filter] files={files}, records={records}, "
            f"kept={kept}, errors={errors}, method={semantic_cfg.get('method', '')}, "
            f"model={semantic_cfg.get('model', '')}, rerank_model={semantic_cfg.get('rerankModel', '')}"
        )
    else:
        print("[semantic filter] no content/comment files to process")


# ── per-source execution (used by both serial and parallel paths) ──────────


def _execute_one_source(
    source: str,
    idx: int,
    total: int,
    args: argparse.Namespace,
    cfg: dict,
    out_root: Path,
    windows: list,
    l1_crawler: Path,
    people_crawler: Path,
    news_cn_crawler: Path,
    farmer_crawler: Path,
    sohu_crawler: Path,
    l2_project_path: str,
    semantic_filter_cfg: dict,
) -> dict[str, Any]:
    """Execute a single source across all windows and attempts.

    Returns the ``source_result`` dict.  The caller is responsible for
    updating counters and writing the topic-level summary.
    """
    override = cfg.get(source, {}) if isinstance(cfg, dict) else {}
    if not isinstance(override, dict):
        override = {}

    route, platform = resolve_route(source, override)
    category = resolve_source_category(source, route, override)
    source_output_dir = build_classified_output_dir(out_root, args.topic, category, source)
    source_result: dict[str, Any] = {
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
        if not platform:
            print(f"\n[{idx}/{total}] source={source} missing L2 platform")
            print('set source-config like {"route":"l2","platform":"wb|xhs|dy..."}')
            source_result["status"] = "failed"
            source_result["message"] = "missing L2 platform"
            source_result["exitCode"] = 2
            return source_result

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
                print(
                    f"\n[{idx}/{total}] source={source} uses cookie login but no cookie config found "
                    f"(expected default file: {default_l2_cookie_file(source)})"
                )
                source_result["status"] = "failed"
                source_result["message"] = f"missing cookie config: {default_l2_cookie_file(source)}"
                source_result["exitCode"] = 2
                return source_result

    # Build base command per route
    if route == "l2":
        cmd, l2_save_path = build_l2_command(source, platform, args, override, source_output_dir)
        cwd = l2_project_path
    elif route == "people":
        cmd = build_people_command(
            args,
            override,
            people_crawler,
            output_root=str(out_root.resolve()),
            output_subdir=str(Path(category) / sanitize_path_part(source)),
            crawl_all_pages=args.continuous,
        )
        l2_save_path = ""
        cwd = None
    elif route == "news_cn":
        cmd = build_news_cn_command(
            args,
            override,
            news_cn_crawler,
            output_root=str(out_root.resolve()),
            output_subdir=str(Path(category) / sanitize_path_part(source)),
            crawl_all_pages=args.continuous,
        )
        l2_save_path = ""
        cwd = None
    elif route == "farmer":
        cmd = build_farmer_command(
            args,
            override,
            farmer_crawler,
            output_root=str(out_root.resolve()),
            output_subdir=str(Path(category) / sanitize_path_part(source)),
            crawl_all_pages=args.continuous,
        )
        l2_save_path = ""
        cwd = None
    elif route == "sohu":
        cmd = build_sohu_command(
            args,
            override,
            sohu_crawler,
            output_root=str(out_root.resolve()),
            output_subdir=str(Path(category) / sanitize_path_part(source)),
            crawl_all_pages=args.continuous,
        )
        l2_save_path = ""
        cwd = None
    else:
        cmd = build_l1_command(
            source,
            args,
            override,
            l1_crawler,
            output_root=str(out_root.resolve()),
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
            else:
                current_keywords = l2_keyword_batches[min(keyword_batch_idx, len(l2_keyword_batches) - 1)]
                run_cmd = set_cli_arg(run_cmd, "--keywords", current_keywords)
                if current_l2_raw_path:
                    run_cmd = set_cli_arg(run_cmd, "--save_data_path", current_l2_raw_path)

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
                print(f"keyword-batch: {keyword_batch_idx + 1}/{max(1, len(l2_keyword_batches))}")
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
                    apply_crop_tags_to_output(current_l2_processed_path, query=window_query, topic=args.topic)
                    if bool(override.get("self_media_require_crop_relevance", False)):
                        crop_targets = detect_crop_targets(query=window_query, topic=args.topic)
                        if crop_targets:
                            apply_crop_relevance_filter_to_output(
                                current_l2_processed_path,
                                crop_targets=crop_targets,
                            )
                    raw_exclude_keywords = override.get("self_media_exclude_keywords", [])
                    exclude_keywords = [str(item).strip() for item in raw_exclude_keywords if str(item).strip()] if isinstance(raw_exclude_keywords, list) else []
                    if exclude_keywords:
                        apply_exclude_keyword_filter_to_output(
                            current_l2_processed_path,
                            exclude_keywords=exclude_keywords,
                            keep_unmatched=False,
                        )
                    raw_self_media_tags = override.get("self_media_tags", [])
                    self_media_tags = [str(item).strip() for item in raw_self_media_tags if str(item).strip()] if isinstance(raw_self_media_tags, list) else []
                    if self_media_tags:
                        apply_self_media_tag_filter_to_output(
                            current_l2_processed_path,
                            tag_keywords=self_media_tags,
                            match_mode=str(override.get("self_media_tag_match_mode", "any")).strip().lower() or "any",
                            keep_unmatched=bool(override.get("self_media_keep_unmatched", False)),
                        )
                    if semantic_filter_cfg.get("enabled"):
                        apply_semantic_filter_to_output(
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
                    # ── L1 post-processing pipeline ──────────────────────
                    l1_save_path = str(source_output_dir.resolve())
                    apply_crop_tags_to_output(l1_save_path, query=window_query, topic=args.topic)
                    if bool(override.get("self_media_require_crop_relevance", False)):
                        crop_targets = detect_crop_targets(query=window_query, topic=args.topic)
                        if crop_targets:
                            apply_crop_relevance_filter_to_output(
                                l1_save_path,
                                crop_targets=crop_targets,
                            )
                    raw_exclude_keywords = override.get("self_media_exclude_keywords", [])
                    exclude_keywords = [str(item).strip() for item in raw_exclude_keywords if str(item).strip()] if isinstance(raw_exclude_keywords, list) else []
                    if exclude_keywords:
                        apply_exclude_keyword_filter_to_output(
                            l1_save_path,
                            exclude_keywords=exclude_keywords,
                            keep_unmatched=False,
                        )
                    if semantic_filter_cfg.get("enabled"):
                        apply_semantic_filter_to_output(
                            l1_save_path,
                            topic=args.topic,
                            query=window_query,
                            source=source,
                            semantic_cfg=semantic_filter_cfg,
                        )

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
                    print(f"[{idx}/{total}] stop window={window_label}: reached limit, achieved={achieved}, required={required}")
                    continue

                if route in {"people", "news_cn", "farmer", "sohu"}:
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
                        source_result["message"] = f"reached continuous-max-rounds={args.continuous_max_rounds}, achieved={achieved}"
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
                        print(f"[{idx}/{total}] stop window={window_label}: reached limit, achieved={achieved}, required={required}")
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
                    print(f"[{idx}/{total}] stop window={window_label}: L1 source exhausted without new content, achieved={achieved}")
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
                    print(f"[{idx}/{total}] skip failed keyword-batch and continue: {keyword_batch_idx + 1}/{len(l2_keyword_batches)}")
                    continue

            if args.max_attempts_per_source > 0 and attempt >= args.max_attempts_per_source:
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
            print(f"[{idx}/{total}] stop source={source}: target reached after window {window_label}, achieved={source_result['achieved']}, required={required}")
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
                source_result["message"] = f"exhausted all windows without reaching limit: {final_achieved}/{required}"
            source_result["exitCode"] = 0
    else:
        source_result["status"] = "failed"
        if not source_result["message"]:
            source_result["message"] = "source failed"
        if not source_result["exitCode"]:
            source_result["exitCode"] = 3

    return source_result


def _resolve_parallel_max_workers(args: argparse.Namespace, sources: list[str], cfg: dict) -> int:
    """Pick a default max worker count based on route composition."""
    if args.max_workers is not None:
        return max(1, args.max_workers)
    has_l2 = False
    has_l1 = False
    for source in sources:
        override = cfg.get(source, {}) if isinstance(cfg, dict) else {}
        if not isinstance(override, dict):
            override = {}
        route, _ = resolve_route(source, override)
        if route == "l2":
            has_l2 = True
        else:
            has_l1 = True
    if has_l2 and not has_l1:
        return 2
    if has_l1 and not has_l2:
        return 5
    return 3


# ── main entry point ───────────────────────────────────────────────────────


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
    parser.add_argument("--parallel", action="store_true", help="run sources in parallel using ThreadPoolExecutor")
    parser.add_argument("--max-workers", type=int, default=None, help="max parallel worker threads (default: auto based on route types)")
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
    topic_source_results: list[dict[str, Any]] = []

    def record_topic_source_result(result: dict[str, Any]) -> None:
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

    # ── execute sources (serial or parallel) ────────────────────────────
    source_results: list[dict[str, Any]] = []

    if args.parallel:
        max_workers = _resolve_parallel_max_workers(args, sources, cfg)
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            print(f"[parallel] enabled: max_workers={max_workers}")
            future_map = {}
            for idx, source in enumerate(sources, start=1):
                future = executor.submit(
                    _execute_one_source,
                    source, idx, total, args, cfg, out_root, windows,
                    l1_crawler, people_crawler, news_cn_crawler,
                    farmer_crawler, sohu_crawler, l2_project_path, semantic_filter_cfg,
                )
                future_map[future] = source

            try:
                for future in concurrent.futures.as_completed(future_map):
                    source_result = future.result()
                    source_results.append(source_result)
                    route_label = source_result.get("route", "")
                    if route_label == "l2":
                        l2_count += 1
                    else:
                        l1_count += 1
                    if source_result["status"] in ("succeeded", "partial"):
                        success += 1
                    elif source_result["status"] == "failed":
                        failed += 1
                    topic_source_results.append(source_result)
                    summary_path = write_topic_summary(
                        out_root, args.topic, topic_source_results,
                        success_count=success, failed_count=failed,
                    )
                    print(
                        f"[{len(source_results)}/{total}] source={source_result['source']} "
                        f"status={source_result['status']} "
                        f"achieved={source_result['achieved']} "
                        f"exit={source_result['exitCode']}"
                    )
                    print(f"[topic] summary updated: {summary_path}")
            except KeyboardInterrupt:
                user_stopped = True
                print("\nInterrupted by user, shutting down workers...")
                executor.shutdown(wait=False, cancel_futures=True)

        source_results.sort(key=lambda r: sources.index(r["source"]) if r["source"] in sources else 9999)
        # Overwrite topic_source_results with sorted results
        topic_source_results[:] = source_results
    else:
        try:
            for idx, source in enumerate(sources, start=1):
                source_result = _execute_one_source(
                    source, idx, total, args, cfg, out_root, windows,
                    l1_crawler, people_crawler, news_cn_crawler,
                    farmer_crawler, sohu_crawler, l2_project_path, semantic_filter_cfg,
                )
                source_results.append(source_result)
                route_label = source_result.get("route", "")
                if route_label == "l2":
                    l2_count += 1
                else:
                    l1_count += 1
                if source_result["status"] in ("succeeded", "partial"):
                    success += 1
                elif source_result["status"] == "failed":
                    failed += 1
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
