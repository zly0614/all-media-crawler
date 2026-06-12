"""L2 output normalization — transforms raw crawled records into article directories."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from scripts.dedup import (
    dedup_key_from_record,
    l2_author_name,
    l2_collect_media_urls,
    l2_collect_video_urls,
    l2_content_id,
    l2_content_text,
    l2_content_title,
    l2_content_url,
    l2_crawled_at,
    l2_is_near_duplicate,
    l2_media_type,
    l2_published_date,
    l2_record_passes_semantic_filter,
    l2_record_quality_score,
    l2_register_dedup_tokens,
    load_json_records,
    normalize_title_for_dedup,
)
from scripts.output_paths import sanitize_path_part

L2_NORMALIZED_MARKER = ".l2-normalized-entry"


def extract_primary_topic_label(topic: str) -> str:
    raw = str(topic or "").strip()
    if not raw:
        return raw
    for sep in ("-", "_", " "):
        if sep in raw:
            raw = raw.split(sep, 1)[0].strip()
    return raw


def l2_payload_contains_crop_alias(title: str, full_text: str, topic: str) -> bool:
    haystack = f"{title}\n{full_text}".lower()
    topic_text = str(topic or "").strip()
    aliases = {
        "玉米": ("玉米", "苞米", "青贮玉米", "水果玉米", "甜玉米", "糯玉米", "黑玉米", "花玉米"),
    }
    candidates = aliases.get(topic_text, (topic_text,)) if topic_text else tuple()
    normalized = tuple(alias.lower() for alias in candidates if alias)
    return any(alias in haystack for alias in normalized)


def l2_payload_has_professional_corn_signal(title: str, full_text: str) -> bool:
    haystack = f"{title}\n{full_text}".lower()
    signal_tokens = (
        "玉米田", "农田", "地块", "田间",
        "播种", "出苗", "苗情", "长势", "拔节", "抽雄", "吐丝", "灌浆", "成熟", "收获",
        "青贮", "病虫害", "虫害", "病害", "倒伏", "干旱", "墒情", "灌溉", "施肥", "植保",
        "穗", "籽粒", "亩产", "产量",
        "收购", "粮站", "行情", "价格", "现货", "期货",
        "仓储", "烘干", "深加工", "淀粉", "酒精", "饲料",
        "采购", "入库", "流通", "贸易",
    )
    return any(token in haystack for token in signal_tokens)


def l2_payload_is_alias_only_noise(title: str, full_text: str) -> bool:
    haystack = f"{title}\n{full_text}".lower()
    reject_patterns = (
        "玉米症", "笑得都有玉米症",
        "这个点才收到", "死微博", "没给我题", "上次聊天", "今天聊天",
        "微博延迟", "哈哈哈", "笑晕", "晚安",
    )
    return any(token in haystack for token in reject_patterns)


def l2_payload_looks_like_social_noise(title: str, full_text: str) -> bool:
    haystack = f"{title}\n{full_text}".lower()
    noise_tokens = (
        "微博", "消息", "你坤", "笑死", "笑晕", "晚安", "哈哈",
        "给我买", "我不行了", "大半夜", "这个点才收到",
        "投诉是啥意思", "题啊啊啊", "聊天",
    )
    return any(token in haystack for token in noise_tokens)


def should_keep_l2_payload(payload: dict[str, Any], topic: str) -> bool:
    topic = extract_primary_topic_label(topic)
    title = str(payload.get("title", "")).strip()
    full_content = payload.get("fullContent", {})
    if not isinstance(full_content, dict):
        full_content = {}
    full_text = str(full_content.get("fullText", "")).strip()
    semantic_filter = payload.get("semanticFilter", {})
    if not isinstance(semantic_filter, dict):
        semantic_filter = {}
    matched_aspects = semantic_filter.get("matchedAspects", [])
    if not isinstance(matched_aspects, list):
        matched_aspects = []
    feature_signals = semantic_filter.get("featureSignals", {})
    has_semantic_crop_signal = False
    if isinstance(feature_signals, dict):
        crop_values = feature_signals.get("crop", [])
        if isinstance(crop_values, list):
            has_semantic_crop_signal = any(str(item).strip() for item in crop_values)
    has_crop_alias = l2_payload_contains_crop_alias(title, full_text, topic)
    has_crop_label = any("玉米" in str(item) for item in matched_aspects) or has_semantic_crop_signal
    has_professional_signal = l2_payload_has_professional_corn_signal(title, full_text)

    if semantic_filter and not bool(semantic_filter.get("keep", True)):
        return False
    if l2_payload_is_alias_only_noise(title, full_text):
        return False
    if l2_payload_looks_like_social_noise(title, full_text):
        return False
    if not (has_crop_alias or has_crop_label):
        return False
    if not has_professional_signal and not has_semantic_crop_signal:
        return False
    if len(f"{title} {full_text}".strip()) < 20:
        return False
    return True


def build_l2_article_payload(
    topic: str,
    source: str,
    platform: str,
    content_rec: dict[str, Any],
    comments: list[dict[str, Any]],
) -> dict[str, Any]:
    full_text = l2_content_text(content_rec)
    media_urls = l2_collect_media_urls(content_rec)
    video_urls = l2_collect_video_urls(content_rec)
    media_type = l2_media_type(content_rec)
    payload: dict[str, Any] = {
        "id": l2_content_id(content_rec) or dedup_key_from_record(content_rec),
        "title": l2_content_title(content_rec),
        "topic": topic,
        "url": l2_content_url(content_rec),
        "source": source,
        "platform": platform,
        "mediaType": media_type,
        "isVideo": media_type == "video",
        "publishedDate": l2_published_date(content_rec),
        "crawledAt": l2_crawled_at(content_rec),
        "fetchMode": f"self_media_{platform}",
        "snippet": full_text[:220],
        "fullContent": {
            "fullText": full_text,
            "images": media_urls,
            "videos": video_urls,
            "author": l2_author_name(content_rec),
            "publishedAt": l2_published_date(content_rec),
            "comments": comments,
        },
        "comments": comments,
        "rawContent": content_rec,
    }
    semantic_filter = content_rec.get("semanticFilter", {})
    if isinstance(semantic_filter, dict) and semantic_filter:
        payload["semanticFilter"] = semantic_filter
    return payload


def build_l2_article_markdown(payload: dict[str, Any]) -> str:
    full_content = payload.get("fullContent", {})
    if not isinstance(full_content, dict):
        full_content = {}
    comments = full_content.get("comments", [])
    if not isinstance(comments, list):
        comments = []
    images = full_content.get("images", [])
    if not isinstance(images, list):
        images = []

    lines = [
        f"# {payload.get('title', 'untitled')}",
        "",
        f"- 来源: {payload.get('url', '')}",
        f"- 来源域名: {payload.get('source', '')}",
        f"- 发布时间: {payload.get('publishedDate', '')}",
        f"- 抓取时间: {payload.get('crawledAt', '')}",
        f"- 抓取模式: {payload.get('fetchMode', '')}",
        f"- 作者: {full_content.get('author', 'unknown')}",
        f"- 评论数: {len(comments)}",
        "",
        "## 正文",
        "",
        str(full_content.get("fullText", "")),
        "",
        f"## 配图 ({len(images)})",
        "",
    ]
    lines.extend([f"{idx + 1}. {img}" for idx, img in enumerate(images)])
    lines.extend(["", f"## 评论 ({len(comments)})", ""])
    for idx, comment in enumerate(comments, start=1):
        if not isinstance(comment, dict):
            continue
        commenter = (
            str(comment.get("nickname", "")).strip()
            or str(comment.get("author", "")).strip()
            or str(comment.get("user_name", "")).strip()
            or "unknown"
        )
        created_at = str(comment.get("create_date_time", "")).strip() or str(comment.get("create_time", "")).strip()
        content = str(comment.get("content", "")).strip() or str(comment.get("text", "")).strip()
        lines.append(f"{idx}. {commenter} | {created_at}")
        if content:
            lines.append(content)
        lines.append("")
    return "\n".join(lines)


def build_l2_article_markdown_v2(payload: dict[str, Any]) -> str:
    full_content = payload.get("fullContent", {})
    if not isinstance(full_content, dict):
        full_content = {}
    semantic_filter = payload.get("semanticFilter", {})
    if not isinstance(semantic_filter, dict):
        semantic_filter = {}
    comments = full_content.get("comments", [])
    if not isinstance(comments, list):
        comments = []
    images = full_content.get("images", [])
    if not isinstance(images, list):
        images = []

    lines = [
        f"# {payload.get('title', 'untitled')}",
        "",
        f"- 来源: {payload.get('url', '')}",
        f"- 来源域名: {payload.get('source', '')}",
        f"- 发布时间: {payload.get('publishedDate', '')}",
        f"- 抓取时间: {payload.get('crawledAt', '')}",
        f"- 抓取模式: {payload.get('fetchMode', '')}",
        f"- 作者: {full_content.get('author', 'unknown')}",
        f"- 评论数: {len(comments)}",
    ]

    if semantic_filter:
        matched_aspects = semantic_filter.get("matchedAspects", [])
        if not isinstance(matched_aspects, list):
            matched_aspects = []
        lines.extend([
            f"- 语义筛选保留: {semantic_filter.get('keep', '')}",
            f"- 语义筛分数: {semantic_filter.get('score', '')}",
            f"- 语义筛标签: {', '.join(str(item).strip() for item in matched_aspects if str(item).strip())}",
            f"- 语义筛原因: {semantic_filter.get('reason', '')}",
        ])

    lines.extend(["", "## 正文", "", str(full_content.get("fullText", "")), "", f"## 配图 ({len(images)})", ""])

    feature_signals = semantic_filter.get("featureSignals", {})
    if isinstance(feature_signals, dict) and feature_signals:
        lines.extend(["## 特征标签", ""])
        for key, value in feature_signals.items():
            if isinstance(value, list):
                rendered = ", ".join(str(item).strip() for item in value if str(item).strip())
            else:
                rendered = str(value).strip()
            if rendered:
                lines.append(f"- {key}: {rendered}")
        lines.append("")

    lines.extend([f"{idx + 1}. {img}" for idx, img in enumerate(images)])
    lines.extend(["", f"## 评论 ({len(comments)})", ""])
    for idx, comment in enumerate(comments, start=1):
        if not isinstance(comment, dict):
            continue
        commenter = (
            str(comment.get("nickname", "")).strip()
            or str(comment.get("author", "")).strip()
            or str(comment.get("user_name", "")).strip()
            or "unknown"
        )
        created_at = str(comment.get("create_date_time", "")).strip() or str(comment.get("create_time", "")).strip()
        content = str(comment.get("content", "")).strip() or str(comment.get("text", "")).strip()
        lines.append(f"{idx}. {commenter} | {created_at}")
        if content:
            lines.append(content)
        lines.append("")
    return "\n".join(lines)


def normalize_l2_output_to_article_dirs(
    save_path: str,
    topic: str,
    source: str,
    platform: str,
    require_semantic_filter: bool = False,
) -> int:
    root = Path(save_path)
    if not root.exists():
        return 0

    for child in root.iterdir():
        if child.is_dir() and (
            (child / L2_NORMALIZED_MARKER).exists()
            or (child / "article.json").exists()
            or (child / "article.md").exists()
        ):
            shutil.rmtree(child, ignore_errors=True)

    content_records: list[dict[str, Any]] = []
    comments_by_content_id: dict[str, list[dict[str, Any]]] = {}

    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in (".json", ".jsonl"):
            continue
        lowered_name = path.name.lower()
        records = load_json_records(path)
        if "content" in lowered_name:
            content_records.extend(records)
        elif "comment" in lowered_name:
            for rec in records:
                content_id = l2_content_id(rec)
                if not content_id:
                    note_id = str(rec.get("note_id", "")).strip()
                    content_id = note_id
                if not content_id:
                    continue
                comments_by_content_id.setdefault(content_id, []).append(rec)

    written = 0
    used_dir_names: set[str] = set()
    seen_content_ids: set[str] = set()
    seen_content_urls: set[str] = set()
    seen_text_signatures: set[str] = set()
    title_pool: list[str] = []
    text_pool: list[str] = []

    candidate_records: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []

    for rec in content_records:
        if require_semantic_filter and not l2_record_passes_semantic_filter(rec):
            continue
        content_id = l2_content_id(rec)
        comments = comments_by_content_id.get(content_id, []) if content_id else []
        if l2_is_near_duplicate(
            rec,
            seen_ids=seen_content_ids,
            seen_urls=seen_content_urls,
            seen_text_signatures=seen_text_signatures,
            title_pool=title_pool,
            text_pool=text_pool,
        ):
            continue
        l2_register_dedup_tokens(
            rec,
            seen_ids=seen_content_ids,
            seen_urls=seen_content_urls,
            seen_text_signatures=seen_text_signatures,
            title_pool=title_pool,
            text_pool=text_pool,
        )
        candidate_records.append((rec, comments))

    candidate_records.sort(
        key=lambda item: l2_record_quality_score(item[0], item[1]),
        reverse=True,
    )

    for rec, comments in candidate_records:
        content_id = l2_content_id(rec) or dedup_key_from_record(rec)

        payload = build_l2_article_payload(topic=topic, source=source, platform=platform, content_rec=rec, comments=comments)

        base_name = sanitize_path_part(str(payload.get("title", "")).strip()) or sanitize_path_part(content_id)
        folder_name = base_name
        if folder_name in used_dir_names:
            suffix = sanitize_path_part(content_id)[-12:] or str(len(used_dir_names) + 1)
            folder_name = f"{base_name}_{suffix}"
        seq = 2
        while folder_name in used_dir_names:
            folder_name = f"{base_name}_{seq}"
            seq += 1
        used_dir_names.add(folder_name)

        article_dir = root / folder_name
        article_dir.mkdir(parents=True, exist_ok=True)
        (article_dir / L2_NORMALIZED_MARKER).write_text("generated\n", encoding="utf-8")
        (article_dir / "article.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        (article_dir / "article.md").write_text(build_l2_article_markdown_v2(payload), encoding="utf-8")
        (article_dir / "comments.json").write_text(json.dumps(comments, ensure_ascii=False, indent=2), encoding="utf-8")
        images = payload.get("fullContent", {}).get("images", []) if isinstance(payload.get("fullContent"), dict) else []
        videos = payload.get("fullContent", {}).get("videos", []) if isinstance(payload.get("fullContent"), dict) else []
        (article_dir / "images.txt").write_text(
            "\n".join(item for item in images if isinstance(item, str)),
            encoding="utf-8",
        )
        (article_dir / "videos.txt").write_text(
            "\n".join(item for item in videos if isinstance(item, str)),
            encoding="utf-8",
        )
        written += 1

    if written > 0:
        print(f"[L2 sync] article dirs refreshed: {written}")
    else:
        print("[L2 sync] no content records converted")
    return written
