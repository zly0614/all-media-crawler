#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Set, Tuple


CROP_KEYWORDS: Dict[str, Sequence[str]] = {
    "小麦": ("小麦", "冬小麦", "春小麦", "麦田", "麦苗"),
    "玉米": ("玉米", "苞米", "青贮玉米"),
    "大豆": ("大豆", "黄豆", "毛豆", "豆田"),
    "水稻": ("水稻", "稻谷", "早稻", "晚稻", "中稻"),
    "油菜": ("油菜", "油菜籽", "菜籽"),
    "棉花": ("棉花", "棉田"),
    "花生": ("花生", "花生米"),
    "马铃薯": ("马铃薯", "土豆"),
    "甘蔗": ("甘蔗",),
    "甜菜": ("甜菜",),
    "高粱": ("高粱",),
    "谷子": ("谷子", "小米"),
    "芝麻": ("芝麻",),
    "烟草": ("烟草", "烤烟"),
    "茶叶": ("茶叶", "茶园", "春茶"),
    "苹果": ("苹果", "苹果园"),
    "柑橘": ("柑橘", "橘子", "橙子", "脐橙"),
    "香蕉": ("香蕉",),
    "葡萄": ("葡萄", "葡萄园"),
    "番茄": ("番茄", "西红柿"),
}


def _stringify_values(values: Iterable[Any]) -> List[str]:
    out: List[str] = []
    for value in values:
        if value is None:
            continue
        if isinstance(value, str):
            text = value.strip()
            if text:
                out.append(text)
            continue
        if isinstance(value, (int, float, bool)):
            out.append(str(value))
    return out


def _normalize_unique_strings(values: Iterable[Any]) -> List[str]:
    out: List[str] = []
    for value in values:
        if not isinstance(value, str):
            continue
        text = value.strip()
        if text and text not in out:
            out.append(text)
    return out


def _flatten_text_values(values: Iterable[Any]) -> List[str]:
    out: List[str] = []
    for value in values:
        if value is None:
            continue
        if isinstance(value, list):
            out.extend(_flatten_text_values(value))
            continue
        if isinstance(value, str):
            text = value.strip()
            if text:
                out.append(text)
            continue
        if isinstance(value, (int, float, bool)):
            out.append(str(value))
    return out


def detect_crop_tags(texts: Iterable[Any]) -> List[str]:
    haystack = "\n".join(_stringify_values(texts))
    if not haystack:
        return []
    tags: List[str] = []
    for crop, aliases in CROP_KEYWORDS.items():
        if any(alias in haystack for alias in aliases):
            tags.append(crop)
    return tags


def add_crop_tags_to_record(record: Dict[str, Any], query: str = "", topic: str = "") -> bool:
    texts = [
        query,
        topic,
        record.get("title"),
        record.get("content"),
        record.get("desc"),
        record.get("source_keyword"),
        record.get("keywords"),
        record.get("note_url"),
        record.get("url"),
    ]
    crop_tags = detect_crop_tags(texts)
    changed = False

    old_crop_tags = record.get("cropTags")
    if crop_tags != old_crop_tags:
        record["cropTags"] = crop_tags
        changed = True

    old_tags = record.get("tags")
    merged_tags: List[str] = []
    if isinstance(old_tags, list):
        for item in old_tags:
            if isinstance(item, str) and item.strip() and item not in merged_tags:
                merged_tags.append(item)
    for tag in crop_tags:
        if tag not in merged_tags:
            merged_tags.append(tag)
    if merged_tags != old_tags:
        record["tags"] = merged_tags
        changed = True

    return changed


def detect_self_media_tags(record: Dict[str, Any], tag_keywords: Sequence[str]) -> List[str]:
    normalized_keywords = _normalize_unique_strings(tag_keywords)
    official_texts = _flatten_text_values([
        record.get("verified_reason"),
        record.get("verified_reason_url"),
        record.get("user_description"),
        record.get("official_topic_titles"),
        record.get("official_url_titles"),
    ])
    fallback_texts = _flatten_text_values([
        record.get("title"),
        record.get("content"),
        record.get("desc"),
        record.get("source_keyword"),
        record.get("nickname"),
        record.get("profile_url"),
        record.get("note_url"),
        record.get("url"),
    ])
    haystack = "\n".join(official_texts if official_texts else fallback_texts)
    if not haystack:
        return []

    matched: List[str] = []
    for keyword in normalized_keywords:
        if keyword in haystack:
            matched.append(keyword)
    return matched


def add_self_media_tags_to_record(record: Dict[str, Any], tag_keywords: Sequence[str]) -> bool:
    matched = detect_self_media_tags(record, tag_keywords)
    old_value = record.get("selfMediaTags")
    changed = False
    if matched != old_value:
        record["selfMediaTags"] = matched
        changed = True

    old_tags = record.get("tags")
    merged_tags: List[str] = []
    if isinstance(old_tags, list):
        for item in old_tags:
            if isinstance(item, str) and item.strip() and item not in merged_tags:
                merged_tags.append(item)
    for tag in matched:
        if tag not in merged_tags:
            merged_tags.append(tag)
    if merged_tags != old_tags:
        record["tags"] = merged_tags
        changed = True

    return changed


def keep_record_by_self_media_tags(record: Dict[str, Any], tag_keywords: Sequence[str], match_mode: str = "any") -> bool:
    normalized_keywords = _normalize_unique_strings(tag_keywords)
    if not normalized_keywords:
        return True
    matched = detect_self_media_tags(record, normalized_keywords)
    if match_mode == "all":
        return len(matched) == len(normalized_keywords)
    return len(matched) > 0


def annotate_crop_tags_in_file(path: Path, query: str = "", topic: str = "") -> Tuple[int, int]:
    suffix = path.suffix.lower()
    touched = 0
    tagged = 0

    if suffix == ".jsonl":
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        out_lines: List[str] = []
        for line in lines:
            raw = line.strip()
            if not raw:
                continue
            try:
                record = json.loads(raw)
            except Exception:
                out_lines.append(line)
                continue
            if not isinstance(record, dict):
                out_lines.append(line)
                continue
            touched += 1
            if add_crop_tags_to_record(record, query=query, topic=topic):
                tagged += 1
            out_lines.append(json.dumps(record, ensure_ascii=False))
        path.write_text("\n".join(out_lines) + ("\n" if out_lines else ""), encoding="utf-8")
        return touched, tagged

    if suffix == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return 0, 0

        if isinstance(data, dict):
            touched = 1
            if add_crop_tags_to_record(data, query=query, topic=topic):
                tagged = 1
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            return touched, tagged

        if isinstance(data, list):
            for item in data:
                if not isinstance(item, dict):
                    continue
                touched += 1
                if add_crop_tags_to_record(item, query=query, topic=topic):
                    tagged += 1
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            return touched, tagged

    return 0, 0


def annotate_crop_tags_in_output_dir(root: str | Path, query: str = "", topic: str = "") -> Tuple[int, int, int]:
    base = Path(root)
    if not base.exists():
        return 0, 0, 0

    files = 0
    records = 0
    tagged = 0
    for path in base.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in (".json", ".jsonl"):
            continue
        touched, changed = annotate_crop_tags_in_file(path, query=query, topic=topic)
        if touched <= 0:
            continue
        files += 1
        records += touched
        tagged += changed
    return files, records, tagged


def annotate_and_filter_self_media_tags_in_file(
    path: Path,
    tag_keywords: Sequence[str],
    match_mode: str = "any",
    keep_unmatched: bool = False,
) -> Tuple[int, int, int]:
    suffix = path.suffix.lower()
    touched = 0
    tagged = 0
    kept = 0

    if suffix == ".jsonl":
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        out_lines: List[str] = []
        for line in lines:
            raw = line.strip()
            if not raw:
                continue
            try:
                record = json.loads(raw)
            except Exception:
                if keep_unmatched:
                    out_lines.append(line)
                continue
            if not isinstance(record, dict):
                if keep_unmatched:
                    out_lines.append(line)
                continue
            touched += 1
            if add_self_media_tags_to_record(record, tag_keywords):
                tagged += 1
            matched = keep_record_by_self_media_tags(record, tag_keywords, match_mode=match_mode)
            if matched or keep_unmatched:
                out_lines.append(json.dumps(record, ensure_ascii=False))
                kept += 1
        path.write_text("\n".join(out_lines) + ("\n" if out_lines else ""), encoding="utf-8")
        return touched, tagged, kept

    if suffix == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return 0, 0, 0

        if isinstance(data, dict):
            touched = 1
            if add_self_media_tags_to_record(data, tag_keywords):
                tagged = 1
            matched = keep_record_by_self_media_tags(data, tag_keywords, match_mode=match_mode)
            if matched or keep_unmatched:
                kept = 1
                path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                path.write_text(json.dumps([], ensure_ascii=False, indent=2), encoding="utf-8")
            return touched, tagged, kept

        if isinstance(data, list):
            out: List[Dict[str, Any]] = []
            for item in data:
                if not isinstance(item, dict):
                    continue
                touched += 1
                if add_self_media_tags_to_record(item, tag_keywords):
                    tagged += 1
                matched = keep_record_by_self_media_tags(item, tag_keywords, match_mode=match_mode)
                if matched or keep_unmatched:
                    out.append(item)
                    kept += 1
            path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
            return touched, tagged, kept

    return 0, 0, 0


def annotate_and_filter_self_media_tags_in_output_dir(
    root: str | Path,
    tag_keywords: Sequence[str],
    match_mode: str = "any",
    keep_unmatched: bool = False,
) -> Tuple[int, int, int, int]:
    base = Path(root)
    if not base.exists():
        return 0, 0, 0, 0

    files = 0
    records = 0
    tagged = 0
    kept = 0
    for path in base.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in (".json", ".jsonl"):
            continue
        touched, changed, kept_count = annotate_and_filter_self_media_tags_in_file(
            path,
            tag_keywords=tag_keywords,
            match_mode=match_mode,
            keep_unmatched=keep_unmatched,
        )
        if touched <= 0:
            continue
        files += 1
        records += touched
        tagged += changed
        kept += kept_count
    return files, records, tagged, kept
