#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Set, Tuple
from datetime import datetime


def sanitize_path_part(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", (name or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned or "unknown"


def build_topic_source_dir_name(topic: str, source: str) -> str:
    return f"{sanitize_path_part(topic)}-{sanitize_path_part(source)}"


def build_topic_summary_file_name(topic: str) -> str:
    return f"{sanitize_path_part(topic)}-topic-summary.json"


def normalize_title_text(text: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", re.sub(r"\s+", " ", text or "").strip().lower())


def resolve_output_dir(topic: str, output_root: str = "", output_subdir: str = "") -> Path:
    base = Path(output_root) if output_root else Path.cwd()
    if output_subdir:
        parts = [part for part in Path(output_subdir).parts if part not in ("", ".", "..")]
        source = parts[-1] if parts else output_subdir
        return base / build_topic_source_dir_name(topic, source)
    return base / sanitize_path_part(topic)


def dedup_records(records: List[Dict[str, object]]) -> List[Dict[str, object]]:
    deduped: List[Dict[str, object]] = []
    seen_keys: Set[str] = set()
    for record in records:
        url = str(record.get("url") or "").strip()
        title = str(record.get("title") or "").strip()
        record_id = str(record.get("id") or "").strip()
        if url:
            key = f"url:{url}"
        elif title:
            key = f"title:{normalize_title_text(title)}"
        elif record_id:
            key = f"id:{record_id}"
        else:
            key = json.dumps(record, ensure_ascii=False, sort_keys=True)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        deduped.append(record)
    return deduped


def load_existing_overview(
    topic: str,
    output_root: str = "",
    output_subdir: str = "",
) -> Tuple[List[Dict[str, object]], List[str], Set[str], Set[str], Set[str]]:
    root_dir = resolve_output_dir(topic, output_root=output_root, output_subdir=output_subdir)
    if not root_dir.exists():
        return [], [], set(), set(), set()

    records: List[Dict[str, object]] = []
    urls: List[str] = []
    seen_urls: Set[str] = set()
    seen_titles: Set[str] = set()
    used_folder_names: Set[str] = set(p.name for p in root_dir.iterdir() if p.is_dir())

    for json_file in sorted(root_dir.glob("*.json")):
        try:
            data = json.loads(json_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    records.append(item)

    for urls_file in sorted(root_dir.glob("*-site-search-urls.txt")):
        try:
            lines = urls_file.read_text(encoding="utf-8", errors="ignore").splitlines()
        except Exception:
            continue
        for line in lines:
            url = line.strip().lstrip("\ufeff")
            if not url or url.startswith("#") or url in seen_urls:
                continue
            seen_urls.add(url)
            urls.append(url)

    records = dedup_records(records)
    for record in records:
        url = str(record.get("url") or "").strip()
        title = str(record.get("title") or "").strip()
        if url and url not in seen_urls:
            seen_urls.add(url)
            urls.append(url)
        if title:
            seen_titles.add(normalize_title_text(title))

    return records, urls, seen_urls, seen_titles, used_folder_names


def build_source_summary(
    topic: str,
    output_root: str = "",
    output_subdir: str = "",
    article_count: int | None = None,
) -> Dict[str, object]:
    root_dir = resolve_output_dir(topic, output_root=output_root, output_subdir=output_subdir)
    if article_count is None:
        records, _, _, _, _ = load_existing_overview(
            topic,
            output_root=output_root,
            output_subdir=output_subdir,
        )
        article_count = len(records)
    return {
        "topic": topic,
        "sourcePath": str(root_dir),
        "articleCount": max(0, int(article_count)),
        "updatedAt": datetime.now().isoformat(timespec="seconds"),
    }


def write_source_summary(
    topic: str,
    output_root: str = "",
    output_subdir: str = "",
    article_count: int | None = None,
) -> Path:
    root_dir = resolve_output_dir(topic, output_root=output_root, output_subdir=output_subdir)
    root_dir.mkdir(parents=True, exist_ok=True)
    summary_path = root_dir / "summary.json"
    summary = build_source_summary(
        topic,
        output_root=output_root,
        output_subdir=output_subdir,
        article_count=article_count,
    )
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary_path
