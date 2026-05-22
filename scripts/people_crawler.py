#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import io
import json
import math
import random
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import quote, urlencode, urljoin

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from scripts.output_overview import load_existing_overview, resolve_output_dir, write_source_summary


USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
]

PEOPLE_SEARCH_API = "http://search.people.cn/search-platform/front/search"
PEOPLE_DETAIL_API = "https://api-app.people.cn/api/v2/articles/detail/{article_id}"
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
    author: str = "unknown"
    source_name: str = "人民网"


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
    normalized = re.sub(r"[“”\"'‘’()（）【】\[\]《》<>·,，.。:：;；!?！？、\-—_]+", "", normalized)
    normalized = re.sub(r"\s+", "", normalized)
    return normalized


def query_matches_text(query: str, text: str) -> bool:
    q = normalize_query_text(query)
    if not q:
        return True
    return q in normalize_query_text(text)


def is_video_or_live_url(url: str) -> bool:
    u = (url or "").lower()
    return any(token in u for token in ["/video", "video.", "type=video", "/live", "live.", "zhibo", "shipin", "vplay", "player"])


def is_video_or_live_title(title: str) -> bool:
    t = clean_text(title).lower()
    return any(token in t for token in ["视频", "直播", "回放", "节目", "短视频"])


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


def fetch_json_via_curl(url: str, timeout: int, params: Optional[Dict[str, object]] = None) -> Dict[str, object]:
    curl_bin = shutil.which("curl")
    if not curl_bin:
        raise RuntimeError("curl not found for fallback request")
    full_url = url
    if params:
        full_url = f"{url}?{urlencode(params, doseq=True)}"
    cmd = [
        curl_bin,
        "--silent",
        "--show-error",
        "--fail",
        "--location",
        "--compressed",
        "--max-time",
        str(timeout),
        "--header",
        f"User-Agent: {random.choice(USER_AGENTS)}",
        "--header",
        "Accept: application/json, text/plain, */*",
        "--header",
        "Referer: http://search.people.cn/",
        full_url,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    return json.loads(result.stdout)


def fetch_json(session: requests.Session, url: str, timeout: int, params: Optional[Dict[str, object]] = None) -> Dict[str, object]:
    headers = {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "application/json, text/plain, */*",
        "Referer": "http://search.people.cn/",
    }
    try:
        response = session.get(url, headers=headers, params=params or {}, timeout=timeout)
        response.raise_for_status()
        return response.json()
    except requests.HTTPError as exc:
        status_code = exc.response.status_code if exc.response is not None else 0
        if status_code not in {403, 405}:
            raise
        try:
            return fetch_json_via_curl(url, timeout, params=params)
        except Exception:
            raise exc



def discover_people_search_articles(
    session: requests.Session,
    query: str,
    timeout: int,
    page: int,
    page_size: int = DEFAULT_SEARCH_PAGE_SIZE,
) -> Tuple[List[Dict[str, object]], int, int]:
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
        "limit": page_size,
        "hasTitle": True,
        "hasContent": True,
        "isFuzzy": False,
        "type": 7,
        "domain": "cpc.people.com.cn",
        "sortType": 2,
        "startTime": 0,
        "endTime": 0,
    }
    response = session.post(PEOPLE_SEARCH_API, headers=headers, json=payload, timeout=timeout)
    response.raise_for_status()
    response.encoding = "utf-8"
    data = response.json().get("data") or {}
    items = data.get("records") or []
    if not isinstance(items, list):
        items = []
    try:
        total_count = int(data.get("total") or 0)
    except Exception:
        total_count = 0
    try:
        total_pages = int(data.get("pages") or 0)
    except Exception:
        total_pages = 0
    return items, total_pages, total_count


def people_search_item_url(item: Dict[str, object]) -> str:
    for key in ["url", "originUrl", "shareUrl", "externalUrl", "internalUrl"]:
        value = clean_text(str(item.get(key) or ""))
        if value.startswith("http"):
            return value
    article_id = clean_text(str(item.get("id") or item.get("articleId") or ""))
    if article_id:
        return f"https://h5-app.people.cn/h5/detail/normal/{article_id}"
    return ""


def people_search_item_title(item: Dict[str, object]) -> str:
    for key in ["title", "listTitle", "subTitle"]:
        value = BeautifulSoup(str(item.get(key) or ""), "html.parser").get_text("", strip=True)
        value = clean_text(value)
        if value:
            return value
    return ""


def fetch_people_detail(session: requests.Session, article_id: str, timeout: int) -> Dict[str, object]:
    data = fetch_json(session, PEOPLE_DETAIL_API.format(article_id=article_id), timeout)
    item = data.get("item") or {}
    return item if isinstance(item, dict) else {}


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


def extract_people_detail_content(detail: Dict[str, object], fallback_url: str) -> Optional[Dict[str, object]]:
    title = clean_text(str(detail.get("title") or ""))
    if not title or is_video_or_live_title(title):
        return None

    content_html = str(detail.get("content") or "")
    if not content_html:
        return None

    soup = BeautifulSoup(content_html, "html.parser")
    for bad in soup(["script", "style", "noscript", "iframe"]):
        bad.extract()

    paragraphs = []
    for p in soup.find_all("p"):
        text = clean_text(p.get_text(" ", strip=True))
        if text:
            paragraphs.append(text)
    body_text = "\n".join(paragraphs).strip()
    if len(body_text) < 60:
        body_text = clean_text(soup.get_text(" ", strip=True))
    if len(body_text) < 60:
        return None

    published_date = clean_text(str(detail.get("date") or detail.get("publishTime") or "")) or datetime.now().strftime("%Y-%m-%d")
    author = clean_text(str(detail.get("authors") or detail.get("doc_author") or detail.get("author") or "unknown"))
    source_name = clean_text(str(detail.get("source") or "人民网"))
    return {
        "title": title,
        "published_date": published_date,
        "full_text": body_text,
        "images": extract_images(soup, fallback_url),
        "author": author or "unknown",
        "source_name": source_name or "人民网",
    }


def extract_people_search_record_content(record: Dict[str, object], fallback_url: str) -> Optional[Dict[str, object]]:
    title = people_search_item_title(record)
    if not title or is_video_or_live_title(title):
        return None

    content_html = str(record.get("contentOriginal") or "")
    if not content_html:
        return None

    soup = BeautifulSoup(content_html, "html.parser")
    for bad in soup(["script", "style", "noscript", "iframe"]):
        bad.extract()

    paragraphs = []
    for p in soup.find_all("p"):
        text = clean_text(p.get_text(" ", strip=True))
        if text:
            paragraphs.append(text)
    body_text = "\n".join(paragraphs).strip()
    if len(body_text) < 60:
        body_text = clean_text(soup.get_text(" ", strip=True))
    if len(body_text) < 60:
        return None

    published_raw = record.get("displayTime") or record.get("inputTime") or ""
    published_date = clean_text(str(published_raw))
    if published_date.isdigit():
        try:
            published_date = datetime.fromtimestamp(int(published_date) / 1000).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
    if not published_date:
        published_date = datetime.now().strftime("%Y-%m-%d")

    author = clean_text(str(record.get("author") or "unknown"))
    source_name = clean_text(str(record.get("originName") or record.get("belongsName") or "人民网"))
    images = extract_images(soup, fallback_url)
    image_url = clean_text(str(record.get("imageUrl") or ""))
    if image_url and image_url not in images:
        images.insert(0, image_url)
    return {
        "title": title,
        "published_date": published_date,
        "full_text": body_text,
        "images": images,
        "author": author or "unknown",
        "source_name": source_name or "人民网",
    }


def save_output(topic: str, urls: List[str], articles: List[Article], output_root: str = "", output_subdir: str = "") -> Dict[str, str]:
    existing_records, existing_urls, _, _, used_titles = load_existing_overview(topic, output_root=output_root, output_subdir=output_subdir)
    topic_dir = resolve_output_dir(topic, output_root=output_root, output_subdir=output_subdir)
    topic_dir.mkdir(parents=True, exist_ok=True)

    date_label = datetime.now().strftime("%Y-%m-%d")
    safe_topic = sanitize_path_part(topic)
    urls_path = topic_dir / f"{date_label}-{safe_topic}-site-search-urls.txt"
    json_path = topic_dir / f"{date_label}-{safe_topic}.json"
    merged_urls = list(existing_urls)
    for url in urls:
        if url and url not in merged_urls:
            merged_urls.append(url)
    urls_path.write_text("\n".join(merged_urls), encoding="utf-8")

    payload = list(existing_records)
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
                "author": article.author,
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
                    f"- 来源域名: people.com.cn",
                    f"- 来源名称: {article.source_name}",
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
    summary_path = write_source_summary(
        topic,
        output_root=output_root,
        output_subdir=output_subdir,
        article_count=len(payload),
    )
    return {
        "root": str(topic_dir),
        "urls": str(urls_path),
        "json": str(json_path),
        "titles": json.dumps(title_dirs, ensure_ascii=False),
        "summary": str(summary_path),
    }


def run(args: argparse.Namespace) -> int:
    session = make_session()
    topic = args.topic or args.query or "people"
    existing_records, existing_urls, seen_discovered, seen_titles, _ = load_existing_overview(
        topic,
        output_root=args.output_root,
        output_subdir=args.output_subdir,
    )
    existing_count = len(existing_records)
    target_count = max(1, args.limit)
    page = 1
    total_pages = 0
    page_limit = float("inf") if args.crawl_all_pages else max(1, math.ceil(target_count / DEFAULT_SEARCH_PAGE_SIZE))

    discovered_urls: List[str] = list(existing_urls)
    articles: List[Article] = []
    crawl_attempt = 0
    actual_page_size = DEFAULT_SEARCH_PAGE_SIZE
    stagnant_pages = 0

    if existing_count:
        print(f"检测到本地已有文章: {existing_count}，将按总览增量模式继续抓取。")

    while existing_count + len(articles) < target_count and page <= page_limit:
        try:
            search_items, detected_total_pages, total_results = discover_people_search_articles(session, args.query, args.timeout, page)
        except Exception as exc:
            print(f"[discover] people.com.cn page={page}: failed={exc}")
            break

        if search_items:
            actual_page_size = max(1, len(search_items))
            if not args.crawl_all_pages:
                page_limit = max(1, math.ceil(target_count / actual_page_size))
            elif total_results > 0:
                page_limit = max(1, math.ceil(total_results / actual_page_size))

        if detected_total_pages > 0:
            total_pages = detected_total_pages
            page_limit = detected_total_pages if args.crawl_all_pages else min(page_limit, detected_total_pages)

        new_items = []
        for item in search_items:
            url = people_search_item_url(item)
            if not url:
                continue
            if is_video_or_live_url(url):
                continue
            if url in seen_discovered:
                continue
            seen_discovered.add(url)
            new_items.append({"url": url, "title": people_search_item_title(item), "record": item})

        limit_label = "ALL" if args.crawl_all_pages and total_pages <= 0 else int(page_limit)
        if total_results:
            print(f"[discover] people.com.cn page={page}/{limit_label}: new={len(new_items)} total={total_results}")
        else:
            print(f"[discover] people.com.cn page={page}/{limit_label}: new={len(new_items)}")
        if not new_items:
            stagnant_pages += 1
            if not args.crawl_all_pages:
                break
            if stagnant_pages >= 3:
                print(f"[discover] people.com.cn: 连续{stagnant_pages}页无新结果，停止该来源")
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
            parsed = extract_people_search_record_content(item["record"], str(item["url"]))
            if not parsed:
                print("  跳过: 正文不足")
                continue
            combined_text = f"{parsed['title']} {parsed['full_text']}"
            if not query_matches_text(args.query, combined_text):
                print("  跳过: 与查询词不匹配")
                continue
            title_key = normalize_title_text(str(parsed["title"]))
            if title_key and title_key in seen_titles:
                print("  跳过: 标题重复")
                continue
            article = Article(
                id=f"{sanitize_path_part(topic)[:20]}-{int(time.time() * 1000)}-{random.randint(1000, 9999)}",
                title=str(parsed["title"]),
                url=str(item["url"]),
                published_date=str(parsed["published_date"]),
                crawled_at=datetime.now().isoformat(),
                fetch_mode="people_front_search",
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
            time.sleep(max(0, args.delay_ms) / 1000.0)
        page += 1
        time.sleep(0.4)

    print(f"候选URL(同来源去重后): {len(discovered_urls)}")
    print(f"图文抓取成功: {existing_count + len(articles)}/{target_count}")
    if not articles and existing_count == 0:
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
    parser = argparse.ArgumentParser(description="人民网关键词搜索抓取脚本")
    parser.add_argument("--query", required=True, help="搜索关键词")
    parser.add_argument("--topic", default="", help="主题名称")
    parser.add_argument("--limit", type=int, default=50, help="目标抓取文章数")
    parser.add_argument("--timeout", type=int, default=30, help="请求超时秒数")
    parser.add_argument("--delay-ms", type=int, default=900, help="抓取间隔毫秒")
    parser.add_argument("--crawl-all-pages", action="store_true", help="遍历所有存在的页码")
    parser.add_argument("--output-root", default="", help="统一输出根目录，默认当前执行路径")
    parser.add_argument("--output-subdir", default="", help="输出根目录下的附加子目录")
    raise SystemExit(run(parser.parse_args()))


if __name__ == "__main__":
    main()
