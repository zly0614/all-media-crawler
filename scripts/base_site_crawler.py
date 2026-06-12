"""Base class for site-based news crawlers.

Shared utilities, session management, HTML encoding detection,
image extraction, output serialization, and a template ``run()`` loop.

Subclasses set class attributes and implement abstract hooks:

    source_domain       — e.g. "sohu.com"
    source_name         — e.g. "搜狐"
    default_fetch_mode  — e.g. "sohu_browser_search"
    discover_items()    — call search API, return (items, total_pages, total_results)
    extract_item_url()  — pull URL from a search-result item dict
    is_article_url()    — validate whether a URL is a real article page
    extract_article_content() — parse fetched HTML → {title, published_date, full_text, images, ...}

Optional hooks:

    extract_item_title()  — pull title from a search-result item (default: item["title"])
    fetch_html()          — override for cloudscraper / SSL fallback
    warm_up_session()     — pre-search warm-up request
    decode_html()         — override to simplify encoding detection
"""

from __future__ import annotations

import argparse
import io
import json
import math
import random
import re
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.output_paths import resolve_output_dir
from scripts.output_overview import load_existing_overview, write_source_summary


USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
]


@dataclass
class Article:
    """Unified article dataclass used by all site crawlers."""
    id: str = ""
    title: str = ""
    url: str = ""
    published_date: str = ""
    crawled_at: str = ""
    fetch_mode: str = ""
    full_text: str = ""
    images: list[str] = field(default_factory=list)
    author: str = "unknown"
    source_name: str = ""


# ──────────────────────────────────────────────────────────────────────────
#  Base class
# ──────────────────────────────────────────────────────────────────────────

class BaseSiteCrawler(ABC):
    """Template for site-based news crawlers.

    Usage::

        class FooCrawler(BaseSiteCrawler):
            source_domain = "foo.com"
            source_name = "Foo"
            default_fetch_mode = "foo_requests"

            def discover_items(self, session, query, page, args):
                ...

            def extract_item_url(self, item):
                return str(item.get("url") or "")

            def is_article_url(self, url):
                return "foo.com/a/" in url

            def extract_article_content(self, html_text, base_url):
                ...
                return {"title": ..., "published_date": ..., "full_text": ..., "images": [...]}
    """

    # ── subclass configuration ──────────────────────────────────────────

    source_domain: str = ""
    source_name: str = ""
    default_fetch_mode: str = ""
    default_search_page_size: int = 10
    """Override in subclass."""

    # ── static utilities ────────────────────────────────────────────────

    @staticmethod
    def setup_stdout_encoding() -> None:
        if sys.platform.startswith("win"):
            try:
                sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
                sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
            except Exception:
                pass

    @staticmethod
    def sanitize_path_part(name: str) -> str:
        cleaned = re.sub(r'[\\/:*?"<>|]+', "_", (name or "").strip())
        cleaned = re.sub(r"\s+", "_", cleaned)
        return cleaned or "unknown"

    @staticmethod
    def clean_text(text: str) -> str:
        return re.sub(r"\s+", " ", text or "").strip()

    @staticmethod
    def normalize_title_text(text: str) -> str:
        return re.sub(r"[^\w一-鿿]+", "", BaseSiteCrawler.clean_text(text).lower())

    @staticmethod
    def is_video_or_live_url(url: str) -> bool:
        u = (url or "").lower()
        tokens = ["/video", "video.", "/live", "live.", "player", "zhibo", "shipin", "vod"]
        return any(t in u for t in tokens)

    @staticmethod
    def is_video_or_live_title(title: str) -> bool:
        t = BaseSiteCrawler.clean_text(title).lower()
        tokens = ["视频", "直播", "回放", "节目", "短视频"]
        return any(token in t for token in tokens)

    # ── encoding detection ──────────────────────────────────────────────

    @staticmethod
    def detect_meta_charset(raw: bytes) -> Optional[str]:
        head = raw[:4096].decode("ascii", errors="ignore").lower()
        match = re.search(r'charset=["\']?([a-z0-9_\-]+)', head)
        return match.group(1).strip() if match else None

    @staticmethod
    def text_quality_score(text: str) -> float:
        if not text:
            return -1.0
        length = len(text)
        chinese = len(re.findall(r"[一-鿿]", text))
        replacement = text.count("�")
        latin_noise = len(re.findall(r"[ÃÂÐÕÎæøåçðþ]", text))
        mojibake_hits = sum(text.count(t) for t in [
            "鏂", "鍥", "涓", "鐨", "锛", "銆", "鈥", "鍙", "鏈",
            "鏃", "浠", "鍚", "閲", "闂", "璁", "缃",
        ])
        return (
            (chinese / max(length, 1))
            - ((replacement * 3) / max(length, 1))
            - ((latin_noise * 2) / max(length, 1))
            - ((mojibake_hits * 10) / max(length, 1))
        )

    @staticmethod
    def try_fix_utf8_gbk_mojibake(text: str) -> Optional[str]:
        try:
            fixed = text.encode("gbk", errors="ignore").decode("utf-8", errors="ignore")
            if fixed and fixed != text:
                return fixed
        except Exception:
            return None
        return None

    def decode_html(self, raw: bytes, preferred: str = "utf-8",
                    header_encoding: Optional[str] = None) -> str:
        """Decode raw bytes to str, picking the best encoding.

        Override in subclass to simplify (e.g. farmer_crawler skips scoring).
        """
        trusted = [header_encoding, self.detect_meta_charset(raw), preferred]
        if any(
            (enc or "").strip().lower().replace("_", "-") in {"utf-8", "utf8"}
            for enc in trusted
        ):
            try:
                return raw.decode("utf-8", errors="replace")
            except Exception:
                pass

        candidates: list[str] = []
        for enc in [header_encoding, self.detect_meta_charset(raw),
                     "utf-8", "gb18030", "gbk", preferred]:
            if not enc or enc.lower().strip() in candidates:
                continue
            candidates.append(enc.lower().strip())

        best = ""
        best_score = -9e9
        for enc in candidates:
            try:
                text = raw.decode(enc, errors="replace")
            except Exception:
                continue
            for candidate in [text, self.try_fix_utf8_gbk_mojibake(text) or ""]:
                if not candidate:
                    continue
                score = self.text_quality_score(candidate)
                if score > best_score:
                    best_score = score
                    best = candidate
        return best or raw.decode("utf-8", errors="replace")

    # ── session & HTTP ──────────────────────────────────────────────────

    @staticmethod
    def make_session() -> requests.Session:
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
    def browser_headers(accept: str, referer: str = "") -> dict[str, str]:
        return {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": accept,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate, br, zstd",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Connection": "keep-alive",
            "Referer": referer,
        }

    def fetch_html(self, session: requests.Session, url: str,
                   timeout: int, encoding: str = "utf-8") -> Optional[str]:
        """Fetch and decode an HTML page.

        Override for cloudscraper fallback, SSL error handling, etc.
        """
        headers = self.browser_headers(
            "text/html,application/xhtml+xml,application/xml;"
            "q=0.9,image/avif,image/webp,*/*;q=0.8"
        )
        response = session.get(url, headers=headers, timeout=timeout, allow_redirects=True)
        if response.status_code >= 400:
            return None
        header_encoding = response.encoding if hasattr(response, "encoding") else None
        return self.decode_html(response.content, preferred=encoding,
                                header_encoding=header_encoding)

    # ── image extraction ────────────────────────────────────────────────

    @staticmethod
    def extract_images(soup: BeautifulSoup, base_url: str,
                       max_images: int = 30) -> list[str]:
        images: list[str] = []
        seen: set[str] = set()
        for img in soup.find_all("img"):
            src = BaseSiteCrawler.clean_text(
                img.get("src") or img.get("data-src") or ""
            )
            if not src:
                continue
            if src.startswith("//"):
                src = "https:" + src
            elif src.startswith("/"):
                src = urljoin(base_url, src)
            if not src.startswith("http"):
                continue
            if src.lower().endswith(".gif"):
                continue
            if src in seen:
                continue
            seen.add(src)
            images.append(src)
            if len(images) >= max_images:
                break
        return images

    # ── article helpers ─────────────────────────────────────────────────

    def create_article_id(self, topic: str) -> str:
        return (f"{self.sanitize_path_part(topic)[:20]}"
                f"-{int(time.time() * 1000)}-{random.randint(1000, 9999)}")

    def article_to_record(self, topic: str, article: Article) -> dict[str, Any]:
        return {
            "id": article.id,
            "title": article.title,
            "topic": topic,
            "url": article.url,
            "source": self.source_domain,
            "publishedDate": article.published_date,
            "crawledAt": article.crawled_at,
            "fetchMode": article.fetch_mode,
            "snippet": article.full_text[:220],
            "fullContent": {
                "fullText": article.full_text,
                "images": article.images,
                "author": article.author,
                "publishedAt": article.published_date,
                "comments": [],
            },
        }

    # ── output ──────────────────────────────────────────────────────────

    def save_output(
        self,
        topic: str,
        urls: list[str],
        articles: list[Article],
        output_root: str = "",
        output_subdir: str = "",
        existing_records: Optional[list[dict]] = None,
        existing_urls: Optional[list[str]] = None,
        existing_folder_names: Optional[set[str]] = None,
    ) -> dict[str, str]:
        if existing_records is None or existing_urls is None or existing_folder_names is None:
            loaded = load_existing_overview(topic, output_root=output_root,
                                            output_subdir=output_subdir)
            existing_records, existing_urls, _, _, existing_folder_names = loaded

        root_dir = resolve_output_dir(topic, output_root=output_root,
                                      output_subdir=output_subdir)
        root_dir.mkdir(parents=True, exist_ok=True)

        date_label = datetime.now().strftime("%Y-%m-%d")
        safe_topic = self.sanitize_path_part(topic)
        urls_path = root_dir / f"{date_label}-{safe_topic}-site-search-urls.txt"
        json_path = root_dir / f"{date_label}-{safe_topic}.json"

        merged_urls = list(existing_urls)
        for url in urls:
            if url and url not in merged_urls:
                merged_urls.append(url)
        urls_path.write_text("\n".join(merged_urls), encoding="utf-8")

        payload = list(existing_records)
        used: set[str] = set(existing_folder_names or set())
        title_dirs: dict[str, str] = {}
        for article in articles:
            record = self.article_to_record(topic, article)
            payload.append(record)

            base = re.sub(r"[^\w一-鿿-]+", "_", article.title)[:64] or article.id
            folder = base
            n = 2
            while folder in used:
                folder = f"{base}_{n}"
                n += 1
            used.add(folder)

            d = root_dir / folder
            d.mkdir(parents=True, exist_ok=True)
            title_dirs[article.title] = str(d)
            (d / "article.json").write_text(
                json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (d / "article.md").write_text(
                "\n".join([
                    f"# {article.title}",
                    "",
                    f"- 来源: {article.url}",
                    f"- 来源域名: {self.source_domain}",
                    f"- 来源名称: {article.source_name or self.source_name}",
                    f"- 发布时间: {article.published_date}",
                    f"- 抓取时间: {article.crawled_at}",
                    f"- 抓取模式: {article.fetch_mode}",
                    "",
                    "## 正文",
                    "",
                    article.full_text,
                    "",
                    f"## 配图 ({len(article.images)})",
                    "",
                    *[f"{idx + 1}. {img}" for idx, img in enumerate(article.images)],
                ]),
                encoding="utf-8",
            )
            (d / "images.txt").write_text("\n".join(article.images), encoding="utf-8")

        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        summary_path = write_source_summary(topic, output_root=output_root,
                                            output_subdir=output_subdir)
        return {
            "root": str(root_dir),
            "urls": str(urls_path),
            "json": str(json_path),
            "titles": json.dumps(title_dirs, ensure_ascii=False),
            "summary": str(summary_path),
        }

    # ── abstract hooks ──────────────────────────────────────────────────

    @abstractmethod
    def discover_items(
        self, session: requests.Session, query: str, page: int, args: argparse.Namespace
    ) -> tuple[list[dict[str, Any]], int, int]:
        """Fetch one page of search results.

        Returns (items, total_pages, total_results).
        """
        ...

    @abstractmethod
    def extract_item_url(self, item: dict[str, Any]) -> str:
        ...

    def extract_item_title(self, item: dict[str, Any]) -> str:
        return self.clean_text(str(item.get("title") or ""))

    @abstractmethod
    def is_article_url(self, url: str) -> bool:
        ...

    @abstractmethod
    def extract_article_content(self, html_text: str,
                                base_url: str) -> Optional[dict[str, Any]]:
        """Parse article HTML → dict with keys: title, published_date,
        full_text, images, author (optional), source_name (optional).

        Return None to skip (video, too short, etc.).
        """
        ...

    def warm_up_session(self, session: requests.Session,
                        args: argparse.Namespace) -> None:
        """Optional pre-search warm-up. No-op by default."""

    def load_existing_state(self, topic: str, args: argparse.Namespace
                            ) -> tuple[list[dict], list[str], set[str], set[str], set[str]]:
        """Load existing crawled data from disk.

        Override in subclass to support ``force_recrawl`` (clear state).
        """
        return load_existing_overview(topic, output_root=args.output_root,
                                      output_subdir=args.output_subdir)

    # ── main loop ───────────────────────────────────────────────────────

    def run(self, args: argparse.Namespace) -> int:
        """Standard discover → fetch → extract → save loop.

        Subclasses may override entirely if the flow differs significantly
        (e.g. people_crawler extracts from search records, not fetched HTML).
        """
        session = self.make_session()
        self.warm_up_session(session, args)
        topic = args.topic or args.query or self.source_domain
        target_count = max(1, args.limit)
        page_no = 1
        page_limit = self._page_limit(args, target_count)

        existing_records, existing_urls, seen_urls, seen_titles, folder_names = \
            self.load_existing_state(topic, args)
        existing_count = len(existing_records)
        if existing_count:
            print(f"检测到本地已有文章: {existing_count}，将按增量模式继续抓取。")

        discovered_urls: list[str] = list(existing_urls)
        seen_urls_set: set[str] = set(existing_urls)
        seen_titles_set: set[str] = set(seen_titles)
        articles: list[Article] = []
        crawl_attempt = 0

        while existing_count + len(articles) < target_count and page_no <= page_limit:
            try:
                items, det_total_pages, det_total_results = self.discover_items(
                    session, args.query, page_no, args
                )
            except Exception as exc:
                print(f"[discover] {self.source_domain} page={page_no}: failed={exc}")
                break

            if det_total_pages > 0:
                if getattr(args, "crawl_all_pages", False):
                    max_pages = getattr(args, "max_pages", 1000)
                    page_limit = min(max_pages, det_total_pages)
                else:
                    page_limit = min(page_limit, det_total_pages)

            new_items: list[dict[str, Any]] = []
            for item in items if isinstance(items, list) else []:
                url = self.extract_item_url(item)
                if not url or url in seen_urls_set:
                    continue
                if not self.is_article_url(url) or self.is_video_or_live_url(url):
                    continue
                seen_urls_set.add(url)
                new_items.append(item)

            suffix = f" total={det_total_results}" if det_total_results else ""
            print(f"[discover] {self.source_domain} page={page_no}/{page_limit}: "
                  f"new={len(new_items)}{suffix}")
            if not new_items:
                if page_no >= page_limit:
                    break
                page_no += 1
                time.sleep(0.2)
                continue

            for item in new_items:
                if existing_count + len(articles) >= target_count:
                    break

                url = self.extract_item_url(item)
                raw_title = self.extract_item_title(item)
                raw_title_key = self.normalize_title_text(raw_title) if raw_title else ""
                if raw_title_key and raw_title_key in seen_titles_set:
                    print("  跳过: 标题重复")
                    continue

                crawl_attempt += 1
                print(f"[crawl {crawl_attempt}] {url}")
                html_text = self.fetch_html(session, url, args.timeout)
                if not html_text:
                    print("  失败: 无法拉取HTML")
                    continue

                parsed = self.extract_article_content(html_text, url)
                if not parsed:
                    print("  跳过: 非新闻页或正文不足")
                    continue

                title_key = self.normalize_title_text(str(parsed.get("title", "")))
                if title_key and title_key in seen_titles_set:
                    print("  跳过: 标题重复")
                    continue

                article = Article(
                    id=self.create_article_id(topic),
                    title=str(parsed.get("title", "")),
                    url=url,
                    published_date=str(parsed.get("published_date", "")
                                       or datetime.now().strftime("%Y-%m-%d")),
                    crawled_at=datetime.now().isoformat(),
                    fetch_mode=self.default_fetch_mode,
                    full_text=str(parsed.get("full_text", "")),
                    images=list(parsed.get("images", [])),
                    author=str(parsed.get("author", "unknown")),
                    source_name=str(parsed.get("source_name", self.source_name)),
                )
                seen_titles_set.add(title_key or raw_title_key)
                articles.append(article)
                if article.url not in discovered_urls:
                    discovered_urls.append(article.url)
                print(f"  成功: {article.title[:50]} ({len(article.full_text)}字)")
                delay = getattr(args, "delay_ms", 900)
                time.sleep(max(0, delay) / 1000.0)

            page_no += 1
            time.sleep(0.2)

        print(f"候选URL(同来源去重后): {len(discovered_urls)}")
        print(f"本地已有文章: {existing_count}")
        print(f"本轮新增文章: {len(articles)}")
        print(f"当前累计文章: {existing_count + len(articles)}/{target_count}")
        if not articles and existing_count == 0:
            print("没有抓到有效文章。")
            return 4

        out = self.save_output(topic, discovered_urls, articles,
                               output_root=args.output_root,
                               output_subdir=args.output_subdir)
        print("\n完成")
        print("输出根目录:", out["root"])
        print("URL清单:", out["urls"])
        print("JSON:", out["json"])
        print("标题目录映射:", out["titles"])
        print("summary:", out["summary"])
        return 0

    # ── helpers ─────────────────────────────────────────────────────────

    def _page_limit(self, args: argparse.Namespace, target_count: int) -> int:
        if getattr(args, "crawl_all_pages", False):
            return getattr(args, "max_pages", 1000)
        return max(1, math.ceil(target_count / self.default_search_page_size))
