#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import io
import json
import math
import random
import re
import string
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import quote, urljoin

import requests
import urllib3
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from requests.exceptions import SSLError
from urllib3.util.retry import Retry

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from scripts.output_overview import load_existing_overview, resolve_output_dir, write_source_summary


DEFAULT_SEARCH_PAGE_SIZE = 10
DEFAULT_MAX_PAGES = 300
SOHU_SEARCH_API = "https://odin.sohu.com/odin/api/search/blockdata"

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36",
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
    author: str = "unknown"


def article_to_record(topic: str, article: Article) -> Dict[str, object]:
    return {
        "id": article.id,
        "title": article.title,
        "topic": topic,
        "url": article.url,
        "source": "sohu.com",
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


def normalize_title_text(text: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", clean_text(text).lower())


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


def browser_headers(accept: str) -> Dict[str, str]:
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": accept,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate, br, zstd",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "Connection": "keep-alive",
        "Referer": "https://search.sohu.com/",
    }


def sohu_api_headers(query: str) -> Dict[str, str]:
    headers = browser_headers("application/json, text/plain, */*")
    headers.update(
        {
            "Content-Type": "application/json",
            "Origin": "https://search.sohu.com",
            "Referer": f"https://search.sohu.com/?keyword={quote(query)}",
            "sec-ch-ua": '"Chromium";v="146", "Not-A.Brand";v="24", "Google Chrome";v="146"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-site",
        }
    )
    return headers


def make_trace_id(prefix: str = "") -> str:
    millis = str(int(time.time() * 1000))
    suffix = "".join(random.choices(string.ascii_letters + string.digits, k=6))
    return f"{millis}{prefix}{suffix}"


def detect_meta_charset(raw: bytes) -> Optional[str]:
    head = raw[:4096].decode("ascii", errors="ignore").lower()
    match = re.search(r'charset=["\']?([a-z0-9_\-]+)', head)
    return match.group(1).strip() if match else None


def text_quality_score(text: str) -> float:
    if not text:
        return -1.0
    length = len(text)
    chinese = len(re.findall(r"[\u4e00-\u9fff]", text))
    replacement = text.count("\ufffd")
    latin_noise = len(re.findall(r"[ÃÂÐÕÎæøåçðþ]", text))
    return (chinese / max(length, 1)) - (replacement / max(length, 1)) - (latin_noise / max(length, 1))


def try_fix_utf8_gbk_mojibake(text: str) -> Optional[str]:
    try:
        fixed = text.encode("gbk", errors="ignore").decode("utf-8", errors="ignore")
        if fixed and fixed != text:
            return fixed
    except Exception:
        return None
    return None


def decode_html(raw: bytes, preferred: str, header_encoding: Optional[str]) -> str:
    trusted_utf8_candidates = [header_encoding, detect_meta_charset(raw), preferred]
    trusted_utf8 = any(
        (enc or "").strip().lower().replace("_", "-") in {"utf-8", "utf8"}
        for enc in trusted_utf8_candidates
    )
    if trusted_utf8:
        try:
            return raw.decode("utf-8", errors="replace")
        except Exception:
            pass

    candidates: List[str] = []
    for enc in [header_encoding, detect_meta_charset(raw), "utf-8", "gb18030", "gbk", preferred]:
        if not enc:
            continue
        key = enc.lower().strip()
        if key not in candidates:
            candidates.append(key)

    best = ""
    best_score = -9e9
    for enc in candidates:
        try:
            text = raw.decode(enc, errors="replace")
        except Exception:
            continue
        for candidate in [text, try_fix_utf8_gbk_mojibake(text) or ""]:
            if not candidate:
                continue
            score = text_quality_score(candidate)
            if score > best_score:
                best_score = score
                best = candidate
    return best or raw.decode("utf-8", errors="replace")


def fetch_html(session: requests.Session, url: str, timeout: int, encoding: str = "utf-8") -> Optional[str]:
    headers = browser_headers("text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8")
    headers.update(
        {
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
        }
    )
    try:
        response = session.get(url, headers=headers, timeout=timeout, allow_redirects=True)
        if response.status_code >= 400:
            raise RuntimeError(f"HTTP {response.status_code}")
        header_encoding = response.encoding if hasattr(response, "encoding") else None
        return decode_html(response.content, preferred=encoding, header_encoding=header_encoding)
    except SSLError:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        try:
            response = session.get(url, headers=headers, timeout=timeout, allow_redirects=True, verify=False)
            if response.status_code >= 400:
                return None
            header_encoding = response.encoding if hasattr(response, "encoding") else None
            return decode_html(response.content, preferred=encoding, header_encoding=header_encoding)
        except Exception:
            return None
    except Exception:
        return None


def warm_up_sohu_session(session: requests.Session, query: str, timeout: int) -> None:
    search_url = build_search_url(query, 1)
    headers = browser_headers("text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8")
    try:
        session.get(search_url, headers=headers, timeout=timeout, allow_redirects=True)
    except Exception:
        pass


def is_sohu_article_url(url: str) -> bool:
    value = clean_text(url).lower()
    if not value.startswith("http"):
        return False
    return bool(re.match(r"https?://(?:www\.)?sohu\.com/a/\d+_", value))


def is_video_or_live_url(url: str) -> bool:
    value = (url or "").lower()
    return any(token in value for token in ["/live", "live.", "/video", "video.", "player", "zhibo", "shipin"])


def is_video_or_live_title(title: str) -> bool:
    value = clean_text(title)
    return any(token in value for token in ["视频", "直播", "回放", "短视频", "节目"])


def build_search_url(query: str, page_no: int) -> str:
    base = f"https://search.sohu.com/?keyword={quote(query)}"
    if page_no <= 1:
        return base
    return f"{base}&page={page_no}"


def fetch_sohu_search_page(
    session: requests.Session,
    query: str,
    page_no: int,
    per_page_limit: int,
    pv_id: str,
    timeout: int,
) -> Tuple[List[Dict[str, str]], int]:
    payload = {
        "pvId": pv_id,
        "pageId": make_trace_id(),
        "mainContent": {"productId": 1163, "productType": 13, "secureScore": 100, "categoryId": 47},
        "resourceList": [
            {
                "tplCompKey": "news-list",
                "content": {
                    "productId": "20001",
                    "productType": "107",
                    "page": str(page_no),
                    "size": str(per_page_limit),
                    "spm": "smpc.csrpage.news-list",
                    "requestId": make_trace_id(),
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
        headers=sohu_api_headers(query),
        json=payload,
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    news_list = ((data.get("data") or {}).get("news-list") or {}).get("list") or []
    if not isinstance(news_list, list):
        news_list = []

    found: List[Dict[str, str]] = []
    seen: Set[str] = set()
    for item in news_list:
        if not isinstance(item, dict):
            continue
        href = clean_text(str(item.get("url") or ""))
        title = clean_text(str(item.get("title") or ""))
        if not is_sohu_article_url(href):
            continue
        if is_video_or_live_url(href):
            continue
        if href in seen:
            continue
        seen.add(href)
        found.append({"url": href, "title": title})

    detected_pages = page_no + 1 if len(news_list) >= per_page_limit else page_no
    return found, detected_pages


def extract_time(soup: BeautifulSoup) -> str:
    candidates: List[str] = []
    for tag in soup.select("meta[property='article:published_time'], meta[name='publishdate'], meta[name='pubdate'], meta[itemprop='datePublished']"):
        value = clean_text(tag.get("content", ""))
        if value:
            candidates.append(value)
    text = soup.get_text(" ", strip=True)
    match = re.search(r"(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}(?:日)?(?:\s+\d{1,2}:\d{1,2}(?::\d{1,2})?)?)", text)
    if match:
        candidates.append(match.group(1))
    return candidates[0] if candidates else datetime.now().strftime("%Y-%m-%d")


def extract_images(container: BeautifulSoup, base_url: str, max_images: int = 20) -> List[str]:
    images: List[str] = []
    seen: Set[str] = set()
    for img in container.find_all("img"):
        src = clean_text(img.get("src") or img.get("data-src") or "")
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
        if any(token in src.lower() for token in ["/logo", "sohu", "icon"]):
            continue
        if src in seen:
            continue
        seen.add(src)
        images.append(src)
        if len(images) >= max_images:
            break
    return images


def extract_sohu_article_content(html_text: str, base_url: str) -> Optional[Dict[str, object]]:
    soup = BeautifulSoup(html_text, "html.parser")

    title = clean_text((soup.find("h1") or soup.title).get_text(" ", strip=True) if (soup.find("h1") or soup.title) else "")
    title = re.sub(r"\s*[-|_]+\s*搜狐.*$", "", title).strip()
    if not title or is_video_or_live_title(title):
        return None

    for bad in soup(["script", "style", "noscript", "iframe", "header", "footer", "nav", "aside"]):
        bad.extract()

    selectors = [
        "article",
        ".article",
        ".article-main",
        ".text",
        ".article-content",
        ".content",
        "#mp-editor",
        ".sohu-article",
    ]
    container = None
    for selector in selectors:
        node = soup.select_one(selector)
        if node:
            text = clean_text(node.get_text(" ", strip=True))
            if len(text) > 120:
                container = node
                break

    if container is None:
        paragraphs = [clean_text(p.get_text(" ", strip=True)) for p in soup.find_all("p")]
        paragraphs = [p for p in paragraphs if len(p) >= 20]
        full_text = "\n".join(paragraphs).strip()
        images = extract_images(soup, base_url)
    else:
        paragraphs = [clean_text(p.get_text(" ", strip=True)) for p in container.find_all("p")]
        paragraphs = [p for p in paragraphs if p]
        if not paragraphs:
            paragraphs = [clean_text(container.get_text(" ", strip=True))]
        full_text = "\n".join(paragraphs).strip()
        images = extract_images(container, base_url)

    if len(full_text) < 120:
        return None

    author = clean_text((soup.select_one('meta[name="author"]') or {}).get("content", "")) or "unknown"
    return {
        "title": title,
        "published_date": extract_time(soup),
        "full_text": full_text,
        "images": images,
        "author": author,
    }


def save_output(topic: str, urls: List[str], articles: List[Article], output_root: str = "", output_subdir: str = "") -> Dict[str, str]:
    existing_records, existing_urls, _, _, used_folder_names = load_existing_overview(topic, output_root=output_root, output_subdir=output_subdir)
    root_dir = resolve_output_dir(topic, output_root=output_root, output_subdir=output_subdir)
    root_dir.mkdir(parents=True, exist_ok=True)

    date_label = datetime.now().strftime("%Y-%m-%d")
    safe_topic = sanitize_path_part(topic)
    urls_path = root_dir / f"{date_label}-{safe_topic}-site-search-urls.txt"
    json_path = root_dir / f"{date_label}-{safe_topic}.json"

    merged_urls = list(existing_urls)
    for url in urls:
        if url and url not in merged_urls:
            merged_urls.append(url)
    urls_path.write_text("\n".join(merged_urls), encoding="utf-8")

    payload = list(existing_records)
    title_dirs: Dict[str, str] = {}
    for article in articles:
        record = article_to_record(topic, article)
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
                    "- 来源域名: sohu.com",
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
    summary_path = write_source_summary(topic, output_root=output_root, output_subdir=output_subdir)
    return {
        "root": str(root_dir),
        "urls": str(urls_path),
        "json": str(json_path),
        "titles": json.dumps(title_dirs, ensure_ascii=False),
        "summary": str(summary_path),
    }


def run(args: argparse.Namespace) -> int:
    session = make_session()
    warm_up_sohu_session(session, args.query, args.timeout)
    pv_id = make_trace_id()
    topic = args.topic or args.query or "sohu"
    target_count = max(1, args.limit)
    page_no = 1
    page_limit = args.max_pages if args.crawl_all_pages else max(1, math.ceil(target_count / DEFAULT_SEARCH_PAGE_SIZE))

    existing_records, existing_urls, _, existing_titles, _ = load_existing_overview(
        topic,
        output_root=args.output_root,
        output_subdir=args.output_subdir,
    )
    existing_count = len(existing_records)
    if existing_count:
        print(f"检测到本地已有文章: {existing_count}，将按总览增量模式继续抓取。")

    discovered_urls: List[str] = list(existing_urls)
    seen_urls: Set[str] = set(existing_urls)
    seen_titles: Set[str] = set(existing_titles)
    articles: List[Article] = []
    crawl_attempt = 0

    while existing_count + len(articles) < target_count and page_no <= page_limit:
        try:
            items, detected_total_pages = fetch_sohu_search_page(
                session=session,
                query=args.query,
                page_no=page_no,
                per_page_limit=args.per_page_limit,
                pv_id=pv_id,
                timeout=args.timeout,
            )
        except Exception as exc:
            print(f"[discover] sohu.com page={page_no}: failed={exc}")
            break

        if detected_total_pages > 0:
            if args.crawl_all_pages:
                page_limit = min(args.max_pages, detected_total_pages)
            else:
                page_limit = min(page_limit, detected_total_pages)

        new_items: List[Dict[str, str]] = []
        for item in items:
            url = clean_text(str(item.get("url") or ""))
            if not url or url in seen_urls:
                continue
            if not is_sohu_article_url(url) or is_video_or_live_url(url):
                continue
            seen_urls.add(url)
            new_items.append(item)

        limit_label = "ALL" if args.crawl_all_pages else int(page_limit)
        print(f"[discover] sohu.com page={page_no}/{limit_label}: new={len(new_items)}")

        if not new_items:
            if page_no >= page_limit:
                print("[discover] sohu.com: 已遍历完所有搜索页且无新增，停止该来源")
                break
            page_no += 1
            time.sleep(0.2)
            continue

        for item in new_items:
            if existing_count + len(articles) >= target_count:
                break

            url = clean_text(str(item.get("url") or ""))
            raw_title = clean_text(str(item.get("title") or ""))
            raw_title_key = normalize_title_text(raw_title)
            if raw_title_key and raw_title_key in seen_titles:
                print("  跳过: 标题重复")
                continue

            crawl_attempt += 1
            print(f"[crawl {crawl_attempt}] {url}")
            html_text = fetch_html(session, url, args.timeout, "utf-8")
            if not html_text:
                print("  失败: 无法拉取HTML")
                continue

            parsed = extract_sohu_article_content(html_text, url)
            if not parsed:
                print("  跳过: 非新闻页或正文不足")
                continue

            title_key = normalize_title_text(str(parsed["title"]))
            if title_key and title_key in seen_titles:
                print("  跳过: 标题重复")
                continue

            article = Article(
                id=f"{sanitize_path_part(topic)[:20]}-{int(time.time() * 1000)}-{random.randint(1000, 9999)}",
                title=str(parsed["title"]),
                url=url,
                published_date=str(parsed["published_date"] or datetime.now().strftime("%Y-%m-%d")),
                crawled_at=datetime.now().isoformat(),
                fetch_mode="sohu_browser_search",
                full_text=str(parsed["full_text"]),
                images=list(parsed["images"]),
                author=str(parsed["author"]),
            )
            seen_titles.add(title_key or raw_title_key)
            articles.append(article)
            if article.url not in discovered_urls:
                discovered_urls.append(article.url)
            print(f"  成功: {article.title[:50]} ({len(article.full_text)}字)")
            time.sleep(max(0, args.delay_ms) / 1000.0)

        page_no += 1
        time.sleep(0.2)

    print(f"候选URL(同来源去重后): {len(discovered_urls)}")
    print(f"本地已有文章: {existing_count}")
    print(f"本轮新增文章: {len(articles)}")
    print(f"当前累计文章: {existing_count + len(articles)}/{target_count}")
    if not articles and existing_count == 0:
        print("没有抓到有效文章。")
        return 4

    out = save_output(topic, discovered_urls, articles, output_root=args.output_root, output_subdir=args.output_subdir)
    print("\n完成")
    print("输出根目录:", out["root"])
    print("URL清单:", out["urls"])
    print("JSON:", out["json"])
    print("标题目录映射:", out["titles"])
    print("summary:", out["summary"])
    return 0


def main() -> None:
    setup_stdout_encoding()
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
    raise SystemExit(run(parser.parse_args()))


if __name__ == "__main__":
    main()
