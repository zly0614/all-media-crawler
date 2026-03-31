#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import html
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
from urllib.parse import quote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
]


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


def query_matches_text(query: str, text: str) -> bool:
    q = normalize_query_text(query)
    if not q:
        return True
    return q in normalize_query_text(text)


def is_same_domain(url: str, domain: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    return host == domain or host.endswith("." + domain)


def looks_like_search_page(url: str) -> bool:
    u = (url or "").lower()
    return any(x in u for x in ["search", "sou", "query", "keyword", "/s?"])


def is_video_or_live_url(url: str) -> bool:
    u = (url or "").lower()
    return any(t in u for t in ["/video", "video.", "type=video", "/live", "live.", "zhibo", "shipin", "vplay", "player"])


def is_video_or_live_title(title: str) -> bool:
    t = (title or "").strip().lower()
    return any(k in t for k in ["视频", "直播", "回放", "实况", "短视频", "直播间", "节目回看"])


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


def maybe_cloudscraper():
    try:
        import cloudscraper  # type: ignore

        return cloudscraper.create_scraper(
            browser={"browser": "chrome", "platform": "windows", "mobile": False}
        )
    except Exception:
        return None


def fetch_html(session: requests.Session, scraper, url: str, timeout: int) -> str:
    headers = {"User-Agent": random.choice(USER_AGENTS), "Referer": "http://search.people.cn/"}
    try:
        resp = session.get(url, headers=headers, timeout=timeout)
        if resp.status_code < 400:
            resp.encoding = resp.apparent_encoding or "utf-8"
            return resp.text
    except Exception:
        pass
    if scraper is None:
        return ""
    try:
        resp = scraper.get(url, headers=headers, timeout=timeout)
        if resp.status_code < 400:
            resp.encoding = resp.apparent_encoding or "utf-8"
            return resp.text
    except Exception:
        pass
    return ""


def extract_people_article_urls(raw_html: str, search_url: str, per_page_limit: int = 10) -> List[str]:
    candidates: List[str] = []
    seen: Set[str] = set()
    text = html.unescape(raw_html or "").replace("\\/", "/")
    patterns = [
        r"https?://[\w.-]*people\.com\.cn/[^\s\"'<>]+?\.(?:html|shtml)",
        r"//[\w.-]*people\.com\.cn/[^\s\"'<>]+?\.(?:html|shtml)",
        r"/n\d+/[^\s\"'<>]+?\.(?:html|shtml)",
    ]
    for pattern in patterns:
        for match in re.findall(pattern, text, flags=re.IGNORECASE):
            href = match.strip()
            if href.startswith("//"):
                href = "http:" + href
            elif href.startswith("/"):
                href = urljoin(search_url, href)
            if not href.startswith("http"):
                continue
            if not is_same_domain(href, "people.com.cn"):
                continue
            if looks_like_search_page(href):
                continue
            if is_video_or_live_url(href):
                continue
            if href in seen:
                continue
            seen.add(href)
            candidates.append(href)
            if len(candidates) >= per_page_limit:
                return candidates
    return candidates


def extract_people_search_total_pages(raw_html: str) -> int:
    text = html.unescape(raw_html or "")
    candidates: Set[int] = set()
    for pattern in [
        r"[?&]page=(\d+)",
        r'"page"\s*:\s*(\d+)',
        r"共\s*(\d+)\s*页",
        r"第\s*\d+\s*/\s*(\d+)\s*页",
    ]:
        for match in re.findall(pattern, text, flags=re.IGNORECASE):
            try:
                page_no = int(match)
            except Exception:
                continue
            if page_no > 0:
                candidates.add(page_no)
    return max(candidates) if candidates else 0


def discover_people_search_urls(
    session: requests.Session,
    scraper,
    query: str,
    timeout: int,
    page: int = 1,
) -> Tuple[List[str], int]:
    search_url = f"http://search.people.cn/s?keyword={quote(query)}"
    if page > 1:
        search_url = f"{search_url}&page={page}"
    html_text = fetch_html(session, scraper, search_url, timeout)
    if not html_text:
        return [], 0

    soup = BeautifulSoup(html_text, "html.parser")
    found: List[str] = []
    seen: Set[str] = set()
    for a in soup.find_all("a"):
        href = (a.get("href") or "").strip()
        if not href:
            continue
        if href.startswith("//"):
            href = "http:" + href
        elif href.startswith("/"):
            href = urljoin(search_url, href)
        if not href.startswith("http"):
            continue
        if not is_same_domain(href, "people.com.cn"):
            continue
        if looks_like_search_page(href):
            continue
        if is_video_or_live_url(href):
            continue
        if href in seen:
            continue
        seen.add(href)
        found.append(href)
        if len(found) >= 10:
            break

    if len(found) < 10:
        for href in extract_people_article_urls(html_text, search_url, 10):
            if href in seen:
                continue
            seen.add(href)
            found.append(href)
            if len(found) >= 10:
                break

    return found, extract_people_search_total_pages(html_text)


def extract_time(soup: BeautifulSoup) -> str:
    for tag in soup.select("meta[property='article:published_time'], meta[name='publishdate'], meta[name='pubdate']"):
        value = tag.get("content", "").strip()
        if value:
            return value
    text = soup.get_text(" ", strip=True)
    match = re.search(r"(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}(?:日)?(?:\s+\d{1,2}:\d{1,2}(?::\d{1,2})?)?)", text)
    return match.group(1) if match else datetime.now().strftime("%Y-%m-%d")


def extract_images(soup: BeautifulSoup, base_url: str, max_images: int = 30) -> List[str]:
    images: List[str] = []
    seen: Set[str] = set()
    for img in soup.find_all("img"):
        src = (img.get("src") or "").strip()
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


def extract_article_content(html_text: str, base_url: str) -> Optional[Dict[str, object]]:
    soup = BeautifulSoup(html_text, "html.parser")
    title = ""
    if soup.title and soup.title.text:
        title = clean_text(soup.title.text)
    if not title:
        h1 = soup.find("h1")
        if h1:
            title = clean_text(h1.get_text(" ", strip=True))
    title = re.sub(r"\s*[-|_]+\s*(人民网|人民日报|新闻|新闻网).*?$", "", title).strip() or "无标题"
    if is_video_or_live_title(title):
        return None

    for bad in soup(["script", "style", "noscript", "iframe", "header", "footer", "nav", "aside"]):
        bad.extract()

    body_text = ""
    selectors = [
        "article",
        "#p_content",
        ".rm_txt_con",
        ".text_c",
        ".article-content",
        ".article_content",
        ".content-main",
        ".content_area",
        "[class*=article]",
        "[class*=content]",
        "[id*=article]",
        "[id*=content]",
        ".post-content",
        ".main-content",
    ]
    for sel in selectors:
        node = soup.select_one(sel)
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
    skill_root = Path(__file__).resolve().parents[1]
    base = Path(output_root) if output_root else (skill_root / "output")
    safe_topic = sanitize_path_part(topic)
    topic_dir = (base / Path(output_subdir)) if output_subdir else (base / safe_topic)
    topic_dir.mkdir(parents=True, exist_ok=True)

    date_label = datetime.now().strftime("%Y-%m-%d")
    urls_path = topic_dir / f"{date_label}-{safe_topic}-site-search-urls.txt"
    json_path = topic_dir / f"{date_label}-{safe_topic}.json"
    urls_path.write_text("\n".join(urls), encoding="utf-8")

    payload = []
    used_titles: Set[str] = set()
    title_dirs: Dict[str, str] = {}
    for article in articles:
        record = {
            "id": article.id,
            "title": article.title,
            "topic": topic,
            "url": article.url,
            "source": "people.com.cn",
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
        while folder_name in used_titles:
            folder_name = f"{base_title}_{seq}"
            seq += 1
        used_titles.add(folder_name)

        article_dir = topic_dir / folder_name
        article_dir.mkdir(parents=True, exist_ok=True)
        title_dirs[article.title] = str(article_dir)
        (article_dir / "article.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        (article_dir / "article.md").write_text(
            "\n".join(
                [
                    f"# {article.title}",
                    "",
                    f"- 来源: {article.url}",
                    "- 来源域名: people.com.cn",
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
                    *[f"{i + 1}. {img}" for i, img in enumerate(article.images)],
                ]
            ),
            encoding="utf-8",
        )
        (article_dir / "images.txt").write_text("\n".join(article.images), encoding="utf-8")

    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"root": str(topic_dir), "urls": str(urls_path), "json": str(json_path), "titles": json.dumps(title_dirs, ensure_ascii=False)}


def run(args: argparse.Namespace) -> int:
    session = make_session()
    scraper = maybe_cloudscraper()
    topic = args.topic or args.query or "people"
    target_count = max(1, args.limit)
    page = 1
    total_pages = 0
    page_limit = float("inf") if args.crawl_all_pages else max(1, math.ceil(target_count / 10))

    discovered_urls: List[str] = []
    seen_discovered: Set[str] = set()
    articles: List[Article] = []
    crawl_attempt = 0

    while len(articles) < target_count and page <= page_limit:
        urls, detected_total_pages = discover_people_search_urls(session, scraper, args.query, args.timeout, page)
        if detected_total_pages > 0:
            total_pages = detected_total_pages
            page_limit = detected_total_pages if args.crawl_all_pages else min(page_limit, detected_total_pages)

        new_urls = []
        for url in urls:
            if url in seen_discovered:
                continue
            seen_discovered.add(url)
            new_urls.append(url)

        limit_label = "ALL" if args.crawl_all_pages and total_pages <= 0 else int(page_limit)
        print(f"[discover] people.com.cn page={page}/{limit_label}: new={len(new_urls)}")
        if not new_urls:
            break

        for url in new_urls:
            if len(articles) >= target_count:
                break
            if is_video_or_live_url(url):
                continue
            crawl_attempt += 1
            print(f"[crawl {crawl_attempt}] {url}")
            html_text = fetch_html(session, scraper, url, args.timeout)
            if not html_text:
                print("  失败: 无法拉取HTML")
                continue
            parsed = extract_article_content(html_text, url)
            if not parsed:
                print("  跳过: 正文不足")
                continue
            combined_text = f"{parsed['title']} {parsed['full_text']}"
            if not query_matches_text(args.query, combined_text):
                print("  跳过: 与查询词不匹配")
                continue
            article = Article(
                id=f"{sanitize_path_part(topic)[:20]}-{int(time.time() * 1000)}-{random.randint(1000, 9999)}",
                title=str(parsed["title"]),
                url=url,
                published_date=str(parsed["published_date"]),
                crawled_at=datetime.now().isoformat(),
                fetch_mode="people_search",
                full_text=str(parsed["full_text"]),
                images=list(parsed["images"]),
            )
            articles.append(article)
            discovered_urls.append(url)
            print(f"  成功: {article.title[:50]} ({len(article.full_text)}字)")
            time.sleep(max(0, args.delay_ms) / 1000.0)
        page += 1
        time.sleep(0.4)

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


def main() -> None:
    setup_stdout_encoding()
    parser = argparse.ArgumentParser(description="人民网搜索结果抓取脚本")
    parser.add_argument("--query", required=True, help="搜索关键词")
    parser.add_argument("--topic", default="", help="主题名称")
    parser.add_argument("--limit", type=int, default=50, help="目标抓取文章数")
    parser.add_argument("--timeout", type=int, default=30, help="请求超时秒")
    parser.add_argument("--delay-ms", type=int, default=900, help="抓取间隔毫秒")
    parser.add_argument("--crawl-all-pages", action="store_true", help="遍历所有存在的页码")
    parser.add_argument("--output-root", default="", help="统一输出根目录")
    parser.add_argument("--output-subdir", default="", help="输出根目录下的附加子目录")
    raise SystemExit(run(parser.parse_args()))


if __name__ == "__main__":
    main()
