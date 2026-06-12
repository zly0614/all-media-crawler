#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Thin wrapper around ``run_by_source.py --parallel``.

Keeps backward-compatible CLI interface.  L2/self-media sources are
silently skipped (same as before — this runner is for news sources only).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
for candidate in (SCRIPT_DIR, ROOT_DIR):
    candidate_text = str(candidate)
    if candidate_text not in sys.path:
        sys.path.insert(0, candidate_text)

from scripts.run_by_source import load_params_file, load_source_config, parse_sources, resolve_route


DEFAULT_PARAMS_FILE = ROOT_DIR / "config" / "run_news_sources_parallel.params.json"


def resolve_value(cli_value, params, key, default):
    if cli_value not in (None, ""):
        return cli_value
    return params.get(key, default)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run news/public-site sources in parallel (delegates to run_by_source.py --parallel)."
    )
    parser.add_argument("--params-file", default=str(DEFAULT_PARAMS_FILE))
    parser.add_argument("--query", default="")
    parser.add_argument("--topic", default="")
    parser.add_argument("--sources", default="")
    parser.add_argument("--output-root", default="")
    parser.add_argument("--source-config", default="")
    parser.add_argument("--max-workers", type=int, default=None)
    parser.add_argument("--continue-on-error", action="store_true", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    params = load_params_file(args.params_file)
    query = resolve_value(args.query, params, "query", "")
    topic = resolve_value(args.topic, params, "topic", query) or query
    raw_sources = resolve_value(args.sources, params, "sources", "")

    if not query:
        print("Missing required parameter: --query or params-file.query")
        return 1
    if not raw_sources:
        print("Missing required parameter: --sources or params-file.sources")
        return 1

    # ── Filter out L2 sources (backward compat) ──────────────────────────
    source_config = load_source_config(str(
        resolve_value(args.source_config, params, "source_config", "config/source-config.json")
    ))
    all_sources = parse_sources(raw_sources)
    news_sources: list[str] = []
    for source in all_sources:
        override = source_config.get(source, {}) if isinstance(source_config, dict) else {}
        if not isinstance(override, dict):
            override = {}
        route, _ = resolve_route(source, override)
        if route == "l2":
            continue
        news_sources.append(source)

    if not news_sources:
        print("No news/L1 sources to run.")
        return 1

    skipped = len(all_sources) - len(news_sources)
    if skipped:
        print(f"Skipping {skipped} L2/self-media source(s) — this runner is news-only.")

    # ── Build and run run_by_source.py --parallel ────────────────────────
    runner = ROOT_DIR / "scripts" / "run_by_source.py"
    cmd = [
        sys.executable, str(runner),
        "--query", query,
        "--topic", topic,
        "--sources", ",".join(news_sources),
        "--parallel",
    ]

    output_root = resolve_value(args.output_root, params, "output_root", "")
    if output_root:
        cmd.extend(["--output-root", str(output_root)])

    sc = resolve_value(args.source_config, params, "source_config", "")
    if sc:
        cmd.extend(["--source-config", str(sc)])

    mw = args.max_workers if args.max_workers is not None else params.get("max_workers")
    if mw:
        cmd.extend(["--max-workers", str(mw)])

    coe = args.continue_on_error if args.continue_on_error is not None else params.get("continue_on_error", True)
    if coe:
        cmd.append("--continue-on-error")

    if args.dry_run:
        cmd.append("--dry-run")
        print("Dry-run command:")
        print(" ".join(cmd))
        return 0

    result = subprocess.run(cmd)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
