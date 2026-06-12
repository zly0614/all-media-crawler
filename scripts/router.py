"""Route resolution and source classification."""

from __future__ import annotations

from typing import Any, Tuple

L2_SOURCE_PLATFORM_MAP = {
    "xhs": "xhs",
    "xiaohongshu": "xhs",
    "xiaohongshu.com": "xhs",
    "wb": "wb",
    "weibo": "wb",
    "weibo.com": "wb",
    "dy": "dy",
    "douyin": "dy",
    "douyin.com": "dy",
    "ks": "ks",
    "kuaishou": "ks",
    "bili": "bili",
    "bilibili": "bili",
    "bilibili.com": "bili",
    "tieba": "tieba",
    "zhihu": "zhihu",
    "zhihu.com": "zhihu",
}

SOURCE_CATEGORY_MAP = {
    "people.com.cn": "people",
    "news.cn": "news_cn",
    "sohu.com": "sohu",
}

SOURCE_CATEGORY_LABELS = {
    "people": "people",
    "news_cn": "news_cn",
    "sohu": "sohu",
    "public_sites": "public_sites",
    "self_media": "self_media",
}

UNSUPPORTED_SOURCES = {
    "paper.people.com.cn",
}


def sanitize_path_part(name: str) -> str:
    cleaned = (name or "").strip()
    for ch in ['\\', '/', ':', '*', '?', '"', '<', '>', '|']:
        cleaned = cleaned.replace(ch, "_")
    cleaned = "_".join(cleaned.split())
    return cleaned or "unknown"


def parse_sources(raw: str) -> list[str]:
    out: list[str] = []
    for s in (raw or "").split(","):
        v = s.strip().lower()
        if v and v not in out:
            out.append(v)
    return out


def resolve_route(source: str, override: dict[str, Any]) -> tuple[str, str]:
    forced = str(override.get("route", "")).strip().lower()
    if forced == "l2":
        platform = str(override.get("platform", "")).strip().lower() or L2_SOURCE_PLATFORM_MAP.get(source, "")
        return "l2", platform
    if forced == "people":
        return "people", ""
    if forced == "news_cn":
        return "news_cn", ""
    if forced == "farmer":
        return "farmer", ""
    if forced == "sohu":
        return "sohu", ""
    if forced == "l1":
        return "l1", ""

    if source == "people.com.cn":
        return "people", ""
    if source == "news.cn":
        return "news_cn", ""
    if source == "farmer.com.cn":
        return "farmer", ""
    if source == "sohu.com":
        return "sohu", ""
    platform = L2_SOURCE_PLATFORM_MAP.get(source, "")
    if platform:
        return "l2", platform
    return "l1", ""


def resolve_source_category(source: str, route: str, override: dict[str, Any]) -> str:
    configured = sanitize_path_part(str(override.get("category", "")).strip().lower())
    if configured and configured != "unknown":
        return configured

    mapped = SOURCE_CATEGORY_MAP.get(source, "")
    if mapped:
        return SOURCE_CATEGORY_LABELS.get(mapped, mapped)

    if route == "l2":
        return SOURCE_CATEGORY_LABELS["self_media"]
    return SOURCE_CATEGORY_LABELS["public_sites"]


def source_uses_l2(source: str, override: dict[str, Any]) -> bool:
    route, _platform = resolve_route(source, override)
    return route == "l2"
