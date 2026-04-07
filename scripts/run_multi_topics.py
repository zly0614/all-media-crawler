#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path
from typing import List


def parse_topics(raw: str) -> List[str]:
    topics: List[str] = []
    for item in (raw or "").split(","):
        value = item.strip()
        if value and value not in topics:
            topics.append(value)
    return topics


def load_topics_file(path: str) -> List[str]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"topics file does not exist: {path}")
    topics: List[str] = []
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        value = line.strip().lstrip("\ufeff")
        if not value or value.startswith("#"):
            continue
        if value not in topics:
            topics.append(value)
    return topics


def build_command(args: argparse.Namespace, topic: str, runner_path: Path) -> List[str]:
    cmd = [
        sys.executable,
        str(runner_path),
        "--params-file",
        args.params_file,
        "--query",
        topic,
        "--topic",
        topic,
    ]
    if args.sources:
        cmd.extend(["--sources", args.sources])
    if args.output_root:
        cmd.extend(["--output-root", args.output_root])
    if args.source_config:
        cmd.extend(["--source-config", args.source_config])
    if args.continue_on_error:
        cmd.append("--continue-on-error")
    if args.dry_run:
        cmd.append("--dry-run")
    return cmd


def main() -> int:
    parser = argparse.ArgumentParser(description="Run crawler for multiple topics")
    parser.add_argument("--params-file", required=True, help="base run_by_source params JSON")
    parser.add_argument("--topics", default="", help="comma-separated topics")
    parser.add_argument("--topics-file", default="", help="topic list file, one topic per line")
    parser.add_argument("--sources", default="", help="optional override sources")
    parser.add_argument("--output-root", default="", help="optional override output root")
    parser.add_argument("--source-config", default="", help="optional override source config")
    parser.add_argument("--sleep-sec", type=int, default=1, help="sleep between topics")
    parser.add_argument("--continue-on-error", action="store_true", help="continue remaining topics if one topic fails")
    parser.add_argument("--dry-run", action="store_true", help="print commands only")
    args = parser.parse_args()

    topics = parse_topics(args.topics)
    if args.topics_file:
        for topic in load_topics_file(args.topics_file):
            if topic not in topics:
                topics.append(topic)

    if not topics:
        print("Missing required parameter: --topics or --topics-file")
        return 1

    runner_path = Path(__file__).resolve().parent / "run_by_source.py"
    total = len(topics)
    failures = 0

    for idx, topic in enumerate(topics, start=1):
        cmd = build_command(args, topic, runner_path)
        print(f"\n[{idx}/{total}] topic={topic}")
        print("cmd:", " ".join(cmd))

        if args.dry_run:
            continue

        result = subprocess.run(cmd)
        if result.returncode != 0:
            failures += 1
            print(f"[{idx}/{total}] topic failed: {topic}, exit={result.returncode}")
            if not args.continue_on_error:
                return result.returncode

        if idx < total and args.sleep_sec > 0:
            time.sleep(args.sleep_sec)

    print("\nAll topics finished")
    print(f"Total topics: {total}")
    print(f"Failed topics: {failures}")
    print(f"Succeeded topics: {total - failures}")
    return 0 if failures == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
