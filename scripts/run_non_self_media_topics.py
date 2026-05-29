#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List


ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_PARAMS_FILE = ROOT_DIR / "config" / "run_non_self_media_topics.params.json"
DEFAULT_TOPICS_FILE = ROOT_DIR / "config" / "topics.txt"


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
        return []
    topics: List[str] = []
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        value = line.strip().lstrip("\ufeff")
        if not value or value.startswith("#"):
            continue
        if value not in topics:
            topics.append(value)
    return topics


def load_params_file(path: str) -> Dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"params file does not exist: {path}")
    payload = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"params file must be a JSON object: {path}")
    return payload


def resolve_value(cli_value: Any, params: Dict[str, Any], key: str, default: Any) -> Any:
    if cli_value not in (None, ""):
        return cli_value
    if key in params and params[key] not in (None, ""):
        return params[key]
    return default


def resolve_topics_file(cli_value: str, params: Dict[str, Any], default: Path) -> str:
    if cli_value not in (None, ""):
        return cli_value
    if default and Path(default).exists():
        return str(default)
    if "topics_file" in params and params["topics_file"] not in (None, ""):
        return str(params["topics_file"])
    return str(default)


def sanitize_path_part(name: str) -> str:
    cleaned = (name or "").strip()
    for ch in ['\\', '/', ':', '*', '?', '"', '<', '>', '|']:
        cleaned = cleaned.replace(ch, "_")
    cleaned = "_".join(cleaned.split())
    return cleaned or "unknown"


def topic_summary_path(root: Path, topic: str) -> Path:
    return root / f"{sanitize_path_part(topic)}-topic-summary.json"


def scan_topic_results_from_output(output_root: str) -> List[Dict[str, Any]]:
    if not output_root:
        return []
    root = Path(output_root)
    if not root.exists():
        return []

    topic_results: List[Dict[str, Any]] = []
    for summary_path in sorted(root.glob("*-topic-summary.json"), key=lambda p: p.name):
        child = root
        try:
            payload = json.loads(summary_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(payload, dict):
            continue
        succeeded = int(payload.get("succeeded", 0) or 0)
        failed = int(payload.get("failed", 0) or 0)
        status = "failed"
        if succeeded > 0 and failed == 0:
            status = "succeeded"
        elif succeeded > 0:
            status = "partial"
        topic_results.append(
            {
                "topic": str(payload.get("topic", child.name)).strip() or child.name,
                "status": status,
                "exitCode": 0 if status != "failed" else 2,
                "topicPath": str(child.resolve()),
                "topicSummaryPath": str(summary_path.resolve()),
                "message": f"directory summary: succeeded={succeeded}, failed={failed}",
                "sourceCount": int(payload.get("sourceCount", 0) or 0),
                "succeededSources": succeeded,
                "failedSources": failed,
            }
        )
    return topic_results


def write_multi_topics_summary(output_root: str, topic_results: List[Dict[str, Any]] | None = None) -> Path | None:
    if not output_root:
        return None
    root = Path(output_root)
    root.mkdir(parents=True, exist_ok=True)
    summary_path = root / "multi-topics-summary.json"
    scanned_results = scan_topic_results_from_output(output_root)
    effective_results = scanned_results or list(topic_results or [])
    summary = {
        "updatedAt": datetime.now().isoformat(timespec="seconds"),
        "topicCount": len(effective_results),
        "failedTopics": sum(1 for item in effective_results if item.get("status") == "failed"),
        "succeededTopics": sum(1 for item in effective_results if item.get("status") == "succeeded"),
        "partialTopics": sum(1 for item in effective_results if item.get("status") == "partial"),
        "topics": effective_results,
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary_path


def build_command(resolved: Dict[str, Any], topic: str) -> List[str]:
    runner_path = ROOT_DIR / "scripts" / "run_by_source.py"
    cmd = [
        sys.executable,
        str(runner_path),
        "--params-file",
        str(resolved["params_file"]),
        "--query",
        topic,
        "--topic",
        topic,
        "--output-root",
        str(resolved["output_root"]),
    ]
    if resolved.get("continue_on_error", True):
        cmd.append("--continue-on-error")
    if str(resolved.get("sources", "") or "").strip():
        cmd.extend(["--sources", str(resolved["sources"]).strip()])
    if str(resolved.get("source_config", "") or "").strip():
        cmd.extend(["--source-config", str(resolved["source_config"]).strip()])
    if resolved.get("dry_run"):
        cmd.append("--dry-run")
    return cmd


def main() -> int:
    parser = argparse.ArgumentParser(description="Run non-self-media crawler for multiple topics.")
    parser.add_argument("--params-file", default=str(DEFAULT_PARAMS_FILE), help="base run_by_source params JSON")
    parser.add_argument("--topics", default="", help="comma-separated topics")
    parser.add_argument("--topics-file", default="", help="topic list file, one topic per line")
    parser.add_argument("--sources", default="", help="optional override sources")
    parser.add_argument("--output-root", default="", help="optional override output root")
    parser.add_argument("--source-config", default="", help="optional override source config")
    parser.add_argument("--sleep-sec", type=int, default=None, help="sleep between topics")
    parser.add_argument("--continue-on-error", action="store_true", default=None, help="continue remaining topics if one topic fails")
    parser.add_argument("--dry-run", action="store_true", help="print commands only")
    parser.add_argument(
        "--rebuild-summary-only",
        action="store_true",
        help="only rebuild multi-topics summary from existing output directories",
    )
    args = parser.parse_args()

    params = load_params_file(args.params_file)
    resolved = {
        "params_file": Path(args.params_file).resolve(),
        "topics_file": resolve_topics_file(args.topics_file, params, DEFAULT_TOPICS_FILE),
        "sources": resolve_value(args.sources, params, "sources", ""),
        "output_root": resolve_value(args.output_root, params, "output_root", "output"),
        "source_config": resolve_value(args.source_config, params, "source_config", "config/source-config.json"),
        "continue_on_error": bool(resolve_value(args.continue_on_error, params, "continue_on_error", True)),
        "sleep_sec": int(resolve_value(args.sleep_sec, params, "sleep_sec", 1)),
        "dry_run": bool(args.dry_run),
    }

    if args.rebuild_summary_only:
        summary_path = write_multi_topics_summary(str(resolved["output_root"]), [])
        if summary_path:
            print(f"[topics] summary rebuilt: {summary_path}")
            return 0
        print("Missing output root, cannot rebuild summary.")
        return 1

    topics = parse_topics(args.topics)
    for topic in load_topics_file(str(resolved["topics_file"])):
        if topic not in topics:
            topics.append(topic)

    if not topics:
        summary_path = write_multi_topics_summary(str(resolved["output_root"]), [])
        if summary_path:
            print(f"[topics] no topics provided, summary rebuilt: {summary_path}")
            return 0
        print("Missing required parameter: --topics/--topics-file or a valid params topics_file")
        return 1

    total = len(topics)
    failures = 0
    topic_results: List[Dict[str, Any]] = []

    for idx, topic in enumerate(topics, start=1):
        cmd = build_command(resolved, topic)
        print(f"\n[{idx}/{total}] topic={topic}")
        print("cmd:", " ".join(cmd))
        topic_result: Dict[str, Any] = {
            "topic": topic,
            "status": "pending",
            "exitCode": 0,
            "topicPath": str(Path(resolved["output_root"]).resolve()),
            "topicSummaryPath": str(topic_summary_path(Path(resolved["output_root"]), topic).resolve()),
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
        summary_path = write_multi_topics_summary(str(resolved["output_root"]), topic_results)
        if summary_path:
            print(f"[topics] summary updated: {summary_path}")

        if idx < total and resolved["sleep_sec"] > 0:
            time.sleep(resolved["sleep_sec"])

    print("\nAll topics finished")
    print(f"Total topics: {total}")
    print(f"Failed topics: {failures}")
    print(f"Succeeded topics: {total - failures}")
    write_multi_topics_summary(str(resolved["output_root"]), topic_results)
    return 0 if failures == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
