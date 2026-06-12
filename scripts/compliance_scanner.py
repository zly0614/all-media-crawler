#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Compliance scanner — fetch and analyze legal documents for each source.

Scans: robots.txt, Terms of Service, Privacy Policy, Copyright notice, Legal notice.
Outputs a compliance registry to output/_compliance/registry.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.router import sanitize_path_part


DEFAULT_SOURCE_CONFIGS = [
    ROOT_DIR / "config" / "source-config.json",
    ROOT_DIR / "config" / "source-config.external.json",
]
DEFAULT_COMPLIANCE_TARGETS = ROOT_DIR / "config" / "compliance_targets.json"
DEFAULT_OUTPUT_DIR = ROOT_DIR / "output" / "_compliance"

COMMON_PATHS = {
    "termsOfService": ["/tos", "/terms", "/terms-of-service", "/user-agreement", "/useragreement", "/protocol", "/licence"],
    "privacyPolicy": ["/privacy", "/privacy-policy", "/privacy.html", "/policy/privacy"],
    "copyrightNotice": ["/copyright", "/copyright.html"],
    "legalNotice": ["/legal", "/disclaimer", "/legal-notice", "/legal.html"],
}

RISK_KEYWORDS = {
    "prohibitsCrawling": [
        "禁止爬取", "禁止抓取", "禁止采集", "禁止机器人", "禁止自动化",
        "do not crawl", "do not scrape", "no scraping", "no crawling",
        "prohibited from", "not permitted to",
    ],
    "prohibitsAutomation": [
        "禁止自动化", "禁止自动访问", "禁止程序", "禁止脚本",
        "automated access prohibited", "no automated", "no bot",
    ],
    "requiresAttribution": [
        "注明来源", "署名", "注明出处", "转载必须", "转载须", "转载需",
        "attribution", "credit", "acknowledge", "cite the source",
    ],
    "restrictsCommercialUse": [
        "禁止商业", "不得用于商业", "非商业用途", "非商业目的",
        "non-commercial", "commercial use prohibited",
    ],
    "restrictsRedistribution": [
        "禁止转载", "不得转载", "未经许可不得", "禁止复制", "禁止分发",
        "禁止再分发", "all rights reserved",
        "may not be reproduced", "no redistribution",
    ],
}


@dataclass
class DocumentFetchResult:
    url: str = ""
    status: int = 0
    exists: bool = False
    error: str = ""
    content: str = ""
    summary: str = ""


@dataclass
class SourceCompliance:
    source: str
    lastChecked: str = ""
    overallRisk: str = "unknown"
    documents: dict[str, DocumentFetchResult] = field(default_factory=dict)
    usagePolicy: dict[str, Any] = field(default_factory=dict)
    reviewHistory: list[dict[str, Any]] = field(default_factory=list)


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_source_map(paths: list[Path]) -> dict[str, dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for path in paths:
        cfg = load_json(path)
        for source, override in cfg.items():
            if not isinstance(override, dict):
                continue
            normalized = str(source or "").strip().lower()
            if not normalized:
                continue
            merged.setdefault(normalized, {}).update(override)
    return merged


def fetch_url(url: str, timeout_sec: int = 20) -> DocumentFetchResult:
    result = DocumentFetchResult(url=url)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; all-media-crawler-compliance/1.0)",
            "Accept": "text/html,text/plain,text/*;q=0.9,*/*;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            charset = resp.headers.get_content_charset() or "utf-8"
            body = resp.read().decode(charset, errors="replace")
            result.status = int(getattr(resp, "status", 200) or 200)
            result.exists = 200 <= result.status < 400
            result.content = body
            return result
    except urllib.error.HTTPError as exc:
        result.status = exc.code
        result.exists = False
        result.error = f"HTTP {exc.code}"
        if exc.code == 404:
            result.error = "not found"
        return result
    except urllib.error.URLError as exc:
        result.status = 0
        result.exists = False
        result.error = str(exc.reason) if hasattr(exc, "reason") else "connection failed"
        return result
    except Exception as exc:
        result.status = 0
        result.exists = False
        result.error = str(exc)[:200]
        return result


def analyze_text_for_risk(text: str) -> dict[str, bool]:
    findings: dict[str, bool] = {}
    if not text:
        return findings
    lower_text = text.lower()

    for category, keywords in RISK_KEYWORDS.items():
        found = any(kw.lower() in lower_text for kw in keywords)
        if found:
            findings[category] = True

    return findings


def summarize_html_text(html: str, max_len: int = 500) -> str:
    text = html or ""
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<script[^>]*>.*?</script>", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = text[:max_len]
    return text


def classify_document(summary: str, findings: dict[str, bool]) -> str:
    if not summary:
        return "无法获取内容"
    if findings.get("prohibitsCrawling") or findings.get("prohibitsAutomation"):
        return "明确禁止自动化数据采集"
    if findings.get("restrictsRedistribution"):
        return "限制再分发，可能需要授权"
    if findings.get("restrictsCommercialUse"):
        return "禁止商业用途，内部分析可能受限"
    if findings.get("requiresAttribution"):
        return "允许采集但需注明来源"
    return "未发现明确限制"


def scan_document_group(source: str, doc_type: str, known_urls: list[str], timeout_sec: int) -> DocumentFetchResult:
    base_source = source.split(".")[0] if "." in source else source

    candidates: list[str] = list(known_urls)
    if not candidates:
        for scheme in ("https", "http"):
            for path in COMMON_PATHS.get(doc_type, []):
                candidates.append(f"{scheme}://{source}{path}")

    for url in candidates:
        result = fetch_url(url, timeout_sec=timeout_sec)
        if result.exists and result.content:
            result.summary = summarize_html_text(result.content)
            return result
        if result.error and "not found" not in result.error and "connection" not in result.error:
            pass

    return DocumentFetchResult(
        url=candidates[0] if candidates else "",
        status=0,
        exists=False,
        error="no accessible URL found",
    )


def assess_overall_risk(
    robots: dict[str, Any],
    doc_findings: dict[str, dict[str, bool]],
) -> tuple[str, str]:
    if robots.get("crawlAllowed") is False:
        return "blocked", "robots.txt 明确禁止爬取"

    for doc_type, findings in doc_findings.items():
        if findings.get("prohibitsCrawling") or findings.get("prohibitsAutomation"):
            return "high", f"{doc_type} 明确禁止自动化数据采集"
        if findings.get("restrictsRedistribution"):
            return "medium", f"{doc_type} 限制内容再分发"

    if robots.get("disallowCount", 0) > 0:
        return "medium", "robots.txt 部分路径受限"

    return "low", "各文档未发现明显限制"


def scan_source(
    source: str,
    targets: dict[str, Any],
    timeout_sec: int,
) -> SourceCompliance:
    compliance = SourceCompliance(source=source, lastChecked=datetime.now().isoformat(timespec="seconds"))

    # ── 1. robots.txt ──────────────────────────────────────────────────
    robots_result = fetch_url(f"https://{source}/robots.txt", timeout_sec)
    if not robots_result.exists:
        robots_result = fetch_url(f"http://{source}/robots.txt", timeout_sec)
    robots_findings: dict[str, bool] = {}
    robots_disallow_count = 0
    robots_crawl_allowed: bool | None = None
    if robots_result.exists and robots_result.content:
        robots_findings = analyze_text_for_risk(robots_result.content)
        robots_result.summary = summarize_html_text(robots_result.content)
        disallow_matches = re.findall(r"^disallow:\s*(.+)$", robots_result.content, re.IGNORECASE | re.MULTILINE)
        robots_disallow_count = len([d.strip() for d in disallow_matches if d.strip()])
        robots_crawl_allowed = not any("/" == d.strip() for d in disallow_matches)
    compliance.documents["robotsTxt"] = robots_result

    # ── 2-5. Legal documents ───────────────────────────────────────────
    source_targets = targets.get(source, {}) if isinstance(targets, dict) else {}
    doc_types = ["termsOfService", "privacyPolicy", "copyrightNotice", "legalNotice"]
    doc_findings: dict[str, dict[str, bool]] = {}

    for doc_type in doc_types:
        known_urls = source_targets.get(doc_type, []) if isinstance(source_targets, dict) else []
        result = scan_document_group(source, doc_type, known_urls, timeout_sec)
        compliance.documents[doc_type] = result
        if result.exists and result.content:
            doc_findings[doc_type] = analyze_text_for_risk(result.content)

    # ── Risk assessment ────────────────────────────────────────────────
    risk_level, risk_reason = assess_overall_risk(
        {"crawlAllowed": robots_crawl_allowed, "disallowCount": robots_disallow_count},
        doc_findings,
    )
    compliance.overallRisk = risk_level

    # ── Usage policy ───────────────────────────────────────────────────
    prohibits_crawl = any(
        f.get("prohibitsCrawling") or f.get("prohibitsAutomation")
        for f in doc_findings.values()
    )
    requires_attribution = any(
        f.get("requiresAttribution")
        for f in doc_findings.values()
    )
    restricts_commercial = any(
        f.get("restrictsCommercialUse")
        for f in doc_findings.values()
    )
    restricts_redistribute = any(
        f.get("restrictsRedistribution")
        for f in doc_findings.values()
    )

    compliance.usagePolicy = {
        "canCrawl": not prohibits_crawl and robots_crawl_allowed is not False,
        "canStore": not prohibits_crawl,
        "canRepublish": not restricts_redistribute,
        "mustAttribute": requires_attribution,
        "maxStorageDays": None,
        "jurisdiction": "China",
        "notes": risk_reason,
    }

    compliance.reviewHistory = [
        {"date": datetime.now().strftime("%Y-%m-%d"), "action": "initial_scan", "reviewer": "auto"}
    ]

    return compliance


def source_label(source: str, registry: dict[str, Any]) -> str:
    risk = "unknown"
    entry = registry.get("sources", {}).get(source, {}) if isinstance(registry, dict) else {}
    if isinstance(entry, dict):
        risk = entry.get("overallRisk", "unknown")
    markers = {"low": "✓", "medium": "~", "high": "!", "blocked": "✗"}
    return f"[{markers.get(risk, '?')}] {source} (risk={risk})"


def main() -> int:
    parser = argparse.ArgumentParser(description="Compliance scanner for crawler sources")
    parser.add_argument("--source-config", action="append", default=None, help="source-config JSON path; repeatable")
    parser.add_argument("--sources", default="", help="comma-separated sources to scan (default: all)")
    parser.add_argument("--timeout", type=int, default=20, help="HTTP fetch timeout seconds")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="compliance output directory")
    parser.add_argument("--targets", default=str(DEFAULT_COMPLIANCE_TARGETS), help="compliance targets JSON path")
    parser.add_argument("--update-registry", action="store_true", help="update existing registry instead of overwriting")
    args = parser.parse_args()

    config_paths = [Path(item).resolve() for item in (args.source_config or [])] or DEFAULT_SOURCE_CONFIGS
    source_map = load_source_map(config_paths)
    targets = load_json(Path(args.targets))
    output_dir = Path(args.output_dir)

    requested = [item.strip().lower() for item in str(args.sources or "").split(",") if item.strip()]
    sources = requested or sorted(source_map.keys())

    registry_path = output_dir / "registry.json"
    existing_registry = load_json(registry_path) if args.update_registry else {}

    results: dict[str, Any] = {}
    for source in sources:
        print(f"\n[compliance] scanning: {source} ...")
        try:
            sc: SourceCompliance = scan_source(source, targets, timeout_sec=max(1, args.timeout))
            results[source] = asdict(sc)
            print(f"  risk={sc.overallRisk}  robots={sc.documents.get('robotsTxt', DocumentFetchResult()).status}  "
                  f"tos={'✓' if sc.documents.get('termsOfService', DocumentFetchResult()).exists else '✗'}  "
                  f"privacy={'✓' if sc.documents.get('privacyPolicy', DocumentFetchResult()).exists else '✗'}")
        except Exception as exc:
            print(f"  ERROR: {exc}")

    registry = {
        "updatedAt": datetime.now().isoformat(timespec="seconds"),
        "sourceCount": len(results),
        "sources": results,
    }

    save_json(registry_path, registry)
    print(f"\n[compliance] registry written: {registry_path}")

    # ── Summary table ──────────────────────────────────────────────────
    print("\n--- Compliance Summary ---")
    for source in sorted(results.keys()):
        entry = results[source]
        risk = entry.get("overallRisk", "unknown") if isinstance(entry, dict) else "unknown"
        print(source_label(source, {"sources": results}))
    print(f"\nTotal sources scanned: {len(results)}")

    risky = [s for s, e in results.items() if isinstance(e, dict) and e.get("overallRisk") in ("high", "blocked")]
    if risky:
        print(f"WARNING: {len(risky)} source(s) with high/blocked risk:")
        for s in risky:
            print(f"  - {s}")

    return 1 if risky else 0


if __name__ == "__main__":
    raise SystemExit(main())
