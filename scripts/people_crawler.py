#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""人民网关键词搜索抓取脚本."""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote, urlencode, urljoin

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.base_site_crawler import BaseSiteCrawler, Article

PEOPLE_SEARCH_API = "http://search.people.cn/search-platform/front/search"
PEOPLE_DETAIL_API = "https://api-app.people.cn/api/v2/articles/detail/{article_id}"
DEFAULT_SEARCH_PAGE_SIZE = 10

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
]


class PeopleCrawler(BaseSiteCrawler):
    source_domain = "people.com.cn"
    source_name = "人民网"
    default_fetch_mode = "people_front_search"
    default_search_page_size = DEFAULT_SEARCH_PAGE_SIZE

    # These override the base class versions to match people.com.cn specifics.
    # is_video_or_live_url includes "type=video" which people search uses.
    @staticmethod
    def is_video_or_live_url(url: str) -> bool:
        u = (url or "").lower()
        tokens = ["/video", "video.", "type=video", "/live", "live.",
                   "zhibo", "shipin", "vplay", "player"]
        return any(t in u for t in tokens)

    @staticmethod
    def normalize_query_text(text: str) -> str:
        return re.sub(r"\s+", "", (text or "").strip().lower())

    @staticmethod
    def query_matches_text(query: str, text: str) -> bool:
        q = PeopleCrawler.normalize_query_text(query)
        if not q:
            return True
        return q in PeopleCrawler.normalize_query_text(text)

    # -- session (curl fallback for JSON) -------------------------------------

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

    def _fetch_json_via_curl(self, url: str, timeout: int,
                             params: Optional[dict[str, object]] = None) -> dict[str, object]:
        curl_bin = shutil.which("curl")
        if not curl_bin:
            raise RuntimeError("curl not found for fallback request")
        full_url = url
        if params:
            full_url = f"{url}?{urlencode(params, doseq=True)}"
        cmd = [
            curl_bin, "--silent", "--show-error", "--fail", "--location",
            "--compressed", "--max-time", str(timeout),
            "--header", f"User-Agent: {random.choice(USER_AGENTS)}",
            "--header", "Accept: application/json, text/plain, */*",
            "--header", "Referer: http://search.people.cn/",
            full_url,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", check=True)
        return json.loads(result.stdout)

    def _fetch_json(self, session: requests.Session, url: str, timeout: int,
                    params: Optional[dict[str, object]] = None) -> dict[str, object]:
        headers = {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "application/json, text/plain, */*",
            "Referer": "http://search.people.cn/",
        }
        try:
            response = session.get(url, headers=headers, params=params or {},
                                   timeout=timeout)
            response.raise_for_status()
            return response.json()
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else 0
            if status not in {403, 405}:
                raise
            try:
                return self._fetch_json_via_curl(url, timeout, params=params)
            except Exception:
                raise exc

    # -- search API (POST JSON) ----------------------------------------------

    def discover_items(
        self, session: requests.Session, query: str, page: int, args: argparse.Namespace
    ) -> tuple[list[dict[str, Any]], int, int]:
        headers = {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json;charset=UTF-8",
            "Origin": "http://search.people.cn",
            "Referer": f"http://search.people.cn/s/?keyword={quote(query)}&st=0",
        }
        payload = {
            "key": query,
            "page": page,
            "limit": DEFAULT_SEARCH_PAGE_SIZE,
            "hasTitle": True,
            "hasContent": True,
            "isFuzzy": False,
            "type": 7,
            "domain": "cpc.people.com.cn",
            "sortType": 2,
            "startTime": 0,
            "endTime": 0,
        }
        response = session.post(PEOPLE_SEARCH_API, headers=headers,
                                json=payload, timeout=args.timeout)
        response.raise_for_status()
        response.encoding = "utf-8"
        data = response.json().get("data") or {}
        items = data.get("records") or []
        if not isinstance(items, list):
            items = []
        total_pages = int(data.get("pages") or 0)
        total_results = int(data.get("total") or 0)
        return items, total_pages, total_results

    # -- item helpers ---------------------------------------------------------

    def extract_item_url(self, item: dict[str, Any]) -> str:
        for key in ["url", "originUrl", "shareUrl", "externalUrl", "internalUrl"]:
            value = self.clean_text(str(item.get(key) or ""))
            if value.startswith("http"):
                return value
        article_id = self.clean_text(
            str(item.get("id") or item.get("articleId") or "")
        )
        if article_id:
            return f"https://h5-app.people.cn/h5/detail/normal/{article_id}"
        return ""

    def extract_item_title(self, item: dict[str, Any]) -> str:
        for key in ["title", "listTitle", "subTitle"]:
            value = BeautifulSoup(str(item.get(key) or ""),
                                  "html.parser").get_text("", strip=True)
            value = self.clean_text(value)
            if value:
                return value
        return ""

    def is_article_url(self, url: str) -> bool:
        # People search results are filtered upstream; accept any HTTP URL.
        return bool(url)

    # -- content extraction (from search record, not fetched HTML) -----------

    # People is unique: article content lives in the search result record,
    # not in a separate page that needs to be fetched.
    # extract_article_content() is NOT used in the standard discover→fetch→extract
    # flow. Instead run() calls _extract_from_search_record() directly.
    # We still define extract_article_content() for the abstract contract.
    def extract_article_content(self, html_text: str,
                                base_url: str) -> Optional[dict[str, Any]]:
        return None  # not used — see run()

    def _extract_from_search_record(self, record: dict[str, Any],
                                    fallback_url: str) -> Optional[dict[str, Any]]:
        """Extract article content directly from a people search result record."""
        title = self.extract_item_title(record)
        if not title or self.is_video_or_live_title(title):
            return None

        content_html = str(record.get("contentOriginal") or "")
        if not content_html:
            return None

        soup = BeautifulSoup(content_html, "html.parser")
        for bad in soup(["script", "style", "noscript", "iframe"]):
            bad.extract()

        paragraphs = [self.clean_text(p.get_text(" ", strip=True))
                      for p in soup.find_all("p")]
        paragraphs = [p for p in paragraphs if p]
        body_text = "\n".join(paragraphs).strip()
        if len(body_text) < 60:
            body_text = self.clean_text(soup.get_text(" ", strip=True))
        if len(body_text) < 60:
            return None

        published_raw = record.get("displayTime") or record.get("inputTime") or ""
        published_date = self.clean_text(str(published_raw))
        if published_date.isdigit():
            try:
                published_date = datetime.fromtimestamp(
                    int(published_date) / 1000
                ).strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                pass
        if not published_date:
            published_date = datetime.now().strftime("%Y-%m-%d")

        author = self.clean_text(str(record.get("author") or "unknown"))
        source_name = self.clean_text(
            str(record.get("originName") or record.get("belongsName") or "人民网")
        )
        soup_base = BeautifulSoup(f"<html><body>{content_html}</body></html>",
                                  "html.parser")
        images = self.extract_images(soup_base, fallback_url)
        image_url = self.clean_text(str(record.get("imageUrl") or ""))
        if image_url and image_url not in images:
            images.insert(0, image_url)
        return {
            "title": title,
            "published_date": published_date,
            "full_text": body_text,
            "images": images,
            "author": author,
            "source_name": source_name,
        }

    def _extract_from_detail_api(self, detail: dict[str, Any],
                                 fallback_url: str) -> Optional[dict[str, Any]]:
        """Extract from the people detail API response (fallback)."""
        title = self.clean_text(str(detail.get("title") or ""))
        if not title or self.is_video_or_live_title(title):
            return None
        content_html = str(detail.get("content") or "")
        if not content_html:
            return None
        soup = BeautifulSoup(content_html, "html.parser")
        for bad in soup(["script", "style", "noscript", "iframe"]):
            bad.extract()
        paragraphs = [self.clean_text(p.get_text(" ", strip=True))
                      for p in soup.find_all("p")]
        paragraphs = [p for p in paragraphs if p]
        body_text = "\n".join(paragraphs).strip()
        if len(body_text) < 60:
            body_text = self.clean_text(soup.get_text(" ", strip=True))
        if len(body_text) < 60:
            return None
        published_date = self.clean_text(
            str(detail.get("date") or detail.get("publishTime") or "")
        ) or datetime.now().strftime("%Y-%m-%d")
        author = self.clean_text(
            str(detail.get("authors") or detail.get("doc_author")
                or detail.get("author") or "unknown")
        )
        source_name = self.clean_text(
            str(detail.get("source") or "人民网")
        )
        return {
            "title": title,
            "published_date": published_date,
            "full_text": body_text,
            "images": self.extract_images(soup, fallback_url),
            "author": author or "unknown",
            "source_name": source_name or "人民网",
        }

    # -- main loop (overridden — different flow from the template) -----------

    def run(self, args: argparse.Namespace) -> int:
        session = self.make_session()
        topic = args.topic or args.query or "people"

        existing_records, existing_urls, seen_urls, seen_titles, folder_names = \
            self.load_existing_state(topic, args)
        existing_count = len(existing_records)
        target_count = max(1, args.limit)
        page = 1
        page_limit = float("inf") if args.crawl_all_pages else max(
            1, math.ceil(target_count / DEFAULT_SEARCH_PAGE_SIZE)
        )

        discovered_urls: list[str] = list(existing_urls)
        articles: list[Article] = []
        crawl_attempt = 0
        stagnant_pages = 0
        total_pages = 0

        if existing_count:
            print(f"检测到本地已有文章: {existing_count}，将按总览增量模式继续抓取。")

        while existing_count + len(articles) < target_count and page <= page_limit:
            try:
                search_items, detected_total_pages, total_results = \
                    self.discover_items(session, args.query, page, args)
            except Exception as exc:
                print(f"[discover] people.com.cn page={page}: failed={exc}")
                break

            if search_items:
                page_limit = page_limit if args.crawl_all_pages else max(
                    1, math.ceil(target_count / max(1, len(search_items)))
                )
            if detected_total_pages > 0:
                total_pages = detected_total_pages
                page_limit = (
                    detected_total_pages
                    if args.crawl_all_pages
                    else min(page_limit, detected_total_pages)
                )

            new_items: list[dict[str, Any]] = []
            for item in search_items:
                url = self.extract_item_url(item)
                if not url:
                    continue
                if self.is_video_or_live_url(url):
                    continue
                if url in seen_urls:
                    continue
                seen_urls.add(url)
                new_items.append({"url": url, "title": self.extract_item_title(item),
                                  "record": item})

            label = "ALL" if args.crawl_all_pages or total_pages == 0 else int(page_limit)
            total_label = f" total={total_results}" if total_results else ""
            print(f"[discover] people.com.cn page={page}/{label}: "
                  f"new={len(new_items)}{total_label}")

            if not new_items:
                stagnant_pages += 1
                if not args.crawl_all_pages:
                    break
                if stagnant_pages >= 3:
                    print("[discover] people.com.cn: 连续3页无新结果，停止该来源")
                    break
                if total_pages > 0 and page >= total_pages:
                    break
                page += 1
                time.sleep(0.2)
                continue
            stagnant_pages = 0

            for item in new_items:
                if existing_count + len(articles) >= target_count:
                    break
                crawl_attempt += 1
                print(f"[crawl {crawl_attempt}] {item['url']}")

                parsed = self._extract_from_search_record(
                    item["record"], str(item["url"])
                )
                if not parsed:
                    print("  跳过: 正文不足")
                    continue
                combined = f"{parsed['title']} {parsed['full_text']}"
                if not self.query_matches_text(args.query, combined):
                    print("  跳过: 与查询词不匹配")
                    continue
                title_key = self.normalize_title_text(str(parsed["title"]))
                if title_key and title_key in seen_titles:
                    print("  跳过: 标题重复")
                    continue

                article = Article(
                    id=self.create_article_id(topic),
                    title=str(parsed["title"]),
                    url=str(item["url"]),
                    published_date=str(parsed["published_date"]),
                    crawled_at=datetime.now().isoformat(),
                    fetch_mode=self.default_fetch_mode,
                    full_text=str(parsed["full_text"]),
                    images=list(parsed["images"]),
                    author=str(parsed["author"]),
                    source_name=str(parsed["source_name"]),
                )
                if title_key:
                    seen_titles.add(title_key)
                articles.append(article)
                discovered_urls.append(article.url)
                print(f"  成功: {article.title[:50]} ({len(article.full_text)}字)")
                delay = max(0, getattr(args, "delay_ms", 900))
                time.sleep(delay / 1000.0)
            page += 1
            time.sleep(0.4)

        print(f"候选URL(同来源去重后): {len(discovered_urls)}")
        print(f"图文抓取成功: {existing_count + len(articles)}/{target_count}")
        if not articles and existing_count == 0:
            print("没有抓到有效文章。")
            return 4

        out = self.save_output(topic, discovered_urls, articles,
                               output_root=args.output_root,
                               output_subdir=args.output_subdir,
                               existing_records=existing_records,
                               existing_urls=existing_urls,
                               existing_folder_names=folder_names)
        print("\n完成")
        print("输出根目录:", out["root"])
        print("URL清单:", out["urls"])
        print("JSON:", out["json"])
        print("标题目录映射:", out["titles"])
        return 0


def main() -> None:
    BaseSiteCrawler.setup_stdout_encoding()
    parser = argparse.ArgumentParser(description="人民网关键词搜索抓取脚本")
    parser.add_argument("--query", required=True, help="搜索关键词")
    parser.add_argument("--topic", default="", help="主题名称")
    parser.add_argument("--limit", type=int, default=50, help="目标抓取文章数")
    parser.add_argument("--timeout", type=int, default=30, help="请求超时秒数")
    parser.add_argument("--delay-ms", type=int, default=900, help="抓取间隔毫秒")
    parser.add_argument("--crawl-all-pages", action="store_true", help="遍历所有存在的页码")
    parser.add_argument("--output-root", default="", help="统一输出根目录，默认当前执行路径")
    parser.add_argument("--output-subdir", default="", help="输出根目录下的附加子目录")
    raise SystemExit(PeopleCrawler().run(parser.parse_args()))


if __name__ == "__main__":
    main()
