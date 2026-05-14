# -*- coding: utf-8 -*-
# Copyright (c) 2025 relakkes@gmail.com
#
# This file is part of MediaCrawler project.
# Repository: https://github.com/NanmiCoder/MediaCrawler/blob/main/tools/async_file_writer.py
# GitHub: https://github.com/NanmiCoder
# Licensed under NON-COMMERCIAL LEARNING LICENSE 1.1
#
# 声明：本代码仅供学习和研究目的使用。使用者应遵守以下原则：
# 1. 不得用于任何商业用途。
# 2. 使用时应遵守目标平台的使用条款和robots.txt规则。
# 3. 不得进行大规模爬取或对平台造成运营干扰。
# 4. 应合理控制请求频率，避免给目标平台带来不必要的负担。
# 5. 不得用于任何非法或不当的用途。
#
# 详细许可条款请参阅项目根目录下的LICENSE文件。
# 使用本代码即表示您同意遵守上述原则和LICENSE中的所有条款。

import asyncio
import csv
import json
import os
import pathlib
import re
from datetime import datetime
from typing import Dict, List
import aiofiles
import config
from tools.utils import utils
from tools.words import AsyncWordCloudGenerator

class AsyncFileWriter:
    def __init__(self, platform: str, crawler_type: str):
        self.lock = asyncio.Lock()
        self.platform = platform
        self.crawler_type = crawler_type
        self.wordcloud_generator = AsyncWordCloudGenerator() if config.ENABLE_GET_WORDCLOUD else None
        self.enable_structured_article_sync = self._parse_bool_env(
            "MEDIA_CRAWLER_WRITE_STRUCTURED_ARTICLES",
            default=False,
        )

    def _get_file_path(self, file_type: str, item_type: str) -> str:
        if config.SAVE_DATA_PATH:
            base_path = f"{config.SAVE_DATA_PATH}/{self.platform}/{file_type}"
        else:
            base_path = f"data/{self.platform}/{file_type}"
        pathlib.Path(base_path).mkdir(parents=True, exist_ok=True)
        file_name = f"{self.crawler_type}_{item_type}_{utils.get_current_date()}.{file_type}"
        return f"{base_path}/{file_name}"

    def _get_structured_root(self) -> pathlib.Path:
        if config.SAVE_DATA_PATH:
            root = pathlib.Path(config.SAVE_DATA_PATH)
        else:
            root = pathlib.Path("data")
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _get_structured_index_path(self) -> pathlib.Path:
        return self._get_structured_root() / f".{self.platform}_article_index.json"

    def _load_json_file(self, path: pathlib.Path, default):
        if not path.exists() or path.stat().st_size == 0:
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    def _write_json_file(self, path: pathlib.Path, payload) -> None:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _parse_bool_env(name: str, default: bool) -> bool:
        raw = str(os.environ.get(name, "")).strip().lower()
        if not raw:
            return default
        return raw in {"1", "true", "yes", "y", "on"}

    def _sanitize_path_part(self, name: str) -> str:
        cleaned = re.sub(r'[\\/:*?"<>|]+', "_", (name or "").strip())
        cleaned = re.sub(r"\s+", "_", cleaned)
        return cleaned or "unknown"

    def _get_content_id(self, item: Dict) -> str:
        for key in ("note_id", "aweme_id", "id", "content_id", "post_id"):
            value = str(item.get(key, "")).strip()
            if value:
                return value
        return ""

    def _get_content_url(self, item: Dict) -> str:
        for key in ("note_url", "url", "detail_url", "post_url", "jump_url", "share_url"):
            value = str(item.get(key, "")).strip()
            if value:
                return value
        return ""

    def _get_content_text(self, item: Dict) -> str:
        for key in ("content", "desc", "text", "note_text", "article_text", "title"):
            value = str(item.get(key, "")).strip()
            if value:
                return value
        return ""

    def _get_title(self, item: Dict) -> str:
        for key in ("title", "note_title", "desc", "content", "text"):
            value = str(item.get(key, "")).strip()
            if value:
                return re.sub(r"\s+", " ", value)[:80].strip() or "untitled"
        return self._get_content_id(item) or "untitled"

    def _get_author(self, item: Dict) -> str:
        for key in ("nickname", "author", "user_name", "screen_name", "creator_name", "blogger_name"):
            value = str(item.get(key, "")).strip()
            if value:
                return value
        return "unknown"

    def _get_published_date(self, item: Dict) -> str:
        for key in ("create_date_time", "published_at", "publish_time", "create_time", "publishedDate"):
            value = item.get(key)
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

    def _get_crawled_at(self, item: Dict) -> str:
        for key in ("last_modify_ts", "crawl_time", "crawled_at"):
            value = item.get(key)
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

    def _collect_media_urls(self, item: Dict) -> List[str]:
        media_urls: List[str] = []
        for key in (
            "images",
            "image_urls",
            "image_list",
            "pics",
            "pic_urls",
            "photos",
            "photo_urls",
            "video_url",
            "video_urls",
            "videos",
            "media_urls",
        ):
            value = item.get(key)
            if isinstance(value, str):
                text = value.strip()
                if text and text not in media_urls:
                    media_urls.append(text)
            elif isinstance(value, list):
                for sub in value:
                    if isinstance(sub, str):
                        text = sub.strip()
                        if text and text not in media_urls:
                            media_urls.append(text)
                    elif isinstance(sub, dict):
                        for nested_key in ("url", "src", "image_url", "video_url"):
                            nested = str(sub.get(nested_key, "")).strip()
                            if nested and nested not in media_urls:
                                media_urls.append(nested)
        return media_urls

    def _load_structured_index(self) -> Dict[str, str]:
        payload = self._load_json_file(self._get_structured_index_path(), {})
        return payload if isinstance(payload, dict) else {}

    def _save_structured_index(self, index: Dict[str, str]) -> None:
        self._write_json_file(self._get_structured_index_path(), index)

    def _resolve_article_dir(self, content_item: Dict, create_if_missing: bool = True) -> pathlib.Path | None:
        content_id = self._get_content_id(content_item)
        if not content_id:
            return None

        root = self._get_structured_root()
        index = self._load_structured_index()
        dirname = str(index.get(content_id, "")).strip()
        if dirname:
            article_dir = root / dirname
            article_dir.mkdir(parents=True, exist_ok=True)
            return article_dir

        if not create_if_missing:
            return None

        base_name = self._sanitize_path_part(self._get_title(content_item))
        if not base_name or base_name == "unknown":
            base_name = self._sanitize_path_part(content_id)
        dirname = base_name
        suffix = self._sanitize_path_part(content_id)[-12:]
        counter = 2
        while (root / dirname).exists() and dirname not in index.values():
            dirname = f"{base_name}_{suffix}" if suffix else f"{base_name}_{counter}"
            if (root / dirname).exists():
                dirname = f"{base_name}_{counter}"
                counter += 1
        article_dir = root / dirname
        article_dir.mkdir(parents=True, exist_ok=True)
        index[content_id] = dirname
        self._save_structured_index(index)
        return article_dir

    def _build_article_payload(self, content_item: Dict, comments: List[Dict]) -> Dict:
        full_text = self._get_content_text(content_item)
        images = self._collect_media_urls(content_item)
        payload = {
            "id": self._get_content_id(content_item) or self._get_content_url(content_item) or self._get_title(content_item),
            "title": self._get_title(content_item),
            "topic": str(content_item.get("source_keyword", "")).strip(),
            "url": self._get_content_url(content_item),
            "source": self.platform,
            "publishedDate": self._get_published_date(content_item),
            "crawledAt": self._get_crawled_at(content_item),
            "fetchMode": f"self_media_{self.platform}",
            "snippet": full_text[:220],
            "fullContent": {
                "fullText": full_text,
                "images": images,
                "author": self._get_author(content_item),
                "publishedAt": self._get_published_date(content_item),
                "comments": comments,
            },
            "comments": comments,
            "rawContent": content_item,
        }
        return payload

    def _build_article_markdown(self, payload: Dict) -> str:
        full_content = payload.get("fullContent", {})
        if not isinstance(full_content, dict):
            full_content = {}
        images = full_content.get("images", [])
        comments = full_content.get("comments", [])
        if not isinstance(images, list):
            images = []
        if not isinstance(comments, list):
            comments = []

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

    def _write_structured_article(self, content_item: Dict, comments: List[Dict]) -> None:
        article_dir = self._resolve_article_dir(content_item, create_if_missing=True)
        if article_dir is None:
            return
        payload = self._build_article_payload(content_item, comments)
        (article_dir / ".l2-normalized-entry").write_text("generated\n", encoding="utf-8")
        self._write_json_file(article_dir / "article.json", payload)
        (article_dir / "article.md").write_text(self._build_article_markdown(payload), encoding="utf-8")
        self._write_json_file(article_dir / "comments.json", comments)
        (article_dir / "images.txt").write_text(
            "\n".join(item for item in payload["fullContent"]["images"] if isinstance(item, str)),
            encoding="utf-8",
        )

    def _sync_structured_content(self, content_item: Dict) -> None:
        article_dir = self._resolve_article_dir(content_item, create_if_missing=True)
        if article_dir is None:
            return
        comments_payload = self._load_json_file(article_dir / "comments.json", [])
        comments = comments_payload if isinstance(comments_payload, list) else []
        self._write_structured_article(content_item, comments)

    def _sync_structured_comment(self, comment_item: Dict) -> None:
        content_id = self._get_content_id(comment_item)
        if not content_id:
            return
        article_dir = self._resolve_article_dir(comment_item, create_if_missing=True)
        if article_dir is None:
            return
        comments_payload = self._load_json_file(article_dir / "comments.json", [])
        comments = comments_payload if isinstance(comments_payload, list) else []
        comment_id = str(comment_item.get("comment_id", "")).strip()
        updated = False
        if comment_id:
            for idx, existing in enumerate(comments):
                if isinstance(existing, dict) and str(existing.get("comment_id", "")).strip() == comment_id:
                    comments[idx] = comment_item
                    updated = True
                    break
        if not updated:
            comments.append(comment_item)

        article_payload = self._load_json_file(article_dir / "article.json", {})
        if isinstance(article_payload, dict) and isinstance(article_payload.get("rawContent"), dict):
            content_item = article_payload.get("rawContent")
            self._write_structured_article(content_item, comments)
        else:
            stub_content = {
                "note_id": content_id,
                "title": content_id,
                "content": "",
                "note_url": "",
                "source_keyword": str(comment_item.get("source_keyword", "")).strip(),
                "nickname": "",
            }
            self._write_structured_article(stub_content, comments)

    async def write_to_csv(self, item: Dict, item_type: str):
        file_path = self._get_file_path('csv', item_type)
        async with self.lock:
            file_exists = os.path.exists(file_path)
            async with aiofiles.open(file_path, 'a', newline='', encoding='utf-8-sig') as f:
                writer = csv.DictWriter(f, fieldnames=item.keys())
                if not file_exists or await f.tell() == 0:
                    await writer.writeheader()
                await writer.writerow(item)

    async def write_to_jsonl(self, item: Dict, item_type: str):
        file_path = self._get_file_path('jsonl', item_type)
        async with self.lock:
            async with aiofiles.open(file_path, 'a', encoding='utf-8') as f:
                await f.write(json.dumps(item, ensure_ascii=False) + '\n')
            if self.enable_structured_article_sync:
                if item_type == "contents":
                    self._sync_structured_content(item)
                elif item_type == "comments":
                    self._sync_structured_comment(item)

    async def write_single_item_to_json(self, item: Dict, item_type: str):
        file_path = self._get_file_path('json', item_type)
        async with self.lock:
            existing_data = []
            if os.path.exists(file_path) and os.path.getsize(file_path) > 0:
                async with aiofiles.open(file_path, 'r', encoding='utf-8') as f:
                    try:
                        content = await f.read()
                        if content:
                            existing_data = json.loads(content)
                        if not isinstance(existing_data, list):
                            existing_data = [existing_data]
                    except json.JSONDecodeError:
                        existing_data = []

            existing_data.append(item)

            async with aiofiles.open(file_path, 'w', encoding='utf-8') as f:
                await f.write(json.dumps(existing_data, ensure_ascii=False, indent=4))
            if item_type == "contents":
                self._sync_structured_content(item)
            elif item_type == "comments":
                self._sync_structured_comment(item)

    async def generate_wordcloud_from_comments(self):
        """
        Generate wordcloud from comments data
        Only works when ENABLE_GET_WORDCLOUD and ENABLE_GET_COMMENTS are True
        """
        if not config.ENABLE_GET_WORDCLOUD or not config.ENABLE_GET_COMMENTS:
            return

        if not self.wordcloud_generator:
            return

        try:
            # Read comments from JSON or JSONL file
            comments_data = []
            jsonl_file_path = self._get_file_path('jsonl', 'comments')
            json_file_path = self._get_file_path('json', 'comments')

            if os.path.exists(jsonl_file_path) and os.path.getsize(jsonl_file_path) > 0:
                async with aiofiles.open(jsonl_file_path, 'r', encoding='utf-8') as f:
                    async for line in f:
                        line = line.strip()
                        if line:
                            try:
                                comments_data.append(json.loads(line))
                            except json.JSONDecodeError:
                                continue
            elif os.path.exists(json_file_path) and os.path.getsize(json_file_path) > 0:
                async with aiofiles.open(json_file_path, 'r', encoding='utf-8') as f:
                    content = await f.read()
                    if content:
                        comments_data = json.loads(content)
                        if not isinstance(comments_data, list):
                            comments_data = [comments_data]

            if not comments_data:
                utils.logger.info(f"[AsyncFileWriter.generate_wordcloud_from_comments] No comments data found")
                return

            # Filter comments data to only include 'content' field
            # Handle different comment data structures across platforms
            filtered_data = []
            for comment in comments_data:
                if isinstance(comment, dict):
                    # Try different possible content field names
                    content_text = comment.get('content') or comment.get('comment_text') or comment.get('text') or ''
                    if content_text:
                        filtered_data.append({'content': content_text})

            if not filtered_data:
                utils.logger.info(f"[AsyncFileWriter.generate_wordcloud_from_comments] No valid comment content found")
                return

            # Generate wordcloud
            if config.SAVE_DATA_PATH:
                words_base_path = f"{config.SAVE_DATA_PATH}/{self.platform}/words"
            else:
                words_base_path = f"data/{self.platform}/words"
            pathlib.Path(words_base_path).mkdir(parents=True, exist_ok=True)
            words_file_prefix = f"{words_base_path}/{self.crawler_type}_comments_{utils.get_current_date()}"

            utils.logger.info(f"[AsyncFileWriter.generate_wordcloud_from_comments] Generating wordcloud from {len(filtered_data)} comments")
            await self.wordcloud_generator.generate_word_frequency_and_cloud(filtered_data, words_file_prefix)
            utils.logger.info(f"[AsyncFileWriter.generate_wordcloud_from_comments] Wordcloud generated successfully at {words_file_prefix}")

        except Exception as e:
            utils.logger.error(f"[AsyncFileWriter.generate_wordcloud_from_comments] Error generating wordcloud: {e}")
