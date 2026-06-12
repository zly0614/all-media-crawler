#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""新华网搜索抓取脚本."""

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

import requests
import urllib3
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from requests.exceptions import SSLError
from urllib3.util.retry import Retry

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.base_site_crawler import BaseSiteCrawler, Article

SEARCH_PATTERN = (
    "https://so.news.cn/getNews?lang={lang}&curPage={page}"
    "&searchFields={only_title}&sortField={by_relativity}&keyword={keyword}"
)
DEFAULT_LANGUAGE = "cn"
DEFAULT_MAX_PAGES = 50
DEFAULT_ONLY_TITLE = 0
DEFAULT_BY_RELATIVITY = 0
DEFAULT_SEARCH_PAGE_SIZE = 10

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36",
]


class NewsCnCrawler(BaseSiteCrawler):
    source_domain = "news.cn"
    source_name = "新华网"
    default_fetch_mode = "news_cn_requests"
    default_search_page_size = DEFAULT_SEARCH_PAGE_SIZE

    def __init__(self) -> None:
        super().__init__()
        self._scraper: Any = None

    # -- session & cloudscraper setup -----------------------------------------

    def make_session(self) -> requests.Session:
        session = requests.Session()
        retry = Retry(
            total=3,
            backoff_factor=0.8,
            status_forcelist=(403, 408, 429, 500, 502, 503, 504),
            allowed_methods=frozenset(["GET", "HEAD", "OPTIONS"]),
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=20, pool_maxsize=20)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        return session

    @staticmethod
    def _maybe_cloudscraper():
        try:
            import cloudscraper  # type: ignore
            return cloudscraper.create_scraper(
                browser={"browser": "chrome", "platform": "windows", "mobile": False}
            )
        except Exception:
            return None

    @staticmethod
    def _load_cookie_text(args: argparse.Namespace) -> str:
        if str(args.cookie).strip():
            return str(args.cookie).strip()
        if str(args.cookie_file).strip():
            try:
                return Path(str(args.cookie_file)).read_text(encoding="utf-8").strip()
            except Exception:
                return ""
        return ""

    @staticmethod
    def _apply_cookie_to_session(session: requests.Session, cookie_text: str) -> None:
        if cookie_text:
            session.headers.update({"Cookie": cookie_text})

    # -- warm-up: cookie + cloudscraper + search page visit -------------------

    def warm_up_session(self, session: requests.Session, args: argparse.Namespace) -> None:
        self._scraper = self._maybe_cloudscraper()
        cookie_text = self._load_cookie_text(args)
        self._apply_cookie_to_session(session, cookie_text)
        if self._scraper is not None and cookie_text:
            try:
                self._scraper.headers.update({"Cookie": cookie_text})
            except Exception:
                pass

        # visit search homepage
        self._request_with_fallback(
            session=session,
            url="https://so.news.cn/",
            timeout=args.timeout,
            headers=self._html_page_headers(),
        )

    # -- HTTP with cloudscraper/SSL fallback ----------------------------------

    def _request_with_fallback(
        self, session: requests.Session, url: str, timeout: int,
        headers: dict[str, str],
    ) -> Optional[requests.Response]:
        try:
            response = session.get(url, headers=headers, timeout=timeout,
                                   allow_redirects=True)
            if response.status_code < 400:
                return response
            raise RuntimeError(f"HTTP {response.status_code}")
        except SSLError:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            try:
                response = session.get(url, headers=headers, timeout=timeout,
                                       allow_redirects=True, verify=False)
                if response.status_code < 400:
                    return response
            except Exception:
                pass
        except Exception:
            pass

        if self._scraper is not None:
            try:
                response = self._scraper.get(url, headers=headers, timeout=timeout)
                if response.status_code < 400:
                    return response
            except Exception:
                pass
        return None

    def fetch_html(self, session: requests.Session, url: str,
                   timeout: int, encoding: str = "utf-8") -> Optional[str]:
        response = self._request_with_fallback(
            session=session,
            url=url,
            timeout=timeout,
            headers=self._html_page_headers(),
        )
        if response is None:
            return None
        header_encoding = response.encoding if hasattr(response, "encoding") else None
        return self.decode_html(response.content, preferred=encoding,
                                header_encoding=header_encoding)

    @staticmethod
    def _html_page_headers() -> dict[str, str]:
        return {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;"
                      "q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate, br, zstd",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "DNT": "1",
            "Priority": "u=1, i",
            "Referer": "https://so.news.cn/",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "sec-ch-ua": '"Chromium";v="146", "Not-A.Brand";v="24", "Google Chrome";v="146"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
        }

    @staticmethod
    def _search_api_headers() -> dict[str, str]:
        return {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate, br, zstd",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "DNT": "1",
            "Priority": "u=1, i",
            "Referer": "https://so.news.cn/",
            "Connection": "keep-alive",
            "sec-ch-ua": '"Chromium";v="146", "Not-A.Brand";v="24", "Google Chrome";v="146"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-origin",
            "X-Requested-With": "XMLHttpRequest",
        }

    # -- force_recrawl --------------------------------------------------------

    def load_existing_state(self, topic: str, args: argparse.Namespace):
        if getattr(args, "force_recrawl", False):
            return [], [], set(), set(), set()
        return super().load_existing_state(topic, args)

    # -- search API -----------------------------------------------------------

    def discover_items(
        self, session: requests.Session, query: str, page: int, args: argparse.Namespace
    ) -> tuple[list[dict[str, Any]], int, int]:
        language = getattr(args, "language", DEFAULT_LANGUAGE)
        only_title = getattr(args, "only_title", DEFAULT_ONLY_TITLE)
        by_relativity = getattr(args, "by_relativity", DEFAULT_BY_RELATIVITY)

        url = SEARCH_PATTERN.format(
            lang=language,
            page=page,
            only_title=only_title,
            by_relativity=by_relativity,
            keyword=requests.utils.quote(query),
        )
        response = self._request_with_fallback(
            session=session,
            url=url,
            timeout=args.timeout,
            headers=self._search_api_headers(),
        )
        if response is None:
            raise RuntimeError("search response is empty")
        data = json.loads(self.decode_html(response.content, preferred="utf-8",
                                            header_encoding=response.encoding))
        content = data.get("content") or {}
        if not isinstance(content, dict):
            content = {}
        items = content.get("results") or []
        if not isinstance(items, list):
            items = []
        total_pages = int(content.get("pageCount") or 0)
        total_results = int(content.get("resultCount") or 0)
        return items, total_pages, total_results

    # -- item helpers ---------------------------------------------------------

    def extract_item_url(self, item: dict[str, Any]) -> str:
        return self.clean_text(str(item.get("url") or ""))

    def is_article_url(self, url: str) -> bool:
        value = (url or "").strip().lower()
        return value.startswith("https://www.news.cn/") or \
               value.startswith("http://www.news.cn/")

    @staticmethod
    def _decode_title(text: str) -> str:
        import html
        value = html.unescape(text or "")
        value = re.sub(r"<.*?>", "", value)
        value = value.replace("\xa0", " ").replace("&nbsp", " ").replace(";", " ")
        return BaseSiteCrawler.clean_text(value)

    def extract_item_title(self, item: dict[str, Any]) -> str:
        return self._decode_title(str(item.get("title") or ""))

    # -- content extraction ---------------------------------------------------

    @staticmethod
    def _is_news_page(soup: BeautifulSoup) -> bool:
        return soup.find("div", id="detail") is not None

    @staticmethod
    def _extract_time(soup: BeautifulSoup) -> str:
        candidates: list[str] = []
        for tag in soup.select(
            "meta[property='article:published_time'], "
            "meta[name='publishdate'], meta[name='pubdate'], "
            "meta[name='PubDate']"
        ):
            value = BaseSiteCrawler.clean_text(tag.get("content", ""))
            if value:
                candidates.append(value)
        text = soup.get_text(" ", strip=True)
        match = re.search(
            r"(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}(?:日)?"
            r"(?:\s+\d{1,2}:\d{1,2}(?::\d{1,2})?)?)",
            text,
        )
        if match:
            candidates.append(match.group(1))
        return candidates[0] if candidates else datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def extract_article_content(self, html_text: str,
                                base_url: str) -> Optional[dict[str, Any]]:
        soup = BeautifulSoup(html_text, "html.parser")
        if not self._is_news_page(soup):
            return None

        title = ""
        if soup.title and soup.title.text:
            title = self.clean_text(soup.title.text)
        if not title:
            h1 = soup.find("h1")
            if h1:
                title = self.clean_text(h1.get_text(" ", strip=True))
        title = re.sub(r"\s*[-|_]+\s*(新华网|新华全媒|新华财经).*$", "", title).strip() or "无标题"
        if self.is_video_or_live_title(title):
            return None

        detail = soup.find("div", id="detail")
        paragraphs: list[str] = []
        if detail:
            paragraphs = [self.clean_text(p.get_text(" ", strip=True))
                          for p in detail.find_all("p")]
            paragraphs = [p for p in paragraphs if p]

        if not paragraphs:
            paragraphs = [self.clean_text(p.get_text(" ", strip=True))
                          for p in soup.find_all("p")]
            paragraphs = [p for p in paragraphs if len(p) >= 20]

        full_text = "\n".join(paragraphs).strip()
        if len(full_text) < 120:
            return None

        return {
            "title": title,
            "published_date": self._extract_time(soup),
            "full_text": full_text,
            "images": self.extract_images(soup, base_url),
        }


def main() -> None:
    BaseSiteCrawler.setup_stdout_encoding()
    parser = argparse.ArgumentParser(description="新华网搜索抓取脚本")
    parser.add_argument("--query", required=True, help="搜索关键词")
    parser.add_argument("--topic", default="", help="主题名称")
    parser.add_argument("--limit", type=int, default=50, help="目标抓取文章数")
    parser.add_argument("--timeout", type=int, default=30, help="请求超时秒数")
    parser.add_argument("--delay-ms", type=int, default=900, help="抓取间隔毫秒")
    parser.add_argument("--crawl-all-pages", action="store_true", help="遍历所有存在的页码")
    parser.add_argument("--output-root", default="", help="统一输出根目录")
    parser.add_argument("--output-subdir", default="", help="输出根目录下的附加子目录")
    parser.add_argument("--language", default=DEFAULT_LANGUAGE, help="搜索语言，默认 cn")
    parser.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES, help="最大搜索页数")
    parser.add_argument("--only-title", type=int, default=DEFAULT_ONLY_TITLE, help="searchFields 参数")
    parser.add_argument("--by-relativity", type=int, default=DEFAULT_BY_RELATIVITY, help="sortField 参数")
    parser.add_argument("--cookie", default="", help="搜索请求使用的 Cookie 字符串")
    parser.add_argument("--cookie-file", default="", help="Cookie 文件路径")
    parser.add_argument("--force-recrawl", action="store_true", help="忽略现有输出，按全新任务重新抓取")
    raise SystemExit(NewsCnCrawler().run(parser.parse_args()))


if __name__ == "__main__":
    main()
