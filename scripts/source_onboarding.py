#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import copy
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import urlparse

ROOT_DIR = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
for candidate in (SCRIPT_DIR, ROOT_DIR):
    candidate_text = str(candidate)
    if candidate_text not in sys.path:
        sys.path.append(candidate_text)

from analyze_source_policies import DEFAULT_SOURCE_CONFIGS, analyze_source, load_json, save_json


DEFAULT_REPORT_JSON = ROOT_DIR / "output" / "source-onboarding-report.json"
DEFAULT_CANDIDATE_CONFIG = ROOT_DIR / "config" / "source-config.onboarding-candidates.json"

KNOWN_SELF_MEDIA_PLATFORMS = {
    "douyin.com": "dy",
    "xiaohongshu.com": "xhs",
    "weibo.com": "wb",
    "zhihu.com": "zhihu",
    "kuaishou.com": "ks",
    "bilibili.com": "bili",
}

TARGET_CONFIG_BY_SCOPE = {
    "news": ROOT_DIR / "config" / "source-config.json",
    "self_media": ROOT_DIR / "config" / "source-config.mcp-self-media.json",
    "external": ROOT_DIR / "config" / "source-config.external.json",
}


def parse_sources(raw: str) -> List[str]:
    items: List[str] = []
    for item in str(raw or "").split(","):
        value = item.strip()
        if value and value not in items:
            items.append(value)
    return items


def normalize_source_input(raw: str) -> str:
    value = str(raw or "").strip()
    if not value:
        return ""
    parsed = urlparse(value if "://" in value else f"https://{value}")
    host = (parsed.netloc or parsed.path or "").strip().lower()
    if "@" in host:
        host = host.split("@", 1)[-1]
    if ":" in host:
        host = host.split(":", 1)[0]
    host = host.strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def load_source_registry(paths: List[Path]) -> Dict[str, Dict[str, Any]]:
    registry: Dict[str, Dict[str, Any]] = {}
    for path in paths:
        payload = load_json(path)
        for source, config in payload.items():
            normalized = normalize_source_input(source)
            if not normalized or not isinstance(config, dict):
                continue
            registry[normalized] = {
                "config": copy.deepcopy(config),
                "origin": str(path.resolve()),
            }
    return registry


def infer_scope(source: str, scope_hint: str, existing: Dict[str, Any]) -> str:
    hint = str(scope_hint or "").strip().lower()
    if hint in TARGET_CONFIG_BY_SCOPE:
        return hint

    route = str(existing.get("route", "")).strip().lower()
    category = str(existing.get("category", "")).strip().lower()
    if route in {"people", "news_cn", "farmer", "sohu", "paper_people"}:
        return "news"
    if route == "l1" and category and category != "external_sites":
        return "news"
    if route == "l2" or category == "self_media":
        return "self_media"
    if category == "external_sites":
        return "external"
    if source in KNOWN_SELF_MEDIA_PLATFORMS:
        return "self_media"
    if source.endswith(".cn"):
        return "news"
    return "external"


def default_config_for_scope(source: str, scope: str) -> Dict[str, Any]:
    if scope == "self_media":
        return {
            "route": "l2",
            "category": "self_media",
            "platform": KNOWN_SELF_MEDIA_PLATFORMS.get(source, ""),
            "l2_lt": "cookie",
            "l2_headless": "false",
            "limit": 50,
            "l2_max_comments_count_singlenotes": 0,
        }

    base = {
        "route": "l1",
        "limit": 200,
        "per_site_limit": 10,
        "timeout": 30,
        "delay_ms": 900,
        "web_fetch_limit": 20,
        "max_fetch_rounds": 60,
        "max_stagnant_rounds": 2,
        "candidate_multiplier": 2,
    }
    if scope == "external":
        base["category"] = "external_sites"
        base["delay_ms"] = 1200
    else:
        base["category"] = "public_sites"
    return base


def build_candidate_config(base_config: Dict[str, Any], analysis: Dict[str, Any]) -> Dict[str, Any]:
    candidate = copy.deepcopy(base_config)
    patch = analysis.get("suggested_override_patch", {})
    if isinstance(patch, dict):
        candidate.update(copy.deepcopy(patch))
    return candidate


def build_onboarding_result(
    raw_input: str,
    scope_hint: str,
    timeout_sec: int,
    use_ai: bool,
    registry: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    source = normalize_source_input(raw_input)
    if not source:
        raise ValueError("source/url is required")

    existing_entry = registry.get(source, {})
    existing_config = copy.deepcopy(existing_entry.get("config", {})) if isinstance(existing_entry.get("config"), dict) else {}
    scope = infer_scope(source, scope_hint, existing_config)
    base_config = copy.deepcopy(existing_config) if existing_config else default_config_for_scope(source, scope)
    if not base_config.get("category"):
        base_config["category"] = "self_media" if scope == "self_media" else ("external_sites" if scope == "external" else "public_sites")
    if not base_config.get("route"):
        base_config["route"] = "l2" if scope == "self_media" else "l1"

    analysis = analyze_source(
        source=source,
        current=base_config,
        timeout_sec=max(1, int(timeout_sec)),
        use_ai=bool(use_ai),
    )
    target_config = existing_entry.get("origin") or str(TARGET_CONFIG_BY_SCOPE[scope].resolve())
    candidate_config = build_candidate_config(base_config, analysis)
    return {
        "input": raw_input,
        "source": source,
        "scope": scope,
        "targetConfigPath": target_config,
        "existing": bool(existing_config),
        "baseConfig": base_config,
        "candidateConfig": candidate_config,
        "analysis": {
            "riskLevel": analysis.get("risk_level", ""),
            "complianceStatus": analysis.get("compliance_status", ""),
            "reason": analysis.get("reason", ""),
            "notes": analysis.get("notes", []),
            "recommendedStrategy": analysis.get("recommended_strategy", {}),
            "recommendedOverrides": analysis.get("recommended_overrides", {}),
            "robots": {
                "fetchedUrl": analysis.get("robots", {}).get("fetched_url", ""),
                "statusCode": analysis.get("robots", {}).get("status_code", 0),
                "error": analysis.get("robots", {}).get("error", ""),
            },
        },
        "manualReviewRequired": bool(analysis.get("recommended_overrides", {}).get("manual_review_required", True)),
    }


def merge_candidate_configs(path: Path, items: List[Dict[str, Any]]) -> None:
    payload = load_json(path)
    if not isinstance(payload, dict):
        payload = {}
    for item in items:
        source = str(item.get("source", "")).strip().lower()
        candidate = item.get("candidateConfig", {})
        if source and isinstance(candidate, dict):
            payload[source] = candidate
    save_json(path, payload)


def build_report(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "updatedAt": datetime.now().isoformat(timespec="seconds"),
        "sourceCount": len(items),
        "sources": items,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Onboard new sources with robots analysis and AI-assisted strategy suggestions.")
    parser.add_argument("--url", action="append", default=None, help="source URL or domain; repeatable")
    parser.add_argument("--sources", default="", help="comma-separated source URLs/domains")
    parser.add_argument("--scope-hint", default="", help="optional scope hint: news|self_media|external")
    parser.add_argument("--timeout", type=int, default=20, help="robots.txt fetch timeout seconds")
    parser.add_argument("--disable-ai", action="store_true", help="skip AI secondary analysis")
    parser.add_argument("--report-json", default=str(DEFAULT_REPORT_JSON), help="onboarding report output json path")
    parser.add_argument("--candidate-config", default=str(DEFAULT_CANDIDATE_CONFIG), help="staging candidate config json path")
    parser.add_argument("--write-candidates", action="store_true", help="write candidate config entries into the staging file")
    args = parser.parse_args()

    raw_inputs: List[str] = []
    for item in args.url or []:
        if item and item not in raw_inputs:
            raw_inputs.append(item)
    for item in parse_sources(args.sources):
        if item not in raw_inputs:
            raw_inputs.append(item)
    if not raw_inputs:
        raise SystemExit("at least one --url or --sources value is required")

    registry = load_source_registry(DEFAULT_SOURCE_CONFIGS)
    results: List[Dict[str, Any]] = []
    for raw_input in raw_inputs:
        result = build_onboarding_result(
            raw_input=raw_input,
            scope_hint=args.scope_hint,
            timeout_sec=args.timeout,
            use_ai=not args.disable_ai,
            registry=registry,
        )
        results.append(result)
        print(
            f"[source-onboarding] source={result['source']} scope={result['scope']} "
            f"compliance={result['analysis']['complianceStatus']} risk={result['analysis']['riskLevel']}"
        )

    report_path = Path(args.report_json).resolve()
    save_json(report_path, build_report(results))
    print(f"[source-onboarding] report written: {report_path}")

    if args.write_candidates:
        candidate_path = Path(args.candidate_config).resolve()
        merge_candidate_configs(candidate_path, results)
        print(f"[source-onboarding] candidate config updated: {candidate_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
