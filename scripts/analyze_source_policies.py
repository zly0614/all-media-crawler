#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
for candidate in (SCRIPT_DIR, ROOT_DIR):
    candidate_text = str(candidate)
    if candidate_text not in sys.path:
        sys.path.append(candidate_text)

from semantic_filtering import build_semantic_filter_config


DEFAULT_SOURCE_CONFIGS = [
    ROOT_DIR / "config" / "source-config.json",
    ROOT_DIR / "config" / "source-config.external.json",
    ROOT_DIR / "config" / "source-config.mcp-self-media.json",
]
DEFAULT_OUTPUT_JSON = ROOT_DIR / "output" / "source-policy-analysis.json"
DEFAULT_OUTPUT_OVERRIDES = ROOT_DIR / "config" / "source-config.policy-suggestions.json"


AI_SYSTEM_PROMPT = (
    "你是抓取合规与策略分析助手。你的任务是基于 robots.txt、当前来源配置和保守合规原则，"
    "给出抓取风险评估和策略建议。你必须优先保守，不能鼓励绕过 robots、登录限制、验证码、风控或服务条款。"
    "如果 robots 或现有信息不明确，优先建议 manual_review。只输出 JSON。"
)


AI_USER_PROMPT_TEMPLATE = """请分析下面这个信息源的抓取合规风险和策略建议。

来源域名：
{source}

当前配置：
{current_config}

robots.txt 抓取结果：
- fetched_url: {fetched_url}
- fetch_status: {fetch_status}
- error: {fetch_error}

解析摘要：
{robots_summary}

robots.txt 原文（可能截断）：
{robots_text}

规则基线建议：
{baseline}

请输出 JSON：
{{
  "risk_level": "low|medium|high|blocked|unknown",
  "compliance_status": "allowed|restricted|blocked|manual_review",
  "reason": "一句中文总结",
  "recommended_strategy": {{
    "transport": "requests|playwright|browser_session|manual_review|skip",
    "need_cookie": true,
    "need_proxy": false,
    "need_human_review": true,
    "should_fetch_comments": false,
    "recommended_delay_ms": 1500,
    "recommended_timeout_sec": 30,
    "recommended_max_pages": 5
  }},
  "recommended_overrides": {{
    "policy_status": "manual_review",
    "manual_review_required": true,
    "robots_crawl_allowed": false
  }},
  "notes": [
    "补充建议1",
    "补充建议2"
  ]
}}
"""


@dataclass
class RobotsFetchResult:
    source: str
    fetched_url: str
    status_code: int
    content: str
    error: str


def load_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def save_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_source_map(paths: List[Path]) -> Dict[str, Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}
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


def fetch_robots(source: str, timeout_sec: int) -> RobotsFetchResult:
    errors: List[str] = []
    for scheme in ("https", "http"):
        url = f"{scheme}://{source}/robots.txt"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; all-media-crawler-policy-check/1.0)",
                "Accept": "text/plain,text/*;q=0.9,*/*;q=0.8",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                charset = resp.headers.get_content_charset() or "utf-8"
                body = resp.read().decode(charset, errors="replace")
                return RobotsFetchResult(
                    source=source,
                    fetched_url=url,
                    status_code=int(getattr(resp, "status", 200) or 200),
                    content=body,
                    error="",
                )
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace") if hasattr(exc, "read") else ""
            if exc.code == 404:
                return RobotsFetchResult(
                    source=source,
                    fetched_url=url,
                    status_code=404,
                    content=body,
                    error="robots.txt not found",
                )
            errors.append(f"{url}: http {exc.code}")
        except Exception as exc:
            errors.append(f"{url}: {exc}")
    return RobotsFetchResult(
        source=source,
        fetched_url="",
        status_code=0,
        content="",
        error=" | ".join(errors) if errors else "fetch failed",
    )


def parse_robots(text: str) -> Dict[str, Any]:
    groups: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "#" in line:
            line = line.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower()
        value = value.strip()
        if key == "user-agent":
            if current is None or current.get("rules_started"):
                current = {
                    "user_agents": [],
                    "allow": [],
                    "disallow": [],
                    "crawl_delay": None,
                    "sitemaps": [],
                    "rules_started": False,
                }
                groups.append(current)
            current["user_agents"].append(value)
            continue
        if key == "sitemap":
            if not groups:
                groups.append(
                    {
                        "user_agents": [],
                        "allow": [],
                        "disallow": [],
                        "crawl_delay": None,
                        "sitemaps": [],
                        "rules_started": False,
                    }
                )
            groups[-1]["sitemaps"].append(value)
            continue
        if current is None:
            continue
        current["rules_started"] = True
        if key == "allow":
            current["allow"].append(value)
        elif key == "disallow":
            current["disallow"].append(value)
        elif key == "crawl-delay":
            try:
                current["crawl_delay"] = float(value)
            except Exception:
                pass
    wildcard = None
    for group in groups:
        user_agents = [str(item).strip().lower() for item in group.get("user_agents", [])]
        if "*" in user_agents:
            wildcard = group
            break
    return {
        "groups": groups,
        "wildcard": wildcard or {
            "user_agents": [],
            "allow": [],
            "disallow": [],
            "crawl_delay": None,
            "sitemaps": [],
            "rules_started": False,
        },
    }


def build_baseline_strategy(source: str, current: Dict[str, Any], robots: RobotsFetchResult, parsed: Dict[str, Any]) -> Dict[str, Any]:
    wildcard = parsed.get("wildcard", {}) if isinstance(parsed, dict) else {}
    disallow = [str(item).strip() for item in wildcard.get("disallow", []) if str(item).strip()]
    allow = [str(item).strip() for item in wildcard.get("allow", []) if str(item).strip()]
    crawl_delay = wildcard.get("crawl_delay")
    route = str(current.get("route", "")).strip().lower()
    category = str(current.get("category", "")).strip().lower()
    platform = str(current.get("platform", "")).strip().lower()

    compliance_status = "unknown"
    risk_level = "unknown"
    transport = "requests"
    should_fetch_comments = False
    need_cookie = route == "l2"
    need_proxy = category == "external_sites"
    manual_review_required = False
    crawl_allowed = None

    if robots.status_code == 404:
        compliance_status = "unknown"
        risk_level = "unknown"
        crawl_allowed = None
    elif robots.status_code >= 200 and robots.status_code < 300:
        crawl_allowed = True
        compliance_status = "allowed"
        risk_level = "low"
        if "/" in disallow:
            crawl_allowed = False
            compliance_status = "blocked"
            risk_level = "blocked"
        elif disallow:
            compliance_status = "restricted"
            risk_level = "medium"
    elif robots.error:
        compliance_status = "manual_review"
        risk_level = "unknown"
        manual_review_required = True

    is_news_like_route = route in {"l1", "people", "news_cn", "farmer", "sohu"}

    if compliance_status == "blocked":
        transport = "skip"
        manual_review_required = True
    else:
        if is_news_like_route:
            transport = "requests"
            manual_review_required = compliance_status == "restricted"
        elif route == "l2":
            if platform in {"xhs", "dy", "wb", "zhihu", "ks", "bili", "tieba"}:
                transport = "browser_session"
                manual_review_required = True
            else:
                transport = "playwright"
        else:
            transport = "manual_review"

    if robots.status_code == 404:
        delay_ms = int(current.get("delay_ms", 900) or 900)
    elif crawl_delay is not None:
        delay_ms = int(max(0, float(crawl_delay)) * 1000)
    else:
        delay_ms = int(current.get("delay_ms", 900) or 900)
    timeout_sec = int(current.get("timeout", 30) or 30)
    if route == "l2":
        timeout_sec = max(timeout_sec, 45)
        delay_ms = max(delay_ms, 1500)
        should_fetch_comments = False

    max_pages = 3 if route == "l2" else min(int(current.get("max_fetch_rounds", 20) or 20), 20)

    return {
        "risk_level": risk_level,
        "compliance_status": compliance_status,
        "reason": "robots 规则允许度未知，建议人工复核" if compliance_status == "manual_review" else "",
        "recommended_strategy": {
            "transport": transport,
            "need_cookie": bool(need_cookie),
            "need_proxy": bool(need_proxy),
            "need_human_review": bool(manual_review_required),
            "should_fetch_comments": bool(should_fetch_comments),
            "recommended_delay_ms": int(delay_ms),
            "recommended_timeout_sec": int(timeout_sec),
            "recommended_max_pages": int(max_pages),
        },
        "recommended_overrides": {
            "policy_status": compliance_status,
            "manual_review_required": bool(manual_review_required),
            "robots_crawl_allowed": crawl_allowed,
        },
        "notes": [],
        "parsed_robots": {
            "allow": allow,
            "disallow": disallow,
            "crawl_delay": crawl_delay,
            "sitemaps": wildcard.get("sitemaps", []),
        },
    }


def apply_manual_source_policy_overrides(source: str, strategy: Dict[str, Any]) -> Dict[str, Any]:
    adjusted = json.loads(json.dumps(strategy, ensure_ascii=False))
    recommended = adjusted.get("recommended_strategy", {}) if isinstance(adjusted, dict) else {}
    overrides = adjusted.get("recommended_overrides", {}) if isinstance(adjusted, dict) else {}
    notes = adjusted.setdefault("notes", [])
    if not isinstance(notes, list):
        notes = []
        adjusted["notes"] = notes

    if source == "cctv.com":
        adjusted["reason"] = "robots 对 /news 等主内容目录限制较多，当前通用新闻抓取策略需人工复核后再执行。"
        recommended["transport"] = "manual_review"
        recommended["need_human_review"] = True
        recommended["recommended_max_pages"] = min(int(recommended.get("recommended_max_pages", 20) or 20), 5)
        overrides["manual_review_required"] = True
        notes.append("建议后续改为白名单栏目或明确允许目录抓取，不建议直接沿用当前通用搜索抓取。")
    elif source == "farmer.com.cn":
        adjusted["reason"] = "robots 禁止带查询参数的路径，当前依赖搜索参数的抓取方式应改为 sitemap、栏目页或其他无参数入口。"
        recommended["transport"] = "manual_review"
        recommended["need_human_review"] = True
        recommended["recommended_max_pages"] = min(int(recommended.get("recommended_max_pages", 20) or 20), 5)
        overrides["manual_review_required"] = True
        notes.append("建议改成无 query-string 的入口策略后再恢复自动抓取。")
    elif source == "sohu.com":
        adjusted["reason"] = "robots 在 User-agent: * 下直接 Disallow: /，当前来源应默认跳过。"
        recommended["transport"] = "skip"
        recommended["need_human_review"] = True
        overrides["manual_review_required"] = True
        overrides["robots_crawl_allowed"] = False

    adjusted["recommended_strategy"] = recommended
    adjusted["recommended_overrides"] = overrides
    return adjusted


def summarize_robots_for_prompt(robots: RobotsFetchResult, parsed: Dict[str, Any]) -> Dict[str, Any]:
    wildcard = parsed.get("wildcard", {}) if isinstance(parsed, dict) else {}
    return {
        "status_code": robots.status_code,
        "has_wildcard_group": bool(wildcard.get("user_agents")),
        "allow_count": len(wildcard.get("allow", []) or []),
        "disallow_count": len(wildcard.get("disallow", []) or []),
        "crawl_delay": wildcard.get("crawl_delay"),
        "sitemaps": wildcard.get("sitemaps", []),
    }


def call_ai_json(cfg: Dict[str, Any], system_prompt: str, user_prompt: str) -> Dict[str, Any]:
    chat_url = str(cfg.get("chatUrl", "")).strip()
    model = str(cfg.get("model", "")).strip()
    if not chat_url or not model:
        return {}
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "response_format": {"type": "json_object"},
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
    }
    api_key = str(cfg.get("apiKey", "")).strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(chat_url, data=body, headers=headers, method="POST")
    timeout_sec = int(cfg.get("timeoutSec", 120) or 120)
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    payload = json.loads(raw)
    content = payload["choices"][0]["message"]["content"]
    parsed = json.loads(content)
    return parsed if isinstance(parsed, dict) else {}


def merge_strategy(baseline: Dict[str, Any], ai_result: Dict[str, Any]) -> Dict[str, Any]:
    if not ai_result:
        return baseline
    merged = json.loads(json.dumps(baseline, ensure_ascii=False))
    for key in ("risk_level", "compliance_status", "reason"):
        if key in ai_result and ai_result[key] not in (None, ""):
            merged[key] = ai_result[key]
    if isinstance(ai_result.get("recommended_strategy"), dict):
        merged.setdefault("recommended_strategy", {}).update(ai_result["recommended_strategy"])
    if isinstance(ai_result.get("recommended_overrides"), dict):
        merged.setdefault("recommended_overrides", {}).update(ai_result["recommended_overrides"])
    if isinstance(ai_result.get("notes"), list):
        merged["notes"] = ai_result["notes"]
    return merged


def build_override_patch(strategy: Dict[str, Any], current: Dict[str, Any]) -> Dict[str, Any]:
    recommended = strategy.get("recommended_strategy", {}) if isinstance(strategy, dict) else {}
    overrides = strategy.get("recommended_overrides", {}) if isinstance(strategy, dict) else {}
    patch: Dict[str, Any] = dict(overrides)
    route = str(current.get("route", "")).strip().lower()
    transport = str(recommended.get("transport", "")).strip().lower()
    delay_ms = recommended.get("recommended_delay_ms")
    timeout_sec = recommended.get("recommended_timeout_sec")
    max_pages = recommended.get("recommended_max_pages")
    should_fetch_comments = recommended.get("should_fetch_comments")

    if isinstance(delay_ms, int):
        patch["delay_ms"] = delay_ms
        if transport in {"browser_session", "playwright"}:
            patch["l2_sleep_sec"] = max(1, int(math.ceil(delay_ms / 1000)))
    if isinstance(timeout_sec, int):
        patch["timeout"] = timeout_sec
    if isinstance(max_pages, int):
        patch["policy_recommended_max_pages"] = max_pages
    if route == "l2" and should_fetch_comments is False:
        patch["l2_max_comments_count_singlenotes"] = 0
    if transport == "requests":
        patch["policy_recommended_transport"] = "requests"
    elif transport in {"browser_session", "playwright"}:
        patch["policy_recommended_transport"] = transport
    elif transport in {"manual_review", "skip"}:
        patch["policy_recommended_transport"] = transport
    return patch


def analyze_source(source: str, current: Dict[str, Any], timeout_sec: int, use_ai: bool) -> Dict[str, Any]:
    robots = fetch_robots(source, timeout_sec=timeout_sec)
    parsed = parse_robots(robots.content)
    baseline = build_baseline_strategy(source, current, robots, parsed)
    ai_result: Dict[str, Any] = {}
    if use_ai:
        semantic_cfg = build_semantic_filter_config(ROOT_DIR)
        user_prompt = AI_USER_PROMPT_TEMPLATE.format(
            source=source,
            current_config=json.dumps(current, ensure_ascii=False, indent=2),
            fetched_url=robots.fetched_url or "",
            fetch_status=robots.status_code,
            fetch_error=robots.error or "",
            robots_summary=json.dumps(summarize_robots_for_prompt(robots, parsed), ensure_ascii=False, indent=2),
            robots_text=(robots.content or "")[:6000],
            baseline=json.dumps(baseline, ensure_ascii=False, indent=2),
        )
        try:
            ai_result = call_ai_json(semantic_cfg, AI_SYSTEM_PROMPT, user_prompt)
        except Exception as exc:
            ai_result = {"notes": [f"AI analysis failed: {exc}"]}
    merged = merge_strategy(baseline, ai_result)
    merged = apply_manual_source_policy_overrides(source, merged)
    merged["source"] = source
    merged["current_config"] = current
    merged["robots"] = {
        "fetched_url": robots.fetched_url,
        "status_code": robots.status_code,
        "error": robots.error,
        "content": robots.content,
    }
    merged["suggested_override_patch"] = build_override_patch(merged, current)
    return merged


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch robots.txt for known sources and generate conservative crawler policy suggestions.")
    parser.add_argument("--source-config", action="append", default=None, help="source-config json path; repeatable")
    parser.add_argument("--sources", default="", help="optional comma-separated domains to limit analysis")
    parser.add_argument("--timeout", type=int, default=20, help="robots.txt fetch timeout seconds")
    parser.add_argument("--disable-ai", action="store_true", help="skip AI secondary analysis and only use deterministic baseline")
    parser.add_argument("--output-json", default=str(DEFAULT_OUTPUT_JSON), help="analysis output json path")
    parser.add_argument("--output-overrides", default=str(DEFAULT_OUTPUT_OVERRIDES), help="suggested override config json path")
    args = parser.parse_args()

    config_paths = [Path(item).resolve() for item in (args.source_config or [])] or DEFAULT_SOURCE_CONFIGS
    source_map = load_source_map(config_paths)
    requested = [item.strip().lower() for item in str(args.sources or "").split(",") if item.strip()]
    sources = requested or sorted(source_map.keys())
    analysis_items: List[Dict[str, Any]] = []
    overrides_payload: Dict[str, Any] = {}

    for source in sources:
        current = source_map.get(source, {})
        result = analyze_source(
            source=source,
            current=current,
            timeout_sec=max(1, int(args.timeout)),
            use_ai=not args.disable_ai,
        )
        analysis_items.append(result)
        overrides_payload[source] = result.get("suggested_override_patch", {})
        print(
            f"[robots] source={source} status={result.get('robots', {}).get('status_code', 0)} "
            f"compliance={result.get('compliance_status', '')} risk={result.get('risk_level', '')}"
        )

    report = {
        "updatedAt": datetime.now().isoformat(timespec="seconds"),
        "sourceCount": len(analysis_items),
        "sources": analysis_items,
    }
    save_json(Path(args.output_json).resolve(), report)
    save_json(Path(args.output_overrides).resolve(), overrides_payload)
    print(f"[robots] analysis written: {Path(args.output_json).resolve()}")
    print(f"[robots] override suggestions written: {Path(args.output_overrides).resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
