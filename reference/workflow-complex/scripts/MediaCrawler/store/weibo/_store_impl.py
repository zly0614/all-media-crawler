# -*- coding: utf-8 -*-
# Copyright (c) 2025 relakkes@gmail.com
#
# This file is part of MediaCrawler project.
# Repository: https://github.com/NanmiCoder/MediaCrawler/blob/main/store/weibo/_store_impl.py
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


# -*- coding: utf-8 -*-
# @Author  : persist1@126.com
# @Time    : 2025/9/5 19:34
# @Desc    : Weibo storage implementation class
import asyncio
import csv
import json
import os
import pathlib
from typing import Dict, Set

import aiofiles
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import config
from base.base_crawler import AbstractStore
from database.models import WeiboCreator, WeiboNote, WeiboNoteComment
from tools import utils, words
from tools.async_file_writer import AsyncFileWriter
from database.db_session import get_session
from var import crawler_type_var
from database.mongodb_store_base import MongoDBStoreBase


class WeiboFileDedupCache:
    _instance = None
    _instance_key = ""

    def __init__(self):
        self.content_ids: Set[str] = set()
        self.comment_ids: Set[str] = set()
        self.creator_ids: Set[str] = set()
        self._loaded = False

    @classmethod
    def get_instance(cls) -> "WeiboFileDedupCache":
        instance_key = f"{config.SAVE_DATA_PATH}|{config.SAVE_DATA_OPTION}|{crawler_type_var.get()}"
        if cls._instance is None or cls._instance_key != instance_key:
            cls._instance = cls()
            cls._instance_key = instance_key
        return cls._instance

    def _iter_existing_records(self, item_type: str):
        if not config.SAVE_DATA_PATH:
            return

        for file_type in ("jsonl", "json", "csv"):
            data_dir = pathlib.Path(config.SAVE_DATA_PATH) / "weibo" / file_type
            if not data_dir.exists():
                continue
            for path in data_dir.glob(f"*_{item_type}.*"):
                if not path.is_file():
                    continue
                try:
                    if path.suffix.lower() == ".jsonl":
                        with path.open("r", encoding="utf-8") as f:
                            for line in f:
                                line = line.strip()
                                if not line:
                                    continue
                                try:
                                    record = json.loads(line)
                                except json.JSONDecodeError:
                                    continue
                                if isinstance(record, dict):
                                    yield record
                    elif path.suffix.lower() == ".json":
                        with path.open("r", encoding="utf-8") as f:
                            payload = json.load(f)
                        if isinstance(payload, dict):
                            yield payload
                        elif isinstance(payload, list):
                            for record in payload:
                                if isinstance(record, dict):
                                    yield record
                    elif path.suffix.lower() == ".csv":
                        with path.open("r", encoding="utf-8-sig", newline="") as f:
                            for row in csv.DictReader(f):
                                if isinstance(row, dict):
                                    yield row
                except Exception as ex:
                    utils.logger.warning(f"[WeiboFileDedupCache] Skip unreadable file: {path}, err: {ex}")

    def ensure_loaded(self):
        if self._loaded:
            return

        for record in self._iter_existing_records("contents") or []:
            note_id = str(record.get("note_id", "")).strip()
            if note_id:
                self.content_ids.add(note_id)

        for record in self._iter_existing_records("comments") or []:
            comment_id = str(record.get("comment_id", "")).strip()
            if comment_id:
                self.comment_ids.add(comment_id)

        for record in self._iter_existing_records("creators") or []:
            user_id = str(record.get("user_id", "")).strip()
            if user_id:
                self.creator_ids.add(user_id)

        self._loaded = True
        utils.logger.info(
            "[WeiboFileDedupCache] loaded local ids: "
            f"contents={len(self.content_ids)}, comments={len(self.comment_ids)}, creators={len(self.creator_ids)}"
        )

    def seen_content(self, note_id: str) -> bool:
        self.ensure_loaded()
        return note_id in self.content_ids

    def seen_comment(self, comment_id: str) -> bool:
        self.ensure_loaded()
        return comment_id in self.comment_ids

    def seen_creator(self, user_id: str) -> bool:
        self.ensure_loaded()
        return user_id in self.creator_ids

    def mark_content(self, note_id: str):
        self.ensure_loaded()
        self.content_ids.add(note_id)

    def mark_comment(self, comment_id: str):
        self.ensure_loaded()
        self.comment_ids.add(comment_id)

    def mark_creator(self, user_id: str):
        self.ensure_loaded()
        self.creator_ids.add(user_id)


def calculate_number_of_files(file_store_path: str) -> int:
    """Calculate the prefix sorting number for data save files, supporting writing to different files for each run
    Args:
        file_store_path;
    Returns:
        file nums
    """
    if not os.path.exists(file_store_path):
        return 1
    try:
        return max([int(file_name.split("_")[0]) for file_name in os.listdir(file_store_path)]) + 1
    except ValueError:
        return 1


class WeiboCsvStoreImplement(AbstractStore):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.writer = AsyncFileWriter(platform="weibo", crawler_type=crawler_type_var.get())
        self.dedup_cache = WeiboFileDedupCache.get_instance()

    async def store_content(self, content_item: Dict):
        """
        Weibo content CSV storage implementation
        Args:
            content_item: note item dict

        Returns:

        """
        note_id = str(content_item.get("note_id", "")).strip()
        if note_id and self.dedup_cache.seen_content(note_id):
            return
        await self.writer.write_to_csv(item_type="contents", item=content_item)
        if note_id:
            self.dedup_cache.mark_content(note_id)

    async def store_comment(self, comment_item: Dict):
        """
        Weibo comment CSV storage implementation
        Args:
            comment_item: comment item dict

        Returns:

        """
        comment_id = str(comment_item.get("comment_id", "")).strip()
        if comment_id and self.dedup_cache.seen_comment(comment_id):
            return
        await self.writer.write_to_csv(item_type="comments", item=comment_item)
        if comment_id:
            self.dedup_cache.mark_comment(comment_id)

    async def store_creator(self, creator: Dict):
        """
        Weibo creator CSV storage implementation
        Args:
            creator:

        Returns:

        """
        user_id = str(creator.get("user_id", "")).strip()
        if user_id and self.dedup_cache.seen_creator(user_id):
            return
        await self.writer.write_to_csv(item_type="creators", item=creator)
        if user_id:
            self.dedup_cache.mark_creator(user_id)


class WeiboDbStoreImplement(AbstractStore):

    async def store_content(self, content_item: Dict):
        """
        Weibo content DB storage implementation
        Args:
            content_item: content item dict

        Returns:

        """
        note_id = int(content_item.get("note_id"))
        content_item["note_id"] = note_id
        async with get_session() as session:
            stmt = select(WeiboNote).where(WeiboNote.note_id == note_id)
            res = await session.execute(stmt)
            db_note = res.scalar_one_or_none()
            if db_note:
                db_note.last_modify_ts = utils.get_current_timestamp()
                for key, value in content_item.items():
                    if hasattr(db_note, key):
                        setattr(db_note, key, value)
            else:
                content_item["add_ts"] = utils.get_current_timestamp()
                content_item["last_modify_ts"] = utils.get_current_timestamp()
                db_note = WeiboNote(**content_item)
                session.add(db_note)
            await session.commit()

    async def store_comment(self, comment_item: Dict):
        """
        Weibo content DB storage implementation
        Args:
            comment_item: comment item dict

        Returns:

        """
        comment_id = int(comment_item.get("comment_id"))
        comment_item["comment_id"] = comment_id
        comment_item["note_id"] = int(comment_item.get("note_id", 0) or 0)
        comment_item["create_time"] = int(comment_item.get("create_time", 0) or 0)
        comment_item["comment_like_count"] = str(comment_item.get("comment_like_count", "0"))
        comment_item["sub_comment_count"] = str(comment_item.get("sub_comment_count", "0"))
        comment_item["parent_comment_id"] = str(comment_item.get("parent_comment_id", "0"))

        async with get_session() as session:
            stmt = select(WeiboNoteComment).where(WeiboNoteComment.comment_id == comment_id)
            res = await session.execute(stmt)
            db_comment = res.scalar_one_or_none()
            if db_comment:
                db_comment.last_modify_ts = utils.get_current_timestamp()
                for key, value in comment_item.items():
                    if hasattr(db_comment, key):
                        setattr(db_comment, key, value)
            else:
                comment_item["add_ts"] = utils.get_current_timestamp()
                comment_item["last_modify_ts"] = utils.get_current_timestamp()
                db_comment = WeiboNoteComment(**comment_item)
                session.add(db_comment)
            await session.commit()

    async def store_creator(self, creator: Dict):
        """
        Weibo creator DB storage implementation
        Args:
            creator:

        Returns:

        """
        user_id = int(creator.get("user_id"))
        creator["user_id"] = user_id
        async with get_session() as session:
            stmt = select(WeiboCreator).where(WeiboCreator.user_id == user_id)
            res = await session.execute(stmt)
            db_creator = res.scalar_one_or_none()
            if db_creator:
                db_creator.last_modify_ts = utils.get_current_timestamp()
                for key, value in creator.items():
                    if hasattr(db_creator, key):
                        setattr(db_creator, key, value)
            else:
                creator["add_ts"] = utils.get_current_timestamp()
                creator["last_modify_ts"] = utils.get_current_timestamp()
                db_creator = WeiboCreator(**creator)
                session.add(db_creator)
            await session.commit()


class WeiboJsonStoreImplement(AbstractStore):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.writer = AsyncFileWriter(platform="weibo", crawler_type=crawler_type_var.get())
        self.dedup_cache = WeiboFileDedupCache.get_instance()

    async def store_content(self, content_item: Dict):
        """
        content JSON storage implementation
        Args:
            content_item:

        Returns:

        """
        note_id = str(content_item.get("note_id", "")).strip()
        if note_id and self.dedup_cache.seen_content(note_id):
            return
        await self.writer.write_single_item_to_json(item_type="contents", item=content_item)
        if note_id:
            self.dedup_cache.mark_content(note_id)

    async def store_comment(self, comment_item: Dict):
        """
        comment JSON storage implementation
        Args:
            comment_item:

        Returns:

        """
        comment_id = str(comment_item.get("comment_id", "")).strip()
        if comment_id and self.dedup_cache.seen_comment(comment_id):
            return
        await self.writer.write_single_item_to_json(item_type="comments", item=comment_item)
        if comment_id:
            self.dedup_cache.mark_comment(comment_id)

    async def store_creator(self, creator: Dict):
        """
        creator JSON storage implementation
        Args:
            creator:

        Returns:

        """
        user_id = str(creator.get("user_id", "")).strip()
        if user_id and self.dedup_cache.seen_creator(user_id):
            return
        await self.writer.write_single_item_to_json(item_type="creators", item=creator)
        if user_id:
            self.dedup_cache.mark_creator(user_id)


class WeiboJsonlStoreImplement(AbstractStore):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.writer = AsyncFileWriter(platform="weibo", crawler_type=crawler_type_var.get())
        self.dedup_cache = WeiboFileDedupCache.get_instance()

    async def store_content(self, content_item: Dict):
        note_id = str(content_item.get("note_id", "")).strip()
        if note_id and self.dedup_cache.seen_content(note_id):
            return
        await self.writer.write_to_jsonl(item_type="contents", item=content_item)
        if note_id:
            self.dedup_cache.mark_content(note_id)

    async def store_comment(self, comment_item: Dict):
        comment_id = str(comment_item.get("comment_id", "")).strip()
        if comment_id and self.dedup_cache.seen_comment(comment_id):
            return
        await self.writer.write_to_jsonl(item_type="comments", item=comment_item)
        if comment_id:
            self.dedup_cache.mark_comment(comment_id)

    async def store_creator(self, creator: Dict):
        user_id = str(creator.get("user_id", "")).strip()
        if user_id and self.dedup_cache.seen_creator(user_id):
            return
        await self.writer.write_to_jsonl(item_type="creators", item=creator)
        if user_id:
            self.dedup_cache.mark_creator(user_id)


class WeiboSqliteStoreImplement(WeiboDbStoreImplement):
    """
    Weibo content SQLite storage implementation
    """
    pass


class WeiboMongoStoreImplement(AbstractStore):
    """Weibo MongoDB storage implementation"""

    def __init__(self):
        self.mongo_store = MongoDBStoreBase(collection_prefix="weibo")

    async def store_content(self, content_item: Dict):
        """
        Store Weibo content to MongoDB
        Args:
            content_item: Weibo content data
        """
        note_id = content_item.get("note_id")
        if not note_id:
            return

        await self.mongo_store.save_or_update(
            collection_suffix="contents",
            query={"note_id": note_id},
            data=content_item
        )
        utils.logger.info(f"[WeiboMongoStoreImplement.store_content] Saved note {note_id} to MongoDB")

    async def store_comment(self, comment_item: Dict):
        """
        Store comment to MongoDB
        Args:
            comment_item: Comment data
        """
        comment_id = comment_item.get("comment_id")
        if not comment_id:
            return

        await self.mongo_store.save_or_update(
            collection_suffix="comments",
            query={"comment_id": comment_id},
            data=comment_item
        )
        utils.logger.info(f"[WeiboMongoStoreImplement.store_comment] Saved comment {comment_id} to MongoDB")

    async def store_creator(self, creator_item: Dict):
        """
        Store creator information to MongoDB
        Args:
            creator_item: Creator data
        """
        user_id = creator_item.get("user_id")
        if not user_id:
            return

        await self.mongo_store.save_or_update(
            collection_suffix="creators",
            query={"user_id": user_id},
            data=creator_item
        )
        utils.logger.info(f"[WeiboMongoStoreImplement.store_creator] Saved creator {user_id} to MongoDB")


class WeiboExcelStoreImplement:
    """Weibo Excel storage implementation - Global singleton"""

    def __new__(cls, *args, **kwargs):
        from store.excel_store_base import ExcelStoreBase
        return ExcelStoreBase.get_instance(
            platform="weibo",
            crawler_type=crawler_type_var.get()
        )
