#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""中国农网搜索抓取脚本."""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.base_site_crawler import BaseSiteCrawler, Article

FARMER_SEARCH_API = "https://api.farmer.com.cn/search/index/Search/esSearch/"
DEFAULT_SEARCH_PAGE_SIZE = 10

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36",
]


class FarmerCrawler(BaseSiteCrawler):
    source_domain = "farmer.com.cn"
    source_name = "中国农网"
    default_fetch_mode = "farmer_api"
    default_search_page_size = DEFAULT_SEARCH_PAGE_SIZE

    # -- session (POST allowed for search API) --------------------------------

    def make_session(self) -> requests.Session:
        session = requests.Session()
        retry = Retry(
            total=3,
            backoff_factor=0.8,
            status_forcelist=(403, 408, 429, 500, 502, 503, 504),
            allowed_methods=frozenset(["GET", "HEAD", "OPTIONS", "POST"]),
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=20, pool_maxsize=20)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        return session

    # -- simplified decode_html (trust utf-8, no scoring) ----------------------

    def decode_html(self, raw: bytes, preferred: str = "utf-8",
                    header_encoding: Optional[str] = None) -> str:
        trusted = [header_encoding, self.detect_meta_charset(raw), preferred]
        if any(
            (enc or "").strip().lower().replace("_", "-") in {"utf-8", "utf8"}
            for enc in trusted
        ):
            try:
                return raw.decode("utf-8", errors="replace")
            except Exception:
                pass
        return raw.decode(preferred or "utf-8", errors="replace")

    # -- search API (POST form-encoded) ---------------------------------------

    def discover_items(
        self, session: requests.Session, query: str, page: int, args: argparse.Namespace
    ) -> tuple[list[dict[str, Any]], int, int]:
        headers = self.browser_headers(
            "application/json, text/javascript, */*; q=0.01",
            referer="https://www.farmer.com.cn/",
        )
        headers.update({"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"})
        response = session.post(
            FARMER_SEARCH_API,
            headers=headers,
            data={
                "search": query,
                "sort": getattr(args, "sort", "issueTime"),
                "condid": getattr(args, "condid", ""),
                "page": str(max(page - 1, 0)),
            },
            timeout=args.timeout,
        )
        response.raise_for_status()
        data = response.json()
        items = data.get("data") or []
        if not isinstance(items, list):
            items = []
        total_pages = int(data.get("last_page") or 0)
        total_results = int(data.get("total") or 0)
        return items, total_pages, total_results

    # -- item helpers ---------------------------------------------------------

    def extract_item_url(self, item: dict[str, Any]) -> str:
        return self.clean_text(str(item.get("url") or ""))

    def extract_item_title(self, item: dict[str, Any]) -> str:
        return self.clean_text(str(item.get("ovtitle") or item.get("title") or ""))

    def is_article_url(self, url: str) -> bool:
        value = self.clean_text(url).lower()
        if not value.startswith("http"):
            return False
        host = (urlparse(value).hostname or "").lower()
        if host not in {"www.farmer.com.cn", "farmer.com.cn"}:
            return False
        path = urlparse(value).path or ""
        if "/wap_" in path:
            return False
        return bool(re.search(r"/\d{4}/\d{2}/\d{2}/\d+\.html$", path))

    # -- content extraction ---------------------------------------------------

    def extract_article_content(self, html_text: str,
                                base_url: str) -> Optional[dict[str, Any]]:
        soup = BeautifulSoup(html_text, "html.parser")

        h1 = soup.find("h1")
        title = self.clean_text(h1.get_text(" ", strip=True) if h1 else "")
        if not title:
            title = self.clean_text(soup.title.get_text(" ", strip=True)
                                    if soup.title else "")
            title = re.sub(r"\s*-\s*中国农网\s*$", "", title).strip()
        if not title or self.is_video_or_live_title(title):
            return None

        container = soup.select_one("div.leftContent")
        if container is None:
            return None

        paragraphs: list[str] = []
        for block in container.select("div.textList p"):
            text = self.clean_text(block.get_text(" ", strip=True))
            if text:
                paragraphs.append(text)
        if len(paragraphs) < 2:
            for block in container.find_all("p"):
                text = self.clean_text(block.get_text(" ", strip=True))
                if len(text) >= 20:
                    paragraphs.append(text)

        full_text = "\n".join(paragraphs).strip()
        if len(full_text) < 120:
            return None

        # extra image filters specific to farmer.com.cn
        def _farmer_img_filter(src: str) -> bool:
            s = src.lower()
            return not any(t in s for t in ["/public/newnongwang/images/",
                                             "logo", "位图", "字体"])

        images = self.extract_images(container, base_url, max_images=20)
        images = [img for img in images if _farmer_img_filter(img)]

        author = self.clean_text(
            (soup.select_one('meta[name="author"]') or {}).get("content", "")
        ) or "unknown"
        source_name = self.clean_text(
            (soup.select_one('meta[name="source"]') or {}).get("content", "")
        ) or "中国农网"
        published_date = self.clean_text(
            (soup.select_one('meta[name="publishdate"]') or {}).get("content", "")
        ) or datetime.now().strftime("%Y-%m-%d")
        return {
            "title": title,
            "published_date": published_date,
            "full_text": full_text,
            "images": images,
            "author": author,
            "source_name": source_name,
        }


def main() -> None:
    BaseSiteCrawler.setup_stdout_encoding()
    parser = argparse.ArgumentParser(description="中国农网搜索抓取脚本")
    parser.add_argument("--query", required=True, help="搜索关键词")
    parser.add_argument("--topic", default="", help="主题名称")
    parser.add_argument("--limit", type=int, default=50, help="目标抓取文章数")
    parser.add_argument("--timeout", type=int, default=30, help="请求超时秒数")
    parser.add_argument("--delay-ms", type=int, default=900, help="抓取间隔毫秒")
    parser.add_argument("--crawl-all-pages", action="store_true", help="遍历所有存在的页码")
    parser.add_argument("--output-root", default="", help="统一输出根目录")
    parser.add_argument("--output-subdir", default="", help="输出根目录下的附加子目录")
    parser.add_argument("--max-pages", type=int, default=300, help="最大搜索页数")
    parser.add_argument("--sort", default="issueTime", help="搜索排序字段")
    parser.add_argument("--condid", default="", help="搜索字段范围")
    raise SystemExit(FarmerCrawler().run(parser.parse_args()))


if __name__ == "__main__":
    main()
