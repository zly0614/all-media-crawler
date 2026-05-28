#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import concurrent.futures
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
for candidate in (SCRIPT_DIR, ROOT_DIR):
    candidate_text = str(candidate)
    if candidate_text not in sys.path:
        sys.path.append(candidate_text)

from scripts.output_overview import sanitize_path_part
from scripts.run_by_source import load_params_file, load_source_config, parse_sources, resolve_route, resolve_source_category, write_topic_summary


DEFAULT_PARAMS_FILE = ROOT_DIR / "config" / "run_news_sources_parallel.params.json"


def resolve_value(cli_value: Any, params: Dict[str, Any], key: str, default: Any) -> Any:
    if cli_value not in (None, ""):
        return cli_value
    if key in params and params[key] not in (None, ""):
        return params[key]
    return default


def build_command(resolved: Dict[str, Any], source: str) -> List[str]:
    runner_path = ROOT_DIR / "scripts" / "run_by_source.py"
    cmd = [
        sys.executable,
        str(runner_path),
        "--params-file",
        str(resolved["params_file"]),
        "--query",
        resolved["query"],
        "--topic",
        resolved["topic"],
        "--sources",
        source,
        "--output-root",
        str(resolved["output_root"]),
    ]
    if str(resolved.get("source_config", "") or "").strip():
        cmd.extend(["--source-config", str(resolved["source_config"]).strip()])
    if resolved.get("continue_on_error", True):
        cmd.append("--continue-on-error")
    if resolved.get("dry_run"):
        cmd.append("--dry-run")
    return cmd


def source_output_dir(output_root: Path, topic: str, category: str, source: str) -> Path:
    return output_root / sanitize_path_part(topic) / sanitize_path_part(category) / sanitize_path_part(source)


def load_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def run_single_source(
    resolved: Dict[str, Any],
    source: str,
    override: Dict[str, Any],
    log_dir: Path,
) -> Dict[str, Any]:
    route, platform = resolve_route(source, override)
    category = resolve_source_category(source, route, override)
    output_path = source_output_dir(Path(resolved["output_root"]), resolved["topic"], category, source)
    stdout_path = log_dir / f"{sanitize_path_part(source)}.out.log"
    stderr_path = log_dir / f"{sanitize_path_part(source)}.err.log"
    cmd = build_command(resolved, source)

    result: Dict[str, Any] = {
        "source": source,
        "category": category,
        "route": route,
        "platform": platform,
        "outputPath": str(output_path.resolve()),
        "status": "pending",
        "required": int(resolved.get("required_per_source", 0) or 0),
        "achieved": 0,
        "attempts": 1,
        "windows": [],
        "message": "",
        "exitCode": 0,
        "summaryPath": "",
        "stdoutLogPath": str(stdout_path.resolve()),
        "stderrLogPath": str(stderr_path.resolve()),
        "cmd": " ".join(cmd),
    }

    if resolved.get("dry_run"):
        stdout_path.write_text("\n".join(cmd) + "\n", encoding="utf-8")
        stderr_path.write_text("", encoding="utf-8")
        result["status"] = "dry-run"
        result["message"] = "command printed only"
        return result

    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    stdout_path.write_text(proc.stdout or "", encoding="utf-8")
    stderr_path.write_text(proc.stderr or "", encoding="utf-8")

    summary_path = output_path / "summary.json"
    source_summary = load_json(summary_path)
    article_count = int(source_summary.get("articleCount", 0) or 0)
    result["achieved"] = article_count
    result["summaryPath"] = str(summary_path.resolve()) if summary_path.exists() else ""
    result["exitCode"] = int(proc.returncode or 0)
    if proc.returncode == 0:
        result["status"] = "succeeded"
        result["message"] = f"source finished: articleCount={article_count}"
    elif article_count > 0:
        result["status"] = "partial"
        result["message"] = f"source partial: exit={proc.returncode}, articleCount={article_count}"
    else:
        result["status"] = "failed"
        result["message"] = f"source failed: exit={proc.returncode}"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Run news/public-site sources in parallel, one subprocess per source.")
    parser.add_argument("--params-file", default=str(DEFAULT_PARAMS_FILE), help="base run_by_source params JSON")
    parser.add_argument("--query", default="", help="search query")
    parser.add_argument("--topic", default="", help="topic name, default=query")
    parser.add_argument("--sources", default="", help="comma-separated sources")
    parser.add_argument("--output-root", default="", help="optional override output root")
    parser.add_argument("--source-config", default="", help="optional override source config")
    parser.add_argument("--max-workers", type=int, default=None, help="parallel source workers")
    parser.add_argument("--continue-on-error", action="store_true", default=None, help="continue remaining sources if one source fails")
    parser.add_argument("--dry-run", action="store_true", help="print commands only")
    args = parser.parse_args()

    params = load_params_file(args.params_file)
    resolved = {
        "params_file": Path(args.params_file).resolve(),
        "query": resolve_value(args.query, params, "query", ""),
        "topic": resolve_value(args.topic, params, "topic", ""),
        "sources": resolve_value(args.sources, params, "sources", ""),
        "output_root": str(Path(resolve_value(args.output_root, params, "output_root", "output")).resolve()),
        "source_config": resolve_value(args.source_config, params, "source_config", "config/source-config.json"),
        "max_workers": int(resolve_value(args.max_workers, params, "max_workers", 3)),
        "continue_on_error": bool(resolve_value(args.continue_on_error, params, "continue_on_error", True)),
        "required_per_source": int(resolve_value(None, params, "required_per_source", 0) or 0),
        "dry_run": bool(args.dry_run),
    }
    resolved["topic"] = resolved["topic"] or resolved["query"]

    if not resolved["query"]:
        print("Missing required parameter: --query or params-file.query")
        return 1
    if not resolved["sources"]:
        print("Missing required parameter: --sources or params-file.sources")
        return 1

    source_config = load_source_config(str(resolved["source_config"]))
    requested_sources = parse_sources(str(resolved["sources"]))
    news_sources: List[str] = []
    skipped_sources: List[str] = []
    for source in requested_sources:
        override = source_config.get(source, {}) if isinstance(source_config, dict) else {}
        if not isinstance(override, dict):
            override = {}
        route, _ = resolve_route(source, override)
        if route == "l2":
            skipped_sources.append(source)
            continue
        news_sources.append(source)

    if not news_sources:
        print("No news/L1 sources to run.")
        return 1

    output_root = Path(resolved["output_root"])
    log_dir = output_root / sanitize_path_part(resolved["topic"]) / "_parallel_logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    print(f"topic={resolved['topic']}")
    print(f"sourceCount={len(news_sources)} maxWorkers={max(1, resolved['max_workers'])}")
    if skipped_sources:
        print(f"skippedNonNewsSources={','.join(skipped_sources)}")

    source_results: List[Dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, resolved["max_workers"])) as executor:
        future_map = {}
        for source in news_sources:
            override = source_config.get(source, {}) if isinstance(source_config, dict) else {}
            if not isinstance(override, dict):
                override = {}
            future = executor.submit(run_single_source, resolved, source, override, log_dir)
            future_map[future] = source

        for idx, future in enumerate(concurrent.futures.as_completed(future_map), start=1):
            source = future_map[future]
            try:
                result = future.result()
            except Exception as exc:
                result = {
                    "source": source,
                    "category": "",
                    "route": "",
                    "platform": "",
                    "outputPath": "",
                    "status": "failed",
                    "required": int(resolved.get("required_per_source", 0) or 0),
                    "achieved": 0,
                    "attempts": 1,
                    "windows": [],
                    "message": f"worker exception: {exc}",
                    "exitCode": 1,
                    "summaryPath": "",
                    "stdoutLogPath": "",
                    "stderrLogPath": "",
                    "cmd": "",
                }
            source_results.append(result)
            print(
                f"[{idx}/{len(news_sources)}] source={result['source']} status={result['status']} "
                f"achieved={result['achieved']} exit={result['exitCode']}"
            )
            print(f"stdout: {result.get('stdoutLogPath', '')}")
            print(f"stderr: {result.get('stderrLogPath', '')}")

    source_results.sort(key=lambda item: requested_sources.index(item["source"]) if item["source"] in requested_sources else 10**9)
    success_count = sum(1 for item in source_results if item.get("status") == "succeeded")
    failed_count = sum(1 for item in source_results if item.get("status") == "failed")
    summary_path = write_topic_summary(
        Path(resolved["output_root"]),
        resolved["topic"],
        source_results,
        success_count=success_count,
        failed_count=failed_count,
    )

    print("\nAll sources finished")
    print(f"Total sources: {len(news_sources)}")
    print(f"Succeeded: {success_count}")
    print(f"Failed: {failed_count}")
    print(f"Partial: {sum(1 for item in source_results if item.get('status') == 'partial')}")
    print(f"topic summary: {summary_path}")
    return 0 if failed_count == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
