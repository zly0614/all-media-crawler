#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import io
import json
import math
import random
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
]

NEWS_CN_BASE_URL = "https://so.news.cn/"
NEWS_CN_SEARCH_API = "https://so.news.cn/getNews"
DEFAULT_SEARCH_PAGE_SIZE = 10


@dataclass
class Article:
    id: str
    title: str
    url: str
    published_date: str
    crawled_at: str
    fetch_mode: str
    full_text: str
    images: List[str]


def setup_stdout_encoding() -> None:
    if sys.platform.startswith("win"):
        try:
            sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
            sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
        except Exception:
            pass


def sanitize_path_part(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", (name or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned or "unknown"


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def normalize_query_text(text: str) -> str:
    return re.sub(r"\s+", "", (text or "").strip().lower())


def normalize_title_text(text: str) -> str:
    normalized = clean_text(text).lower()
    normalized = re.sub(r"[^\w\u4e00-\u9fff]+", "", normalized)
    return normalized


def strip_html_marks(text: str) -> str:
    if not text:
        return ""
    return BeautifulSoup(text, "html.parser").get_text(" ", strip=True)


def query_matches_text(query: str, text: str) -> bool:
    normalized_query = normalize_query_text(query)
    if not normalized_query:
        return True
    return normalized_query in normalize_query_text(text)


def is_news_cn_url(url: str) -> bool:
    value = (url or "").strip().lower()
    return value.startswith("https://www.news.cn/") or value.startswith("http://www.news.cn/")


def is_video_or_live_url(url: str) -> bool:
    value = (url or "").lower()
    return any(token in value for token in ["/video", "video.", "/live", "live.", "vod", "shipin", "zhibo", "player"])


def is_video_or_live_title(title: str) -> bool:
    value = clean_text(title).lower()
    return any(token in value for token in ["视频", "直播", "回放", "节目", "短视频"])


def make_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=0.8,
        status_forcelist=(408, 429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET", "HEAD", "OPTIONS"]),
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=20, pool_maxsize=20)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def browser_headers(accept: str = "text/html,*/*") -> Dict[str, str]:
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": accept,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Referer": NEWS_CN_BASE_URL,
    }


def detect_browser_executable(explicit_path: str = "") -> str:
    candidates: List[Path] = []
    if explicit_path:
        candidates.append(Path(explicit_path))
    candidates.extend(
        [
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        ]
    )
    for path in candidates:
        if path.exists():
            return str(path)
    return ""


def load_json_text(text: str) -> Dict[str, object]:
    payload = (text or "").strip()
    if not payload:
        raise ValueError("empty response body")
    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError("search API did not return a JSON object")
    return data


def fetch_search_page_with_playwright(
    page,
    query: str,
    page_no: int,
    timeout: int,
) -> Tuple[List[Dict[str, object]], int, int]:
    script = """
    async ({ apiUrl, keyword, pageNo }) => {
      const params = new URLSearchParams({
        lang: "cn",
        curPage: String(pageNo),
        searchFields: "0",
        sortField: "0",
        keyword,
      });
      const response = await fetch(`${apiUrl}?${params.toString()}`, {
        method: "GET",
        credentials: "include",
        headers: {
          "Accept": "application/json, text/plain, */*"
        }
      });
      return {
        status: response.status,
        text: await response.text(),
      };
    }
    """
    result = page.evaluate(
        script,
        {
            "apiUrl": NEWS_CN_SEARCH_API,
            "keyword": query,
            "pageNo": page_no,
        },
    )
    status = int(result.get("status", 0))
    if status != 200:
        raise RuntimeError(f"browser fetch failed with status={status}")
    data = load_json_text(str(result.get("text", "")))
    content = data.get("content") or {}
    if not isinstance(content, dict):
        content = {}
    items = content.get("results") or []
    if not isinstance(items, list):
        items = []
    total_pages = int(content.get("pageCount") or 0)
    total_results = int(content.get("resultCount") or 0)
    return items, total_pages, total_results


def bootstrap_playwright_page(headless: bool, executable_path: str, timeout: int, wait_ms: int):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("未安装 playwright，请先执行: python -m pip install playwright") from exc

    playwright = sync_playwright().start()
    browser = playwright.chromium.launch(
        headless=headless,
        executable_path=executable_path or None,
    )
    page = browser.new_page()
    page.set_default_timeout(max(1000, timeout * 1000))
    page.goto(NEWS_CN_BASE_URL, wait_until="domcontentloaded", timeout=max(1000, timeout * 1000))
    page.wait_for_timeout(max(0, wait_ms))
    title = page.title()
    if "405" in title:
        browser.close()
        playwright.stop()
        raise RuntimeError("浏览器进入新华搜索时被拦截。当前站点通常需要 headless=false 的真实浏览器态。")
    return playwright, browser, page


def extract_time(soup: BeautifulSoup) -> str:
    selectors = [
        "meta[property='article:published_time']",
        "meta[name='publishdate']",
        "meta[name='pubdate']",
        "meta[name='PubDate']",
        "meta[name='publishdate']",
    ]
    for selector in selectors:
        tag = soup.select_one(selector)
        if not tag:
            continue
        value = clean_text(tag.get("content", ""))
        if value:
            return value
    text = soup.get_text(" ", strip=True)
    match = re.search(r"(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}(?:日)?(?:\s+\d{1,2}:\d{1,2}(?::\d{1,2})?)?)", text)
    if match:
        return match.group(1)
    return datetime.now().strftime("%Y-%m-%d")


def extract_images(soup: BeautifulSoup, base_url: str, max_images: int = 30) -> List[str]:
    images: List[str] = []
    seen: Set[str] = set()
    for img in soup.find_all("img"):
        src = clean_text(img.get("src") or "")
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
        if src not in seen:
            seen.add(src)
            images.append(src)
        if len(images) >= max_images:
            break
    return images


def fetch_html(session: requests.Session, url: str, timeout: int) -> str:
    response = session.get(url, headers=browser_headers(), timeout=timeout)
    response.raise_for_status()
    response.encoding = response.apparent_encoding or "utf-8"
    return response.text


def extract_article_content(html_text: str, base_url: str) -> Optional[Dict[str, object]]:
    soup = BeautifulSoup(html_text, "html.parser")

    title = ""
    h1 = soup.find("h1")
    if h1:
        title = clean_text(h1.get_text(" ", strip=True))
    if not title and soup.title and soup.title.text:
        title = clean_text(soup.title.text)
    title = re.sub(r"\s*[-|_]+\s*(新华网|新华全媒|新华财经).*$", "", title).strip() or "无标题"
    if is_video_or_live_title(title):
        return None

    for bad in soup(["script", "style", "noscript", "iframe", "header", "footer", "nav", "aside"]):
        bad.extract()

    body_text = ""
    selectors = [
        "article",
        ".article",
        ".article-content",
        ".content",
        ".main-content",
        ".detail-content",
        "#detailContent",
        "#p-detail",
        ".xl-dlwz",
        ".yc-article",
        "[class*=article]",
        "[class*=content]",
        "[id*=article]",
        "[id*=content]",
    ]
    for selector in selectors:
        node = soup.select_one(selector)
        if not node:
            continue
        body_text = clean_text(node.get_text(" ", strip=True))
        if len(body_text) > 120:
            break

    if len(body_text) < 120:
        paragraphs = [clean_text(p.get_text(" ", strip=True)) for p in soup.find_all("p")]
        paragraphs = [p for p in paragraphs if len(p) >= 15]
        body_text = "\n".join(paragraphs)

    if len(body_text) < 60:
        return None

    return {
        "title": title,
        "published_date": extract_time(soup),
        "full_text": body_text,
        "images": extract_images(soup, base_url),
    }


def save_output(topic: str, urls: List[str], articles: List[Article], output_root: str = "", output_subdir: str = "") -> Dict[str, str]:
    base = Path(output_root) if output_root else Path.cwd()
    root_dir = (base / Path(output_subdir)) if output_subdir else (base / sanitize_path_part(topic))
    root_dir.mkdir(parents=True, exist_ok=True)

    date_label = datetime.now().strftime("%Y-%m-%d")
    safe_topic = sanitize_path_part(topic)
    urls_path = root_dir / f"{date_label}-{safe_topic}-site-search-urls.txt"
    json_path = root_dir / f"{date_label}-{safe_topic}.json"
    urls_path.write_text("\n".join(urls), encoding="utf-8")

    payload = []
    used_folder_names: Set[str] = set()
    title_dirs: Dict[str, str] = {}
    for article in articles:
        record = {
            "id": article.id,
            "title": article.title,
            "topic": topic,
            "url": article.url,
            "source": "news.cn",
            "publishedDate": article.published_date,
            "crawledAt": article.crawled_at,
            "fetchMode": article.fetch_mode,
            "snippet": article.full_text[:220],
            "fullContent": {
                "fullText": article.full_text,
                "images": article.images,
                "author": "unknown",
                "publishedAt": article.published_date,
                "comments": [],
            },
        }
        payload.append(record)

        base_title = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", article.title)[:64] or article.id
        folder_name = base_title
        seq = 2
        while folder_name in used_folder_names:
            folder_name = f"{base_title}_{seq}"
            seq += 1
        used_folder_names.add(folder_name)

        article_dir = root_dir / folder_name
        article_dir.mkdir(parents=True, exist_ok=True)
        title_dirs[article.title] = str(article_dir)
        (article_dir / "article.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        (article_dir / "article.md").write_text(
            "\n".join(
                [
                    f"# {article.title}",
                    "",
                    f"- 来源: {article.url}",
                    "- 来源域名: news.cn",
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
                ]
            ),
            encoding="utf-8",
        )
        (article_dir / "images.txt").write_text("\n".join(article.images), encoding="utf-8")

    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"root": str(root_dir), "urls": str(urls_path), "json": str(json_path), "titles": json.dumps(title_dirs, ensure_ascii=False)}


def run(args: argparse.Namespace) -> int:
    executable_path = detect_browser_executable(args.browser_executable)
    if not executable_path:
        print("未找到可用浏览器，请通过 --browser-executable 指定 Chrome/Edge 可执行文件。")
        return 5

    topic = args.topic or args.query or "news_cn"
    target_count = max(1, args.limit)
    page_no = 1
    total_pages = 0
    page_limit = float("inf") if args.crawl_all_pages else max(1, math.ceil(target_count / DEFAULT_SEARCH_PAGE_SIZE))

    discovered_urls: List[str] = []
    seen_discovered: Set[str] = set()
    seen_titles: Set[str] = set()
    articles: List[Article] = []
    crawl_attempt = 0

    session = make_session()
    playwright = browser = page = None
    try:
        playwright, browser, page = bootstrap_playwright_page(
            headless=args.browser_headless,
            executable_path=executable_path,
            timeout=args.timeout,
            wait_ms=args.browser_wait_ms,
        )

        while len(articles) < target_count and page_no <= page_limit:
            try:
                items, detected_total_pages, total_results = fetch_search_page_with_playwright(
                    page=page,
                    query=args.query,
                    page_no=page_no,
                    timeout=args.timeout,
                )
            except Exception as exc:
                print(f"[discover] news.cn page={page_no}: failed={exc}")
                if page_no == 1:
                    print("news.cn 搜索接口在当前环境下需要 Playwright 真实浏览器态；如仍失败，可尝试关闭 headless 或复用本机浏览器。")
                break

            if detected_total_pages > 0:
                total_pages = detected_total_pages
                page_limit = detected_total_pages if args.crawl_all_pages else min(page_limit, detected_total_pages)

            new_items: List[Dict[str, object]] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                url = clean_text(str(item.get("url") or ""))
                if not url or not is_news_cn_url(url):
                    continue
                if is_video_or_live_url(url):
                    continue
                if url in seen_discovered:
                    continue
                seen_discovered.add(url)
                new_items.append(item)

            limit_label = "ALL" if args.crawl_all_pages and total_pages <= 0 else int(page_limit)
            if total_results:
                print(f"[discover] news.cn page={page_no}/{limit_label}: new={len(new_items)} total={total_results}")
            else:
                print(f"[discover] news.cn page={page_no}/{limit_label}: new={len(new_items)}")
            if not new_items:
                break

            for item in new_items:
                if len(articles) >= target_count:
                    break
                url = clean_text(str(item.get("url") or ""))
                raw_title = strip_html_marks(str(item.get("title") or ""))
                title_key = normalize_title_text(raw_title)
                if title_key and title_key in seen_titles:
                    print("  跳过: 标题重复")
                    continue

                crawl_attempt += 1
                print(f"[crawl {crawl_attempt}] {url}")
                try:
                    html_text = fetch_html(session, url, args.timeout)
                except Exception as exc:
                    print(f"  失败: 正文页抓取异常 {exc}")
                    continue

                parsed = extract_article_content(html_text, url)
                if not parsed:
                    print("  跳过: 正文不足")
                    continue
                if not query_matches_text(args.query, f"{parsed['title']} {parsed['full_text']}"):
                    print("  跳过: 与查询词不匹配")
                    continue

                final_title_key = normalize_title_text(str(parsed["title"]))
                if final_title_key and final_title_key in seen_titles:
                    print("  跳过: 标题重复")
                    continue

                article = Article(
                    id=f"{sanitize_path_part(topic)[:20]}-{int(time.time() * 1000)}-{random.randint(1000, 9999)}",
                    title=str(parsed["title"]),
                    url=url,
                    published_date=str(parsed["published_date"] or item.get("pubtime") or ""),
                    crawled_at=datetime.now().isoformat(),
                    fetch_mode="news_cn_playwright",
                    full_text=str(parsed["full_text"]),
                    images=list(parsed["images"]),
                )
                if final_title_key:
                    seen_titles.add(final_title_key)
                elif title_key:
                    seen_titles.add(title_key)
                articles.append(article)
                discovered_urls.append(article.url)
                print(f"  成功: {article.title[:50]} ({len(article.full_text)}字)")
                time.sleep(max(0, args.delay_ms) / 1000.0)

            page_no += 1
            page.wait_for_timeout(600)

    finally:
        if browser is not None:
            browser.close()
        if playwright is not None:
            playwright.stop()

    print(f"候选URL(同来源去重后): {len(discovered_urls)}")
    print(f"图文抓取成功: {len(articles)}/{target_count}")
    if not articles:
        print("没有抓到有效文章。")
        return 4

    out = save_output(topic, discovered_urls, articles, output_root=args.output_root, output_subdir=args.output_subdir)
    print("\n完成")
    print("输出根目录:", out["root"])
    print("URL清单:", out["urls"])
    print("JSON:", out["json"])
    print("标题目录映射:", out["titles"])
    return 0


def str_to_bool(value: str) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def main() -> None:
    setup_stdout_encoding()
    parser = argparse.ArgumentParser(description="新华网搜索抓取脚本（Playwright 浏览器态）")
    parser.add_argument("--query", required=True, help="搜索关键词")
    parser.add_argument("--topic", default="", help="主题名称")
    parser.add_argument("--limit", type=int, default=50, help="目标抓取文章数")
    parser.add_argument("--timeout", type=int, default=45, help="请求超时秒数")
    parser.add_argument("--delay-ms", type=int, default=1200, help="抓取间隔毫秒")
    parser.add_argument("--crawl-all-pages", action="store_true", help="遍历所有存在的页码")
    parser.add_argument("--output-root", default="", help="统一输出根目录，默认当前执行路径")
    parser.add_argument("--output-subdir", default="", help="输出根目录下的附加子目录")
    parser.add_argument("--browser-executable", default="", help="Chrome/Edge 可执行文件路径")
    parser.add_argument("--browser-headless", default="false", help="是否启用 headless，默认 false")
    parser.add_argument("--browser-wait-ms", type=int, default=4000, help="浏览器打开搜索首页后的等待时间")
    args = parser.parse_args()
    args.browser_headless = str_to_bool(args.browser_headless)
    raise SystemExit(run(args))


if __name__ == "__main__":
    main()
