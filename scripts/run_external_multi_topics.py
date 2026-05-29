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
DEFAULT_PARAMS_FILE = ROOT_DIR / "config" / "run_external_sites.params.json"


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


def load_params_file(path: str) -> Dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"params file does not exist: {path}")
    payload = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"params file must be a JSON object: {path}")
    return payload


def resolve_value(cli_value: Any, params: Dict[str, Any], key: str, default: Any) -> Any:
    if cli_value is not None:
        return cli_value
    if key in params:
        return params[key]
    return default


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
        if not summary_path.exists():
            continue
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
    runner_path = ROOT_DIR / "scripts" / "run_external_sites.py"
    cmd = [
        sys.executable,
        str(runner_path),
        "--query",
        topic,
        "--topic",
        topic,
        "--sources",
        str(resolved["sources"]),
        "--source-config",
        str(resolved["source_config"]),
        "--output-root",
        str(resolved["output_root"]),
        "--limit",
        str(resolved["limit"]),
        "--required-per-source",
        str(resolved["required_per_source"]),
        "--per-site-limit",
        str(resolved["per_site_limit"]),
        "--l1-web-fetch-limit",
        str(resolved["l1_web_fetch_limit"]),
        "--l1-max-fetch-rounds",
        str(resolved["l1_max_fetch_rounds"]),
        "--l1-max-stagnant-rounds",
        str(resolved["l1_max_stagnant_rounds"]),
        "--l1-candidate-multiplier",
        str(resolved["l1_candidate_multiplier"]),
        "--timeout",
        str(resolved["timeout"]),
        "--delay-ms",
        str(resolved["delay_ms"]),
        "--max-attempts-per-source",
        str(resolved["max_attempts_per_source"]),
        "--retry-interval-sec",
        str(resolved["retry_interval_sec"]),
        "--window-size-days",
        str(resolved["window_size_days"]),
        "--continue-on-error",
    ]
    english_query = str(resolved.get("english_query", "") or "").strip()
    if english_query:
        cmd.extend(["--english-query", english_query])
    if str(resolved.get("window_start_date", "") or "").strip():
        cmd.extend(["--window-start-date", str(resolved["window_start_date"]).strip()])
    if str(resolved.get("window_end_date", "") or "").strip():
        cmd.extend(["--window-end-date", str(resolved["window_end_date"]).strip()])
    if resolved.get("window_recent_first"):
        cmd.append("--window-recent-first")
    if resolved.get("window_auto_backfill"):
        cmd.append("--window-auto-backfill")
        cmd.extend(["--window-lookback-days", str(resolved["window_lookback_days"])])
    if resolved.get("continuous"):
        cmd.append("--continuous")
    return cmd


def main() -> int:
    parser = argparse.ArgumentParser(description="Run external website crawler for multiple topics.")
    parser.add_argument("--params-file", default=str(DEFAULT_PARAMS_FILE), help="external crawl params JSON")
    parser.add_argument("--topics", default="", help="comma-separated topics")
    parser.add_argument("--topics-file", default=None, help="topic list file, one topic per line")
    parser.add_argument("--sources", default=None, help="comma-separated external source domains")
    parser.add_argument("--source-config", default=None, help="external source config JSON")
    parser.add_argument("--output-root", default=None, help="unified output root")
    parser.add_argument("--english-query", default=None, help="force one English query for every topic")
    parser.add_argument("--limit", type=int, default=None, help="target records per source")
    parser.add_argument("--required-per-source", type=int, default=None, help="minimum accepted records per source")
    parser.add_argument("--per-site-limit", type=int, default=None, help="candidate URLs per source per round")
    parser.add_argument("--l1-web-fetch-limit", type=int, default=None, help="L1 max candidate URLs fetched per round")
    parser.add_argument("--l1-max-fetch-rounds", type=int, default=None, help="L1 max discovery rounds per run")
    parser.add_argument("--l1-max-stagnant-rounds", type=int, default=None, help="L1 stop after consecutive no-new-URL rounds")
    parser.add_argument("--l1-candidate-multiplier", type=int, default=None, help="L1 candidate multiplier for web fetch")
    parser.add_argument("--timeout", type=int, default=None, help="request timeout seconds")
    parser.add_argument("--delay-ms", type=int, default=None, help="delay between fetches in ms")
    parser.add_argument("--max-attempts-per-source", type=int, default=None, help="hard cap attempts per source")
    parser.add_argument("--retry-interval-sec", type=int, default=None, help="retry interval between attempts")
    parser.add_argument("--window-start-date", default=None, help="time-window start date (YYYY-MM-DD)")
    parser.add_argument("--window-end-date", default=None, help="time-window end date (YYYY-MM-DD)")
    parser.add_argument("--window-size-days", type=int, default=None, help="window size in days")
    parser.add_argument("--window-recent-first", action="store_true", help="process windows from recent to older")
    parser.add_argument("--window-auto-backfill", action="store_true", help="build windows from today backward")
    parser.add_argument("--window-lookback-days", type=int, default=None, help="lookback days for auto backfill")
    parser.add_argument("--continuous", action="store_true", help="continue until target/no-growth stop")
    parser.add_argument("--sleep-sec", type=int, default=None, help="sleep between topics")
    parser.add_argument("--continue-on-error", action="store_true", help="continue remaining topics if one topic fails")
    parser.add_argument("--dry-run", action="store_true", help="print commands only")
    args = parser.parse_args()

    params = load_params_file(args.params_file)
    resolved = {
        "topics_file": resolve_value(args.topics_file, params, "topics_file", str(ROOT_DIR / "config" / "topics.txt")),
        "sources": resolve_value(args.sources, params, "sources", "brownfieldagnews.com,agriculture.com,timesofindia.indiatimes.com"),
        "source_config": resolve_value(args.source_config, params, "source_config", "config/source-config.external.json"),
        "output_root": resolve_value(args.output_root, params, "output_root", "output"),
        "english_query": resolve_value(args.english_query, params, "english_query", ""),
        "limit": int(resolve_value(args.limit, params, "limit", 200)),
        "required_per_source": int(resolve_value(args.required_per_source, params, "required_per_source", 200)),
        "per_site_limit": int(resolve_value(args.per_site_limit, params, "per_site_limit", 200)),
        "l1_web_fetch_limit": int(resolve_value(args.l1_web_fetch_limit, params, "l1_web_fetch_limit", 400)),
        "l1_max_fetch_rounds": int(resolve_value(args.l1_max_fetch_rounds, params, "l1_max_fetch_rounds", 80)),
        "l1_max_stagnant_rounds": int(resolve_value(args.l1_max_stagnant_rounds, params, "l1_max_stagnant_rounds", 4)),
        "l1_candidate_multiplier": int(resolve_value(args.l1_candidate_multiplier, params, "l1_candidate_multiplier", 3)),
        "timeout": int(resolve_value(args.timeout, params, "timeout", 60)),
        "delay_ms": int(resolve_value(args.delay_ms, params, "delay_ms", 900)),
        "max_attempts_per_source": int(resolve_value(args.max_attempts_per_source, params, "max_attempts_per_source", 10)),
        "retry_interval_sec": int(resolve_value(args.retry_interval_sec, params, "retry_interval_sec", 3)),
        "window_start_date": resolve_value(args.window_start_date, params, "window_start_date", ""),
        "window_end_date": resolve_value(args.window_end_date, params, "window_end_date", ""),
        "window_size_days": int(resolve_value(args.window_size_days, params, "window_size_days", 7)),
        "window_recent_first": bool(args.window_recent_first or params.get("window_recent_first", False)),
        "window_auto_backfill": bool(args.window_auto_backfill or params.get("window_auto_backfill", False)),
        "window_lookback_days": int(resolve_value(args.window_lookback_days, params, "window_lookback_days", 30)),
        "continuous": bool(args.continuous or params.get("continuous", False)),
        "sleep_sec": int(resolve_value(args.sleep_sec, params, "sleep_sec", 1)),
        "continue_on_error": bool(args.continue_on_error or params.get("continue_on_error", True)),
    }

    topics = parse_topics(args.topics)
    for topic in load_topics_file(str(resolved["topics_file"])):
        if topic not in topics:
            topics.append(topic)

    if not topics:
        print("Missing required topics: --topics or topics file")
        return 1

    total = len(topics)
    failures = 0
    topic_results: List[Dict[str, Any]] = []
    output_root = str(resolved["output_root"])

    for idx, topic in enumerate(topics, start=1):
        cmd = build_command(resolved, topic)
        print(f"\n[{idx}/{total}] topic={topic}")
        print("cmd:", " ".join(cmd))
        topic_result: Dict[str, Any] = {
            "topic": topic,
            "status": "pending",
            "exitCode": 0,
            "topicPath": str(Path(output_root).resolve()) if output_root else "",
            "topicSummaryPath": str(topic_summary_path(Path(output_root), topic).resolve()) if output_root else "",
            "message": "",
        }

        if args.dry_run:
            topic_result["status"] = "dry-run"
            topic_result["message"] = "command printed only"
            topic_results.append(topic_result)
            continue

        result = subprocess.run(cmd, cwd=str(ROOT_DIR))
        if result.returncode != 0:
            failures += 1
            topic_result["status"] = "failed"
            topic_result["exitCode"] = result.returncode
            topic_result["message"] = f"topic failed, exit={result.returncode}"
            print(f"[{idx}/{total}] topic failed: {topic}, exit={result.returncode}")
            if not resolved["continue_on_error"]:
                topic_results.append(topic_result)
                write_multi_topics_summary(output_root, topic_results)
                return result.returncode
        else:
            topic_result["status"] = "succeeded"
            topic_result["message"] = "topic finished"
        topic_results.append(topic_result)
        summary_path = write_multi_topics_summary(output_root, topic_results)
        if summary_path:
            print(f"[topics] summary updated: {summary_path}")

        if idx < total and resolved["sleep_sec"] > 0:
            time.sleep(resolved["sleep_sec"])

    print("\nAll topics finished")
    print(f"Total topics: {total}")
    print(f"Failed topics: {failures}")
    print(f"Succeeded topics: {total - failures}")
    write_multi_topics_summary(output_root, topic_results)
    return 0 if failures == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
