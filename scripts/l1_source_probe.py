#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List


def sanitize_path_part(name: str) -> str:
    cleaned = (name or "").strip()
    for ch in ['\\', '/', ':', '*', '?', '"', '<', '>', '|']:
        cleaned = cleaned.replace(ch, "_")
    cleaned = "_".join(cleaned.split())
    return cleaned or "unknown"


def parse_l1_success_count(output: str) -> int:
    patterns = [
        r"图文抓取成功:\s*(\d+)\s*/\s*(\d+)",
        r"成功率:\s*(\d+)\s*/\s*(\d+)",
        r"(\d+)\s*/\s*(\d+)",
    ]
    for pat in patterns:
        match = re.search(pat, output, flags=re.IGNORECASE)
        if match:
            return int(match.group(1))
    return 0


def build_probe_topic(source: str, query: str) -> str:
    date_part = datetime.now().strftime("%Y-%m-%d")
    return f"{date_part}-l1-probe-{sanitize_path_part(source)}-{sanitize_path_part(query)[:24]}"


def load_articles_count(output_dir: Path, topic: str) -> int:
    topic_dir = output_dir / sanitize_path_part(topic)
    if not topic_dir.exists():
        return 0
    total = 0
    for article_json in topic_dir.rglob("article.json"):
        try:
            data = json.loads(article_json.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict):
            total += 1
    return total


def build_command(args: argparse.Namespace, topic: str, output_root: Path) -> List[str]:
    crawler_path = Path(__file__).resolve().parents[1] / "reference" / "workflow-simple" / "scripts" / "site_search_crawler.py"
    return [
        sys.executable,
        str(crawler_path),
        "--query",
        args.query,
        "--topic",
        topic,
        "--site",
        args.source,
        "--per-site-limit",
        str(args.per_site_limit),
        "--limit",
        str(args.limit),
        "--web-fetch-limit",
        str(args.web_fetch_limit),
        "--max-fetch-rounds",
        str(args.max_fetch_rounds),
        "--max-stagnant-rounds",
        str(args.max_stagnant_rounds),
        "--candidate-multiplier",
        str(args.candidate_multiplier),
        "--timeout",
        str(args.timeout),
        "--delay-ms",
        str(args.delay_ms),
        "--output-root",
        str(output_root.resolve()),
    ]


def classify_probe_result(article_count: int, min_articles: int, exit_code: int) -> Dict[str, Any]:
    passed = exit_code == 0 and article_count >= min_articles
    recommendation = "public_sites" if passed else "needs_extra_entry"
    reason = (
        f"L1 probe reached {article_count} articles, threshold is {min_articles}."
        if passed
        else f"L1 probe reached only {article_count} articles, threshold is {min_articles}, or process failed."
    )
    return {
        "passed": passed,
        "recommendation": recommendation,
        "reason": reason,
    }


def write_report(report_path: Path, report: Dict[str, Any]) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe whether a new source can stay on the shared L1 entry.")
    parser.add_argument("--source", required=True, help="source domain to test with the shared L1 script")
    parser.add_argument("--query", required=True, help="probe query")
    parser.add_argument("--topic", default="", help="optional output topic name")
    parser.add_argument("--output-root", default="", help="probe output root (default: output/_l1_probe_runs)")
    parser.add_argument("--report-dir", default="", help="report directory (default: output/_l1_probe_reports)")
    parser.add_argument("--limit", type=int, default=10, help="target article count for the probe run")
    parser.add_argument("--min-articles", type=int, default=3, help="minimum article count to treat L1 as viable")
    parser.add_argument("--per-site-limit", type=int, default=10, help="candidate URLs discovered per round")
    parser.add_argument("--web-fetch-limit", type=int, default=20, help="L1 discovery fetch limit")
    parser.add_argument("--max-fetch-rounds", type=int, default=4, help="max L1 discovery rounds during probe")
    parser.add_argument("--max-stagnant-rounds", type=int, default=2, help="consecutive empty rounds before stop")
    parser.add_argument("--candidate-multiplier", type=int, default=2, help="L1 candidate multiplier")
    parser.add_argument("--timeout", type=int, default=30, help="request timeout seconds")
    parser.add_argument("--delay-ms", type=int, default=600, help="delay between crawls in ms")
    parser.add_argument("--print-command", action="store_true", help="print the underlying L1 command")
    parser.add_argument("--dry-run", action="store_true", help="only show the command and expected paths")
    args = parser.parse_args()

    skill_root = Path(__file__).resolve().parents[1]
    output_root = Path(args.output_root) if args.output_root else (skill_root / "output" / "_l1_probe_runs")
    report_dir = Path(args.report_dir) if args.report_dir else (skill_root / "output" / "_l1_probe_reports")
    topic = args.topic or build_probe_topic(args.source, args.query)
    cmd = build_command(args, topic, output_root)

    if args.print_command or args.dry_run:
        print("cmd:", " ".join(cmd))
        print("probe_output:", str((output_root / sanitize_path_part(topic)).resolve()))
        print("report_path:", str((report_dir / f"{sanitize_path_part(args.source)}.json").resolve()))
        if args.dry_run:
            return 0

    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    combined_output = f"{res.stdout}\n{res.stderr}".strip()
    if res.stdout:
        print(res.stdout.rstrip())
    if res.stderr:
        print(res.stderr.rstrip(), file=sys.stderr)

    article_count = load_articles_count(output_root, topic)
    if article_count <= 0:
        article_count = parse_l1_success_count(combined_output)

    inferred_pages = max(1, math.ceil(max(1, args.limit) / max(1, args.per_site_limit)))
    decision = classify_probe_result(article_count, args.min_articles, res.returncode)
    report = {
        "source": args.source,
        "query": args.query,
        "topic": topic,
        "testedAt": datetime.now().isoformat(timespec="seconds"),
        "runner": "reference/workflow-simple/scripts/site_search_crawler.py",
        "parameters": {
            "limit": args.limit,
            "min_articles": args.min_articles,
            "per_site_limit": args.per_site_limit,
            "web_fetch_limit": args.web_fetch_limit,
            "max_fetch_rounds": args.max_fetch_rounds,
            "max_stagnant_rounds": args.max_stagnant_rounds,
            "candidate_multiplier": args.candidate_multiplier,
            "timeout": args.timeout,
            "delay_ms": args.delay_ms,
            "estimated_pages": inferred_pages,
        },
        "result": {
            "exit_code": res.returncode,
            "article_count": article_count,
            "passed": decision["passed"],
            "recommendation": decision["recommendation"],
            "reason": decision["reason"],
        },
        "followup": {
            "if_passed": {
                "route": "l1",
                "category": "public_sites",
            },
            "if_failed": {
                "route": "custom_entry_required",
                "category": sanitize_path_part(args.source),
            },
        },
        "command": cmd,
    }

    report_path = report_dir / f"{sanitize_path_part(args.source)}.json"
    write_report(report_path, report)

    print("")
    print(f"Probe source: {args.source}")
    print(f"Articles found: {article_count}")
    print(f"Recommendation: {decision['recommendation']}")
    print(f"Reason: {decision['reason']}")
    print(f"Report: {report_path}")
    return 0 if decision["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
