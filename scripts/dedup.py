"""Deduplication logic for L1 and L2 crawler output."""

from __future__ import annotations

import difflib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from scripts.pipeline import load_json_records, write_json_records


def dedup_key_from_record(rec: dict[str, Any]) -> str:
    for k in ("note_id", "aweme_id", "comment_id", "reply_id", "id", "content_id", "post_id"):
        v = rec.get(k)
        if v:
            return f"id:{v}"
    for k in ("url", "note_url", "detail_url", "post_url"):
        v = rec.get(k)
        if v:
            return f"url:{v}"
    title = str(rec.get("title", "")).strip()
    desc = str(rec.get("desc", "")).strip() or str(rec.get("content", "")).strip()[:120]
    if title or desc:
        return f"text:{title}|{desc}"
    return json.dumps(rec, ensure_ascii=False, sort_keys=True)


def normalize_title_for_dedup(title: str) -> str:
    t = (title or "").strip().lower()
    t = re.sub(r"\s+", "", t)
    t = re.sub(r"[^\w一-鿿]", "", t)
    return t


def title_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def is_title_near_duplicate(
    rec: dict[str, Any],
    title_pool: list[str],
    threshold: float,
) -> bool:
    cur = normalize_title_for_dedup(str(rec.get("title", "")))
    if not cur:
        return False
    for old in title_pool:
        if title_similarity(cur, old) >= threshold:
            return True
    return False


def dedup_json_records_in_file(path: Path, title_threshold: float | None = None) -> tuple[int, int]:
    if path.suffix.lower() == ".jsonl":
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        out_lines: list[str] = []
        seen: set[str] = set()
        title_pool: list[str] = []
        total = 0
        kept = 0
        for line in lines:
            s = line.strip()
            if not s:
                continue
            total += 1
            try:
                rec = json.loads(s)
            except Exception:
                out_lines.append(line)
                kept += 1
                continue
            if not isinstance(rec, dict):
                out_lines.append(line)
                kept += 1
                continue
            key = dedup_key_from_record(rec)
            if key in seen:
                continue
            if title_threshold is not None and is_title_near_duplicate(rec, title_pool, threshold=title_threshold):
                continue
            seen.add(key)
            if title_threshold is not None:
                title_pool.append(normalize_title_for_dedup(str(rec.get("title", ""))))
            out_lines.append(json.dumps(rec, ensure_ascii=False))
            kept += 1
        path.write_text("\n".join(out_lines) + ("\n" if out_lines else ""), encoding="utf-8")
        return total, kept

    if path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return 0, 0
        if not isinstance(data, list):
            return 0, 0
        total = len(data)
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        title_pool: list[str] = []
        for rec in data:
            if not isinstance(rec, dict):
                continue
            key = dedup_key_from_record(rec)
            if key in seen:
                continue
            if title_threshold is not None and is_title_near_duplicate(rec, title_pool, threshold=title_threshold):
                continue
            seen.add(key)
            if title_threshold is not None:
                title_pool.append(normalize_title_for_dedup(str(rec.get("title", ""))))
            out.append(rec)
        path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        return total, len(out)

    return 0, 0


def count_l1_dedup_content_records(source_output_dir: Path) -> int:
    if not source_output_dir.exists():
        return 0

    seen: set[str] = set()
    title_pool: list[str] = []
    for p in source_output_dir.rglob("article.json"):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(rec, dict):
            continue
        key = dedup_key_from_record(rec)
        if key in seen:
            continue
        if is_title_near_duplicate(rec, title_pool, threshold=0.90):
            continue
        seen.add(key)
        title_pool.append(normalize_title_for_dedup(str(rec.get("title", ""))))
    return len(seen)


def l2_content_id(rec: dict[str, Any]) -> str:
    for key in ("note_id", "aweme_id", "id", "content_id", "post_id"):
        value = str(rec.get(key, "")).strip()
        if value:
            return value
    return ""


def l2_content_url(rec: dict[str, Any]) -> str:
    for key in ("note_url", "url", "detail_url", "post_url", "jump_url", "share_url"):
        value = str(rec.get(key, "")).strip()
        if value:
            return value
    return ""


def l2_content_text(rec: dict[str, Any]) -> str:
    for key in ("content", "desc", "text", "note_text", "article_text", "title"):
        value = str(rec.get(key, "")).strip()
        if value:
            return value
    return ""


def l2_content_title(rec: dict[str, Any]) -> str:
    for key in ("title", "note_title", "desc", "content", "text"):
        value = str(rec.get(key, "")).strip()
        if value:
            compact = re.sub(r"\s+", " ", value)
            return compact[:60].strip() or "untitled"
    content_id = l2_content_id(rec)
    return content_id or "untitled"


def l2_author_name(rec: dict[str, Any]) -> str:
    for key in ("nickname", "author", "user_name", "screen_name", "creator_name", "blogger_name"):
        value = str(rec.get(key, "")).strip()
        if value:
            return value
    return "unknown"


def l2_published_date(rec: dict[str, Any]) -> str:
    for key in ("create_date_time", "published_at", "publish_time", "create_time", "publishedDate"):
        value = rec.get(key)
        if value in (None, ""):
            continue
        if isinstance(value, (int, float)):
            try:
                return datetime.fromtimestamp(float(value)).date().isoformat()
            except Exception:
                continue
        text = str(value).strip()
        if not text:
            continue
        match = re.match(r"(\d{4}-\d{2}-\d{2})", text)
        if match:
            return match.group(1)
    return ""


def l2_crawled_at(rec: dict[str, Any]) -> str:
    for key in ("last_modify_ts", "crawl_time", "crawled_at"):
        value = rec.get(key)
        if value in (None, ""):
            continue
        if isinstance(value, (int, float)):
            try:
                ts = float(value)
                if ts > 10_000_000_000:
                    ts = ts / 1000.0
                return datetime.fromtimestamp(ts).isoformat(timespec="seconds")
            except Exception:
                continue
        text = str(value).strip()
        if text:
            return text
    return datetime.now().isoformat(timespec="seconds")


def l2_collect_media_urls(rec: dict[str, Any]) -> list[str]:
    media_urls: list[str] = []

    def add_media_value(value: Any) -> None:
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return
            if text.startswith("[") and text.endswith("]"):
                try:
                    parsed = json.loads(text)
                except Exception:
                    parsed = None
                if isinstance(parsed, list):
                    for item in parsed:
                        add_media_value(item)
                    return
            parts = [part.strip() for part in re.split(r"[\r\n,]+", text) if part.strip()]
            if len(parts) > 1:
                for part in parts:
                    add_media_value(part)
                return
            if text not in media_urls:
                media_urls.append(text)
            return
        if isinstance(value, list):
            for item in value:
                add_media_value(item)
            return
        if isinstance(value, dict):
            for nested_key in ("url", "src", "image_url", "video_url"):
                nested_value = value.get(nested_key)
                if nested_value:
                    add_media_value(nested_value)

    candidate_keys = (
        "images", "image_urls", "image_list", "note_download_url",
        "pics", "pic_urls", "photos", "photo_urls",
        "cover_url", "video_cover", "video_url", "video_urls", "videos",
        "media_urls",
    )
    for key in candidate_keys:
        add_media_value(rec.get(key))
    return media_urls


def l2_collect_video_urls(rec: dict[str, Any]) -> list[str]:
    video_urls: list[str] = []

    def add_video_value(value: Any) -> None:
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return
            if text.startswith("[") and text.endswith("]"):
                try:
                    parsed = json.loads(text)
                except Exception:
                    parsed = None
                if isinstance(parsed, list):
                    for item in parsed:
                        add_video_value(item)
                    return
            parts = [part.strip() for part in re.split(r"[\r\n,]+", text) if part.strip()]
            if len(parts) > 1:
                for part in parts:
                    add_video_value(part)
                return
            if text not in video_urls:
                video_urls.append(text)
            return
        if isinstance(value, list):
            for item in value:
                add_video_value(item)
            return
        if isinstance(value, dict):
            for nested_key in ("url", "src", "video_url"):
                nested_value = value.get(nested_key)
                if nested_value:
                    add_video_value(nested_value)

    for key in ("video_download_url", "video_addr", "video_url", "video_urls", "videos"):
        add_video_value(rec.get(key))
    return video_urls


def l2_media_type(rec: dict[str, Any]) -> str:
    note_type = str(rec.get("note_type", "")).strip().lower()
    if note_type:
        if "视频" in note_type or note_type == "video":
            return "video"
        if "图" in note_type or note_type in {"normal", "image", "image_text", "text"}:
            return "image_text"
    note_images = str(rec.get("note_download_url", "")).strip()
    if note_images:
        return "image_text"
    if l2_collect_video_urls(rec):
        return "video"
    if l2_collect_media_urls(rec):
        return "image_text"
    return "unknown"


def l2_content_dedup_tokens(rec: dict[str, Any]) -> tuple[str, str, str]:
    content_id = l2_content_id(rec)
    content_url = l2_content_url(rec)
    title = normalize_title_for_dedup(l2_content_title(rec))
    text = normalize_title_for_dedup(l2_content_text(rec))
    text = text[:160]
    return content_id.strip(), content_url.strip(), f"{title}|{text}"


def l2_is_near_duplicate(
    rec: dict[str, Any],
    seen_ids: set[str],
    seen_urls: set[str],
    seen_text_signatures: set[str],
    title_pool: list[str],
    text_pool: list[str],
) -> bool:
    content_id, content_url, text_signature = l2_content_dedup_tokens(rec)
    if content_id and content_id in seen_ids:
        return True
    if content_url and content_url in seen_urls:
        return True
    if text_signature and text_signature in seen_text_signatures:
        return True

    title_norm = normalize_title_for_dedup(l2_content_title(rec))
    if title_norm:
        for old_title in title_pool:
            if title_similarity(title_norm, old_title) >= 0.94:
                return True

    text_norm = normalize_title_for_dedup(l2_content_text(rec))
    if text_norm:
        text_head = text_norm[:200]
        for old_text in text_pool:
            if old_text == text_head:
                return True
            if old_text and text_head and title_similarity(text_head, old_text) >= 0.97:
                return True
    return False


def l2_register_dedup_tokens(
    rec: dict[str, Any],
    seen_ids: set[str],
    seen_urls: set[str],
    seen_text_signatures: set[str],
    title_pool: list[str],
    text_pool: list[str],
) -> None:
    content_id, content_url, text_signature = l2_content_dedup_tokens(rec)
    if content_id:
        seen_ids.add(content_id)
    if content_url:
        seen_urls.add(content_url)
    if text_signature:
        seen_text_signatures.add(text_signature)

    title_norm = normalize_title_for_dedup(l2_content_title(rec))
    if title_norm:
        title_pool.append(title_norm)

    text_norm = normalize_title_for_dedup(l2_content_text(rec))
    if text_norm:
        text_pool.append(text_norm[:200])


def l2_record_passes_semantic_filter(rec: dict[str, Any]) -> bool:
    semantic_filter = rec.get("semanticFilter", {})
    if not isinstance(semantic_filter, dict) or not semantic_filter:
        return False
    return bool(semantic_filter.get("keep", False))


def dedup_l2_content_only(save_path: str) -> int:
    root = Path(save_path)
    if not root.exists():
        print(f"[L2 dedup] output path does not exist, skip: {root}")
        return 0
    content_paths: list[Path] = []
    comment_paths: list[Path] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in (".json", ".jsonl"):
            continue
        lowered_name = p.name.lower()
        if "content" in lowered_name:
            content_paths.append(p)
        elif "comment" in lowered_name:
            comment_paths.append(p)

    if not content_paths:
        print("[L2 dedup] no content files to process")
        return 0

    content_paths.sort()
    comment_paths.sort()

    seen_content_ids: set[str] = set()
    seen_content_urls: set[str] = set()
    seen_text_signatures: set[str] = set()
    title_pool: list[str] = []
    text_pool: list[str] = []
    retained_content_ids: set[str] = set()

    total_records = 0
    kept_records = 0
    touched_files = 0

    for path in content_paths:
        records = load_json_records(path)
        if not records:
            continue
        total_records += len(records)
        kept: list[dict[str, Any]] = []
        for rec in records:
            if not isinstance(rec, dict):
                continue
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
            kept.append(rec)
            content_id = l2_content_id(rec)
            if content_id:
                retained_content_ids.add(content_id)
        write_json_records(path, kept)
        kept_records += len(kept)
        touched_files += 1

    comment_touched = 0
    for path in comment_paths:
        records = load_json_records(path)
        if not records:
            continue
        kept_comments: list[dict[str, Any]] = []
        for rec in records:
            if not isinstance(rec, dict):
                continue
            content_id = l2_content_id(rec) or str(rec.get("note_id", "")).strip()
            if content_id and content_id in retained_content_ids:
                kept_comments.append(rec)
        write_json_records(path, kept_comments)
        comment_touched += 1

    print(
        f"[L2 dedup] files={touched_files}, content records: {total_records} -> {kept_records}, "
        f"comment_files={comment_touched}"
    )
    return kept_records


def count_l2_final_content_records(save_path: str, require_semantic_filter: bool = False) -> int:
    root = Path(save_path)
    if not root.exists():
        return 0

    content_records: list[dict[str, Any]] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in (".json", ".jsonl"):
            continue
        if "content" not in p.name.lower():
            continue
        content_records.extend(load_json_records(p))

    seen_content_ids: set[str] = set()
    seen_content_urls: set[str] = set()
    seen_text_signatures: set[str] = set()
    title_pool: list[str] = []
    text_pool: list[str] = []
    total = 0
    for rec in content_records:
        if not isinstance(rec, dict):
            continue
        if require_semantic_filter and not l2_record_passes_semantic_filter(rec):
            continue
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
        total += 1
    return total


def l2_record_quality_score(rec: dict[str, Any], comments: list[dict[str, Any]]) -> tuple[int, int, int, int]:
    text_len = len(l2_content_text(rec))
    image_count = len(l2_collect_media_urls(rec))
    comment_count = len(comments)
    title_len = len(l2_content_title(rec))
    return (text_len, image_count, comment_count, title_len)
