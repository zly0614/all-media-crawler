#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""搜狐搜索抓取脚本."""

from __future__ import annotations

import argparse
import random
import re
import string
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import requests
import urllib3
from bs4 import BeautifulSoup
from requests.exceptions import SSLError

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.base_site_crawler import BaseSiteCrawler, Article

DEFAULT_SEARCH_PAGE_SIZE = 10
DEFAULT_MAX_PAGES = 300
SOHU_SEARCH_API = "https://odin.sohu.com/odin/api/search/blockdata"

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36",
]


class SohuCrawler(BaseSiteCrawler):
    source_domain = "sohu.com"
    source_name = "搜狐"
    default_fetch_mode = "sohu_browser_search"
    default_search_page_size = DEFAULT_SEARCH_PAGE_SIZE

    def warm_up_session(self, session: requests.Session, args: argparse.Namespace) -> None:
        url = f"https://search.sohu.com/?keyword={quote(args.query)}"
        headers = self.browser_headers(
            "text/html,application/xhtml+xml,application/xml;"
            "q=0.9,image/avif,image/webp,*/*;q=0.8"
        )
        try:
            session.get(url, headers=headers, timeout=args.timeout, allow_redirects=True)
        except Exception:
            pass

    # -- search API ----------------------------------------------------------

    @staticmethod
    def _sohu_api_headers(query: str) -> dict[str, str]:
        headers = BaseSiteCrawler.browser_headers("application/json, text/plain, */*",
                                                   referer="https://search.sohu.com/")
        headers.update({
            "Content-Type": "application/json",
            "Origin": "https://search.sohu.com",
            "Referer": f"https://search.sohu.com/?keyword={quote(query)}",
            "sec-ch-ua": '"Chromium";v="146", "Not-A.Brand";v="24", "Google Chrome";v="146"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-site",
        })
        return headers

    @staticmethod
    def _make_trace_id(prefix: str = "") -> str:
        millis = str(int(time.time() * 1000))
        suffix = "".join(random.choices(string.ascii_letters + string.digits, k=6))
        return f"{millis}{prefix}{suffix}"

    def discover_items(
        self, session: requests.Session, query: str, page: int, args: argparse.Namespace
    ) -> tuple[list[dict[str, Any]], int, int]:
        pv_id = self._make_trace_id()
        per_page_limit = getattr(args, "per_page_limit", 10)
        payload = {
            "pvId": pv_id,
            "pageId": self._make_trace_id(),
            "mainContent": {"productId": 1163, "productType": 13,
                            "secureScore": 100, "categoryId": 47},
            "resourceList": [
                {
                    "tplCompKey": "news-list",
                    "content": {
                        "productId": "20001",
                        "productType": "107",
                        "page": str(page),
                        "size": str(per_page_limit),
                        "spm": "smpc.csrpage.news-list",
                        "requestId": self._make_trace_id(),
                    },
                    "context": {
                        "keyword": query,
                        "terminalType": "pc",
                        "domain": "sohu",
                        "queryType": "outside",
                    },
                }
            ],
        }
        response = session.post(
            SOHU_SEARCH_API,
            headers=self._sohu_api_headers(query),
            json=payload,
            timeout=args.timeout,
        )
        response.raise_for_status()
        data = response.json()
        news_list = ((data.get("data") or {}).get("news-list") or {}).get("list") or []
        if not isinstance(news_list, list):
            news_list = []

        found: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in news_list:
            if not isinstance(item, dict):
                continue
            href = self.clean_text(str(item.get("url") or ""))
            title = self.clean_text(str(item.get("title") or ""))
            if not self.is_article_url(href):
                continue
            if self.is_video_or_live_url(href):
                continue
            if href in seen:
                continue
            seen.add(href)
            found.append({"url": href, "title": title})

        detected_pages = page + 1 if len(news_list) >= per_page_limit else page
        return found, detected_pages, len(news_list)

    # -- item helpers --------------------------------------------------------

    def extract_item_url(self, item: dict[str, Any]) -> str:
        return self.clean_text(str(item.get("url") or ""))

    def is_article_url(self, url: str) -> bool:
        value = self.clean_text(url).lower()
        if not value.startswith("http"):
            return False
        return bool(re.match(r"https?://(?:www\.)?sohu\.com/a/\d+_", value))

    # -- HTTP fetch with SSL fallback ----------------------------------------

    def fetch_html(self, session: requests.Session, url: str,
                   timeout: int, encoding: str = "utf-8") -> Optional[str]:
        """Sohu pages sometimes have SSL issues — fallback to verify=False."""
        headers = self.browser_headers(
            "text/html,application/xhtml+xml,application/xml;"
            "q=0.9,image/avif,image/webp,*/*;q=0.8"
        )
        headers.update({
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
        })
        try:
            response = session.get(url, headers=headers, timeout=timeout,
                                   allow_redirects=True)
            if response.status_code >= 400:
                raise RuntimeError(f"HTTP {response.status_code}")
            header_encoding = response.encoding if hasattr(response, "encoding") else None
            return self.decode_html(response.content, preferred=encoding,
                                    header_encoding=header_encoding)
        except SSLError:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            try:
                response = session.get(url, headers=headers, timeout=timeout,
                                       allow_redirects=True, verify=False)
                if response.status_code >= 400:
                    return None
                header_encoding = response.encoding if hasattr(response, "encoding") else None
                return self.decode_html(response.content, preferred=encoding,
                                        header_encoding=header_encoding)
            except Exception:
                return None
        except Exception:
            return None

    # -- content extraction --------------------------------------------------

    @staticmethod
    def _extract_time(soup: BeautifulSoup) -> str:
        candidates: list[str] = []
        for tag in soup.select(
            "meta[property='article:published_time'], "
            "meta[name='publishdate'], meta[name='pubdate'], "
            "meta[itemprop='datePublished']"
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
        return candidates[0] if candidates else datetime.now().strftime("%Y-%m-%d")

    def extract_article_content(self, html_text: str,
                                base_url: str) -> Optional[dict[str, Any]]:
        soup = BeautifulSoup(html_text, "html.parser")

        h1 = soup.find("h1")
        title = self.clean_text(h1.get_text(" ", strip=True) if h1 else "")
        if not title:
            title = self.clean_text(soup.title.get_text(" ", strip=True)
                                    if soup.title else "")
        title = re.sub(r"\s*[-|_]+\s*搜狐.*$", "", title).strip()
        if not title or self.is_video_or_live_title(title):
            return None

        for bad in soup(["script", "style", "noscript", "iframe",
                         "header", "footer", "nav", "aside"]):
            bad.extract()

        selectors = [
            "article", ".article", ".article-main", ".text",
            ".article-content", ".content", "#mp-editor", ".sohu-article",
        ]
        container = None
        for sel in selectors:
            node = soup.select_one(sel)
            if node:
                text = self.clean_text(node.get_text(" ", strip=True))
                if len(text) > 120:
                    container = node
                    break

        if container is None:
            paragraphs = [self.clean_text(p.get_text(" ", strip=True))
                          for p in soup.find_all("p")]
            paragraphs = [p for p in paragraphs if len(p) >= 20]
            full_text = "\n".join(paragraphs).strip()
            images = self.extract_images(soup, base_url, max_images=20)
        else:
            paragraphs = [self.clean_text(p.get_text(" ", strip=True))
                          for p in container.find_all("p")]
            paragraphs = [p for p in paragraphs if p]
            if not paragraphs:
                paragraphs = [self.clean_text(container.get_text(" ", strip=True))]
            full_text = "\n".join(paragraphs).strip()
            images = self.extract_images(container, base_url, max_images=20)

        if len(full_text) < 120:
            return None

        author = self.clean_text(
            (soup.select_one('meta[name="author"]') or {}).get("content", "")
        ) or "unknown"
        return {
            "title": title,
            "published_date": self._extract_time(soup),
            "full_text": full_text,
            "images": images,
            "author": author,
        }

    # -- main loop override? no, use base class run() --


def main() -> None:
    BaseSiteCrawler.setup_stdout_encoding()
    parser = argparse.ArgumentParser(description="搜狐搜索抓取脚本")
    parser.add_argument("--query", required=True, help="搜索关键词")
    parser.add_argument("--topic", default="", help="主题名称")
    parser.add_argument("--limit", type=int, default=50, help="目标抓取文章数")
    parser.add_argument("--timeout", type=int, default=30, help="请求超时秒数")
    parser.add_argument("--delay-ms", type=int, default=900, help="抓取间隔毫秒")
    parser.add_argument("--crawl-all-pages", action="store_true", help="遍历所有存在的页码")
    parser.add_argument("--output-root", default="", help="统一输出根目录")
    parser.add_argument("--output-subdir", default="", help="输出根目录下的附加子目录")
    parser.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES, help="最大搜索页数")
    parser.add_argument("--per-page-limit", type=int, default=10, help="每页候选链接上限")
    raise SystemExit(SohuCrawler().run(parser.parse_args()))


if __name__ == "__main__":
    main()
