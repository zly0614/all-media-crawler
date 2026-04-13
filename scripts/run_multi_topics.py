#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import json
from datetime import datetime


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
    cmd.append("--continue-on-error")
    if args.dry_run:
        cmd.append("--dry-run")
    return cmd


def sanitize_path_part(name: str) -> str:
    cleaned = (name or "").strip()
    for ch in ['\\', '/', ':', '*', '?', '"', '<', '>', '|']:
        cleaned = cleaned.replace(ch, "_")
    cleaned = "_".join(cleaned.split())
    return cleaned or "unknown"


def write_multi_topics_summary(output_root: str, topic_results: List[Dict[str, Any]]) -> Path | None:
    if not output_root:
        return None
    root = Path(output_root)
    root.mkdir(parents=True, exist_ok=True)
    summary_path = root / "multi-topics-summary.json"
    summary = {
        "updatedAt": datetime.now().isoformat(timespec="seconds"),
        "topicCount": len(topic_results),
        "failedTopics": sum(1 for item in topic_results if item.get("status") == "failed"),
        "succeededTopics": sum(1 for item in topic_results if item.get("status") == "succeeded"),
        "topics": topic_results,
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary_path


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
    topic_results: List[Dict[str, Any]] = []

    for idx, topic in enumerate(topics, start=1):
        cmd = build_command(args, topic, runner_path)
        print(f"\n[{idx}/{total}] topic={topic}")
        print("cmd:", " ".join(cmd))
        topic_result: Dict[str, Any] = {
            "topic": topic,
            "status": "pending",
            "exitCode": 0,
            "topicPath": str((Path(args.output_root) / sanitize_path_part(topic)).resolve()) if args.output_root else "",
            "topicSummaryPath": str((Path(args.output_root) / sanitize_path_part(topic) / "topic-summary.json").resolve()) if args.output_root else "",
            "message": "",
        }

        if args.dry_run:
            topic_result["status"] = "dry-run"
            topic_result["message"] = "command printed only"
            topic_results.append(topic_result)
            continue

        result = subprocess.run(cmd)
        if result.returncode != 0:
            failures += 1
            topic_result["status"] = "failed"
            topic_result["exitCode"] = result.returncode
            topic_result["message"] = f"topic failed, exit={result.returncode}"
            print(f"[{idx}/{total}] topic failed: {topic}, exit={result.returncode}")
        else:
            topic_result["status"] = "succeeded"
            topic_result["message"] = "topic finished"
        topic_results.append(topic_result)
        summary_path = write_multi_topics_summary(args.output_root, topic_results)
        if summary_path:
            print(f"[topics] summary updated: {summary_path}")

        if idx < total and args.sleep_sec > 0:
            time.sleep(args.sleep_sec)

    print("\nAll topics finished")
    print(f"Total topics: {total}")
    print(f"Failed topics: {failures}")
    print(f"Succeeded topics: {total - failures}")
    write_multi_topics_summary(args.output_root, topic_results)
    return 0 if failures == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
