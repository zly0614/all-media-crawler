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
from urllib.parse import urljoin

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


TIME_PATTERN = "%Y-%m-%d %H:%M:%S"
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


def article_to_record(topic: str, article: Article) -> Dict[str, object]:
    return {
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


def decode_title(text: str) -> str:
    value = html.unescape(text or "")
    value = re.sub(r"<.*?>", "", value)
    value = value.replace("\xa0", " ").replace("&nbsp", " ").replace(";", " ")
    return clean_text(value)


def is_news_cn_url(url: str) -> bool:
    value = (url or "").strip().lower()
    return value.startswith("https://www.news.cn/") or value.startswith("http://www.news.cn/")


def is_video_or_live_url(url: str) -> bool:
    value = (url or "").lower()
    return any(token in value for token in ["/video", "video.", "/live", "live.", "vod", "shipin", "zhibo", "player"])


def is_video_or_live_title(title: str) -> bool:
    value = clean_text(title).lower()
    return any(token in value for token in ["视频", "直播", "回放", "节目", "短视频"])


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
    mojibake_hits = sum(text.count(token) for token in [
        "鏂", "鍥", "涓", "鐨", "锛", "銆", "鈥", "鍙", "鏈", "鏃", "浠", "鍚", "閲", "闂", "璁", "缃",
    ])
    # Reward Chinese coverage, but strongly penalize classic UTF-8-as-GBK mojibake.
    # Some news.cn pages are valid UTF-8 HTML with lots of Chinese, and a weak penalty
    # can mistakenly score GBK-decoded garbage above the correct UTF-8 text.
    return (
        (chinese / max(length, 1))
        - ((replacement * 3) / max(length, 1))
        - ((latin_noise * 2) / max(length, 1))
        - ((mojibake_hits * 10) / max(length, 1))
    )


def try_fix_utf8_gbk_mojibake(text: str) -> Optional[str]:
    try:
        fixed = text.encode("gbk", errors="ignore").decode("utf-8", errors="ignore")
        if fixed and fixed != text:
            return fixed
    except Exception:
        return None
    return None


def decode_response_text(response: requests.Response, preferred: str = "utf-8") -> str:
    raw = response.content or b""
    if not raw:
        return response.text or ""
    header_encoding = response.encoding if hasattr(response, "encoding") else None
    return decode_html(raw, preferred=preferred, header_encoding=header_encoding)


def decode_html(raw: bytes, preferred: str, header_encoding: Optional[str]) -> str:
    candidates: List[str] = []
    for enc in [header_encoding, detect_meta_charset(raw), "utf-8", "gb18030", "gbk", preferred]:
        if not enc:
            continue
        enc = enc.lower().strip()
        if enc not in candidates:
            candidates.append(enc)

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

        return cloudscraper.create_scraper(browser={"browser": "chrome", "platform": "windows", "mobile": False})
    except Exception:
        return None


def browser_headers(accept: str) -> Dict[str, str]:
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": accept,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate, br, zstd",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "DNT": "1",
        "Priority": "u=1, i",
        "Referer": "https://so.news.cn/",
        "Connection": "keep-alive",
    }


def load_cookie_text(args: argparse.Namespace) -> str:
    if str(args.cookie).strip():
        return str(args.cookie).strip()
    if str(args.cookie_file).strip():
        try:
            return Path(str(args.cookie_file)).read_text(encoding="utf-8").strip()
        except Exception:
            return ""
    return ""


def apply_cookie_to_session(session: requests.Session, cookie_text: str) -> None:
    if not cookie_text:
        return
    session.headers.update({"Cookie": cookie_text})


def search_api_headers() -> Dict[str, str]:
    headers = browser_headers("application/json, text/plain, */*")
    headers.update(
        {
            "sec-ch-ua": '"Chromium";v="146", "Not-A.Brand";v="24", "Google Chrome";v="146"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-origin",
            "X-Requested-With": "XMLHttpRequest",
        }
    )
    return headers


def html_page_headers() -> Dict[str, str]:
    headers = browser_headers("text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8")
    headers.update(
        {
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "sec-ch-ua": '"Chromium";v="146", "Not-A.Brand";v="24", "Google Chrome";v="146"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
        }
    )
    return headers


def request_with_fallback(
    session: requests.Session,
    scraper,
    url: str,
    timeout: int,
    headers: Dict[str, str],
) -> Optional[requests.Response]:
    try:
        response = session.get(url, headers=headers, timeout=timeout, allow_redirects=True)
        if response.status_code < 400:
            return response
        raise RuntimeError(f"HTTP {response.status_code}")
    except SSLError:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        try:
            response = session.get(url, headers=headers, timeout=timeout, allow_redirects=True, verify=False)
            if response.status_code < 400:
                return response
        except Exception:
            pass
    except Exception:
        pass

    if scraper is not None:
        try:
            response = scraper.get(url, headers=headers, timeout=timeout)
            if response.status_code < 400:
                return response
        except Exception:
            pass
    return None


def warm_up_search_session(session: requests.Session, scraper, timeout: int) -> None:
    request_with_fallback(
        session=session,
        scraper=scraper,
        url="https://so.news.cn/",
        timeout=timeout,
        headers=html_page_headers(),
    )


def build_search_url(language: str, page_no: int, only_title: int, by_relativity: int, keyword: str) -> str:
    return SEARCH_PATTERN.format(
        lang=language,
        page=page_no,
        only_title=only_title,
        by_relativity=by_relativity,
        keyword=requests.utils.quote(keyword),
    )


def fetch_search_page(
    session: requests.Session,
    scraper,
    query: str,
    timeout: int,
    page_no: int,
    language: str,
    only_title: int,
    by_relativity: int,
) -> Tuple[List[Dict[str, object]], int, int]:
    url = build_search_url(language, page_no, only_title, by_relativity, query)
    response = request_with_fallback(
        session=session,
        scraper=scraper,
        url=url,
        timeout=timeout,
        headers=search_api_headers(),
    )
    if response is None:
        raise RuntimeError("search response is empty")
    data = json.loads(decode_response_text(response, preferred="utf-8"))
    content = data.get("content") or {}
    if not isinstance(content, dict):
        content = {}
    items = content.get("results") or []
    if not isinstance(items, list):
        items = []
    total_pages = int(content.get("pageCount") or 0)
    total_results = int(content.get("resultCount") or 0)
    return items, total_pages, total_results


def fetch_html(session: requests.Session, scraper, url: str, timeout: int, encoding: str = "utf-8") -> Optional[str]:
    response = request_with_fallback(
        session=session,
        scraper=scraper,
        url=url,
        timeout=timeout,
        headers=html_page_headers(),
    )
    if response is None:
        return None
    header_encoding = response.encoding if hasattr(response, "encoding") else None
    return decode_html(response.content, preferred=encoding, header_encoding=header_encoding)


def is_news_page(soup: BeautifulSoup) -> bool:
    return soup.find("div", id="detail") is not None


def extract_time(soup: BeautifulSoup) -> str:
    candidates: List[str] = []
    for tag in soup.select("meta[property='article:published_time'], meta[name='publishdate'], meta[name='pubdate'], meta[name='PubDate']"):
        value = clean_text(tag.get("content", ""))
        if value:
            candidates.append(value)
    text = soup.get_text(" ", strip=True)
    match = re.search(r"(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}(?:日)?(?:\s+\d{1,2}:\d{1,2}(?::\d{1,2})?)?)", text)
    if match:
        candidates.append(match.group(1))
    return candidates[0] if candidates else datetime.now().strftime(TIME_PATTERN)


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
        if src in seen:
            continue
        seen.add(src)
        images.append(src)
        if len(images) >= max_images:
            break
    return images


def extract_article_content(html_text: str, base_url: str) -> Optional[Dict[str, object]]:
    soup = BeautifulSoup(html_text, "html.parser")
    if not is_news_page(soup):
        return None

    title = ""
    if soup.title and soup.title.text:
        title = clean_text(soup.title.text)
    if not title:
        h1 = soup.find("h1")
        if h1:
            title = clean_text(h1.get_text(" ", strip=True))
    title = re.sub(r"\s*[-|_]+\s*(新华网|新华全媒|新华财经).*$", "", title).strip() or "无标题"
    if is_video_or_live_title(title):
        return None

    detail = soup.find("div", id="detail")
    paragraphs: List[str] = []
    if detail:
        paragraphs = [clean_text(p.get_text(" ", strip=True)) for p in detail.find_all("p")]
        paragraphs = [p for p in paragraphs if p]

    if not paragraphs:
        paragraphs = [clean_text(p.get_text(" ", strip=True)) for p in soup.find_all("p")]
        paragraphs = [p for p in paragraphs if len(p) >= 20]

    full_text = "\n".join(paragraphs).strip()
    if len(full_text) < 120:
        return None

    return {
        "title": title,
        "published_date": extract_time(soup),
        "full_text": full_text,
        "images": extract_images(soup, base_url),
    }


def save_output(
    topic: str,
    urls: List[str],
    articles: List[Article],
    output_root: str = "",
    output_subdir: str = "",
    existing_records: Optional[List[Dict[str, object]]] = None,
    existing_urls: Optional[List[str]] = None,
    existing_folder_names: Optional[Set[str]] = None,
) -> Dict[str, str]:
    root_dir = resolve_output_dir(topic, output_root=output_root, output_subdir=output_subdir)
    root_dir.mkdir(parents=True, exist_ok=True)

    date_label = datetime.now().strftime("%Y-%m-%d")
    safe_topic = sanitize_path_part(topic)
    urls_path = root_dir / f"{date_label}-{safe_topic}-site-search-urls.txt"
    json_path = root_dir / f"{date_label}-{safe_topic}.json"
    merged_urls = list(existing_urls or [])
    for url in urls:
        if url and url not in merged_urls:
            merged_urls.append(url)
    urls_path.write_text("\n".join(merged_urls), encoding="utf-8")

    payload = list(existing_records or [])
    used_folder_names: Set[str] = set(existing_folder_names or set())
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
    summary_path = write_source_summary(
        topic,
        output_root=output_root,
        output_subdir=output_subdir,
        article_count=len(payload),
    )
    return {
        "root": str(root_dir),
        "urls": str(urls_path),
        "json": str(json_path),
        "titles": json.dumps(title_dirs, ensure_ascii=False),
        "summary": str(summary_path),
    }


def run(args: argparse.Namespace) -> int:
    session = make_session()
    scraper = maybe_cloudscraper()
    cookie_text = load_cookie_text(args)
    apply_cookie_to_session(session, cookie_text)
    if scraper is not None and cookie_text:
        try:
            scraper.headers.update({"Cookie": cookie_text})
        except Exception:
            pass
    warm_up_search_session(session, scraper, args.timeout)
    topic = args.topic or args.query or "news_cn"
    if args.force_recrawl:
        existing_records, existing_urls, seen_urls, seen_titles, existing_folder_names = [], [], set(), set(), set()
    else:
        existing_records, existing_urls, seen_urls, seen_titles, existing_folder_names = load_existing_overview(
            topic,
            output_root=args.output_root,
            output_subdir=args.output_subdir,
        )
    existing_count = len(existing_records)
    target_count = max(1, args.limit)
    page_no = 1
    total_pages = 0
    page_limit = args.max_pages if args.crawl_all_pages else max(1, math.ceil(target_count / DEFAULT_SEARCH_PAGE_SIZE))

    discovered_urls: List[str] = list(existing_urls)
    articles: List[Article] = []
    crawl_attempt = 0

    if args.force_recrawl:
        print("已启用强制重抓：忽略现有 URL/标题/JSON 去重状态。")
    elif existing_count:
        print(f"检测到本地已有文章: {existing_count}，将按增量模式继续抓取。")

    while existing_count + len(articles) < target_count and page_no <= page_limit:
        try:
            items, detected_total_pages, total_results = fetch_search_page(
                session=session,
                scraper=scraper,
                query=args.query,
                timeout=args.timeout,
                page_no=page_no,
                language=args.language,
                only_title=args.only_title,
                by_relativity=args.by_relativity,
            )
        except Exception as exc:
            print(f"[discover] news.cn page={page_no}: failed={exc}")
            break

        if detected_total_pages > 0:
            total_pages = detected_total_pages
            if args.crawl_all_pages:
                page_limit = min(args.max_pages, detected_total_pages)
            else:
                page_limit = min(page_limit, detected_total_pages)

        new_items: List[Dict[str, object]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            url = clean_text(str(item.get("url") or ""))
            if not url or url in seen_urls:
                continue
            if not is_news_cn_url(url) or is_video_or_live_url(url):
                continue
            seen_urls.add(url)
            new_items.append(item)

        limit_label = "ALL" if args.crawl_all_pages else int(page_limit)
        if total_results:
            print(f"[discover] news.cn page={page_no}/{limit_label}: new={len(new_items)} total={total_results}")
        else:
            print(f"[discover] news.cn page={page_no}/{limit_label}: new={len(new_items)}")
        if not new_items:
            if not args.crawl_all_pages:
                break
            if page_no >= page_limit:
                print("[discover] news.cn: ???????????????????")
                break
            page_no += 1
            time.sleep(0.2)
            continue

        for item in new_items:
            if existing_count + len(articles) >= target_count:
                break

            url = clean_text(str(item.get("url") or ""))
            raw_title = decode_title(str(item.get("title") or ""))
            raw_title_key = normalize_title_text(raw_title)
            if raw_title_key and raw_title_key in seen_titles:
                print("  跳过: 标题重复")
                continue

            crawl_attempt += 1
            print(f"[crawl {crawl_attempt}] {url}")
            html_text = fetch_html(session, scraper, url, args.timeout, "utf-8")
            if not html_text:
                print("  失败: 无法拉取HTML")
                continue

            parsed = extract_article_content(html_text, url)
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
                published_date=str(parsed["published_date"] or item.get("pubtime") or datetime.now().strftime(TIME_PATTERN)),
                crawled_at=datetime.now().isoformat(),
                fetch_mode="news_cn_requests",
                full_text=str(parsed["full_text"]),
                images=list(parsed["images"]),
            )
            if title_key:
                seen_titles.add(title_key)
            elif raw_title_key:
                seen_titles.add(raw_title_key)
            articles.append(article)
            discovered_urls.append(article.url)
            print(f"  成功: {article.title[:50]} ({len(article.full_text)}字)")
            time.sleep(max(0, args.delay_ms) / 1000.0)

        page_no += 1
        time.sleep(0.4)

    print(f"候选URL(同来源去重后): {len(discovered_urls)}")
    print(f"图文抓取成功: {existing_count + len(articles)}/{target_count}")
    if not articles and existing_count == 0:
        print("没有抓到有效文章。")
        return 4

    out = save_output(
        topic,
        discovered_urls,
        articles,
        output_root=args.output_root,
        output_subdir=args.output_subdir,
        existing_records=existing_records,
        existing_urls=existing_urls,
        existing_folder_names=existing_folder_names,
    )
    print("\n完成")
    print("输出根目录:", out["root"])
    print("URL清单:", out["urls"])
    print("JSON:", out["json"])
    print("标题目录映射:", out["titles"])
    return 0


def main() -> None:
    setup_stdout_encoding()
    parser = argparse.ArgumentParser(description="新华网搜索抓取脚本（参考 Scrapy 逻辑）")
    parser.add_argument("--query", required=True, help="搜索关键词")
    parser.add_argument("--topic", default="", help="主题名称")
    parser.add_argument("--limit", type=int, default=50, help="目标抓取文章数")
    parser.add_argument("--timeout", type=int, default=30, help="请求超时秒数")
    parser.add_argument("--delay-ms", type=int, default=900, help="抓取间隔毫秒")
    parser.add_argument("--crawl-all-pages", action="store_true", help="遍历所有存在的页码")
    parser.add_argument("--output-root", default="", help="统一输出根目录，默认当前执行路径")
    parser.add_argument("--output-subdir", default="", help="输出根目录下的附加子目录")
    parser.add_argument("--language", default=DEFAULT_LANGUAGE, help="搜索语言，默认 cn")
    parser.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES, help="最大搜索页数")
    parser.add_argument("--only-title", type=int, default=DEFAULT_ONLY_TITLE, help="searchFields 参数")
    parser.add_argument("--by-relativity", type=int, default=DEFAULT_BY_RELATIVITY, help="sortField 参数")
    parser.add_argument("--cookie", default="", help="搜索请求使用的 Cookie 字符串")
    parser.add_argument("--cookie-file", default="", help="Cookie 文件路径")
    parser.add_argument("--force-recrawl", action="store_true", help="忽略现有输出，按全新任务重新抓取")
    raise SystemExit(run(parser.parse_args()))


if __name__ == "__main__":
    main()
