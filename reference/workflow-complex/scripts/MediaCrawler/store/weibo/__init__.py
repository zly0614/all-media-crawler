# -*- coding: utf-8 -*-
# Copyright (c) 2025 relakkes@gmail.com
#
# This file is part of MediaCrawler project.
# Repository: https://github.com/NanmiCoder/MediaCrawler/blob/main/store/weibo/__init__.py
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
# @Author  : relakkes@gmail.com
# @Time    : 2024/1/14 21:34
# @Desc    :

import re
from typing import Dict, List

from var import source_keyword_var

from .weibo_store_media import *
from ._store_impl import *


def _extract_struct_titles(items) -> List[str]:
    titles: List[str] = []
    if not isinstance(items, list):
        return titles
    for item in items:
        if not isinstance(item, dict):
            continue
        for key in ("topic_title", "title", "url_title", "page_title", "short_url"):
            value = item.get(key)
            if isinstance(value, str):
                text = value.strip()
                if text and text not in titles:
                    titles.append(text)
    return titles


def _extract_note_image_urls(mblog: Dict) -> List[str]:
    images: List[str] = []
    pics = mblog.get("pics")
    if not isinstance(pics, list):
        return images
    for pic in pics:
        url = ""
        if isinstance(pic, str):
            url = pic.strip()
        elif isinstance(pic, dict):
            for key in ("large", "original", "url"):
                value = pic.get(key)
                if isinstance(value, dict):
                    url = str(value.get("url", "")).strip()
                elif isinstance(value, str):
                    url = value.strip()
                if url:
                    break
        if url and url not in images:
            images.append(url)
    return images


def _looks_like_video_or_live(page_info: Dict) -> bool:
    if not isinstance(page_info, dict) or not page_info:
        return False
    text_parts: List[str] = []
    for key in ("type", "object_type", "page_title", "page_desc", "tips", "content1", "content2"):
        value = page_info.get(key)
        if isinstance(value, str) and value.strip():
            text_parts.append(value.strip().lower())
    joined = " ".join(text_parts)
    if any(token in joined for token in ("video", "live", "直播", "回放", "视频", "短片", "放映厅")):
        return True

    media_info = page_info.get("media_info")
    if isinstance(media_info, dict):
        if any(media_info.get(key) for key in ("stream_url", "h5_url", "mp4_hd_url", "mp4_sd_url", "mp4_720p_mp4", "playback_list")):
            return True

    page_pic = page_info.get("page_pic")
    if isinstance(page_pic, dict) and any(page_pic.get(key) for key in ("url", "width", "height")):
        # page_info + page_pic without pics usually points to video/card content rather than image-note posts
        return True

    return False


def should_store_weibo_note(note_item: Dict) -> bool:
    if not isinstance(note_item, dict):
        return False
    mblog: Dict = note_item.get("mblog") or {}
    image_urls = _extract_note_image_urls(mblog)
    if not image_urls:
        return False
    if _looks_like_video_or_live(mblog.get("page_info") or {}):
        return False
    return True


class WeibostoreFactory:
    STORES = {
        "csv": WeiboCsvStoreImplement,
        "db": WeiboDbStoreImplement,
        "postgres": WeiboDbStoreImplement,
        "json": WeiboJsonStoreImplement,
        "jsonl": WeiboJsonlStoreImplement,
        "sqlite": WeiboSqliteStoreImplement,
        "mongodb": WeiboMongoStoreImplement,
        "excel": WeiboExcelStoreImplement,
    }

    @staticmethod
    def create_store() -> AbstractStore:
        store_class = WeibostoreFactory.STORES.get(config.SAVE_DATA_OPTION)
        if not store_class:
            raise ValueError("[WeibotoreFactory.create_store] Invalid save option only supported csv or db or json or sqlite or mongodb or excel ...")
        return store_class()


async def batch_update_weibo_notes(note_list: List[Dict]):
    """
    Batch update weibo notes
    Args:
        note_list:

    Returns:

    """
    if not note_list:
        return
    for note_item in note_list:
        await update_weibo_note(note_item)


async def update_weibo_note(note_item: Dict):
    """
    Update weibo note
    Args:
        note_item:

    Returns:

    """
    if not note_item:
        return

    mblog: Dict = note_item.get("mblog") or {}
    if not should_store_weibo_note(note_item):
        note_id = str(mblog.get("id", "")).strip()
        utils.logger.info(f"[store.weibo.update_weibo_note] Skip non-image-text weibo note id:{note_id}")
        return
    user_info: Dict = mblog.get("user")
    note_id = mblog.get("id")
    content_text = mblog.get("text")
    clean_text = re.sub(r"<.*?>", "", content_text)
    image_urls = _extract_note_image_urls(mblog)
    save_content_item = {
        # Weibo information
        "note_id": note_id,
        "content": clean_text,
        "create_time": utils.rfc2822_to_timestamp(mblog.get("created_at")),
        "create_date_time": str(utils.rfc2822_to_china_datetime(mblog.get("created_at"))),
        "liked_count": str(mblog.get("attitudes_count", 0)),
        "comments_count": str(mblog.get("comments_count", 0)),
        "shared_count": str(mblog.get("reposts_count", 0)),
        "last_modify_ts": utils.get_current_timestamp(),
        "note_url": f"https://m.weibo.cn/detail/{note_id}",
        "ip_location": mblog.get("region_name", "").replace("发布于 ", ""),

        # User information
        "user_id": str(user_info.get("id")),
        "nickname": user_info.get("screen_name", ""),
        "gender": user_info.get("gender", ""),
        "profile_url": user_info.get("profile_url", ""),
        "avatar": user_info.get("profile_image_url", ""),
        "verified": bool(user_info.get("verified", False)),
        "verified_type": str(user_info.get("verified_type", "")),
        "verified_reason": user_info.get("verified_reason", ""),
        "verified_reason_url": user_info.get("verified_reason_url", ""),
        "user_description": user_info.get("description", ""),
        "official_topic_titles": _extract_struct_titles(mblog.get("topic_struct")),
        "official_url_titles": _extract_struct_titles(mblog.get("url_struct")),
        "image_urls": ",".join(image_urls),
        "media_type": "image_text",
        "source_keyword": source_keyword_var.get(),
    }
    utils.logger.info(f"[store.weibo.update_weibo_note] weibo note id:{note_id}, title:{save_content_item.get('content')[:24]} ...")
    await WeibostoreFactory.create_store().store_content(content_item=save_content_item)


async def batch_update_weibo_note_comments(note_id: str, comments: List[Dict]):
    """
    Batch update weibo note comments
    Args:
        note_id:
        comments:

    Returns:

    """
    if not comments:
        return
    for comment_item in comments:
        await update_weibo_note_comment(note_id, comment_item)


async def update_weibo_note_comment(note_id: str, comment_item: Dict):
    """
    Update weibo note comment
    Args:
        note_id: weibo note id
        comment_item: weibo comment item

    Returns:

    """
    if not comment_item or not note_id:
        return
    comment_id = str(comment_item.get("id"))
    user_info: Dict = comment_item.get("user")
    content_text = comment_item.get("text")
    clean_text = re.sub(r"<.*?>", "", content_text)
    save_comment_item = {
        "comment_id": comment_id,
        "create_time": utils.rfc2822_to_timestamp(comment_item.get("created_at")),
        "create_date_time": str(utils.rfc2822_to_china_datetime(comment_item.get("created_at"))),
        "note_id": note_id,
        "content": clean_text,
        "sub_comment_count": str(comment_item.get("total_number", 0)),
        "comment_like_count": str(comment_item.get("like_count", 0)),
        "last_modify_ts": utils.get_current_timestamp(),
        "ip_location": comment_item.get("source", "").replace("来自", ""),
        "parent_comment_id": comment_item.get("rootid", ""),

        # User information
        "user_id": str(user_info.get("id")),
        "nickname": user_info.get("screen_name", ""),
        "gender": user_info.get("gender", ""),
        "profile_url": user_info.get("profile_url", ""),
        "avatar": user_info.get("profile_image_url", ""),
    }
    utils.logger.info(f"[store.weibo.update_weibo_note_comment] Weibo note comment: {comment_id}, content: {save_comment_item.get('content', '')[:24]} ...")
    await WeibostoreFactory.create_store().store_comment(comment_item=save_comment_item)


async def update_weibo_note_image(picid: str, pic_content, extension_file_name):
    """
    Save weibo note image to local
    Args:
        picid:
        pic_content:
        extension_file_name:

    Returns:

    """
    await WeiboStoreImage().store_image({"pic_id": picid, "pic_content": pic_content, "extension_file_name": extension_file_name})


async def save_creator(user_id: str, user_info: Dict):
    """
    Save creator information to local
    Args:
        user_id:
        user_info:

    Returns:

    """
    local_db_item = {
        'user_id': user_id,
        'nickname': user_info.get('screen_name'),
        'gender': 'Female' if user_info.get('gender') == "f" else 'Male',
        'avatar': user_info.get('avatar_hd'),
        'desc': user_info.get('description'),
        'verified': bool(user_info.get('verified', False)),
        'verified_type': str(user_info.get('verified_type', "")),
        'verified_reason': user_info.get('verified_reason', ""),
        'ip_location': user_info.get("source", "").replace("来自", ""),
        'follows': user_info.get('follow_count', ''),
        'fans': user_info.get('followers_count', ''),
        'tag_list': '',
        "last_modify_ts": utils.get_current_timestamp(),
    }
    utils.logger.info(f"[store.weibo.save_creator] creator:{local_db_item}")
    await WeibostoreFactory.create_store().store_creator(local_db_item)
