#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
站内搜索新闻爬虫（Python版）

流程：
1) 对每个新闻站调用站内搜索 URL
2) 解析搜索结果中的同域文章链接
3) 抓取文章页并提取标题/发布时间/正文/图片
4) 输出 JSON + Markdown

反爬策略：
- requests Session + Retry + 随机 UA
- 失败时可选 cloudscraper 兜底（安装后自动启用）
"""

from __future__ import annotations

import argparse
import html
import json
import math
import random
import re
import sys
import time
import io
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import parse_qs, quote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from requests.exceptions import SSLError
from urllib3.util.retry import Retry
import urllib3

ROOT_DIR = Path(__file__).resolve().parents[3]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from scripts.output_overview import load_existing_overview, resolve_output_dir, write_source_summary


DEFAULT_SITE_SEARCH = {
    "news.cn": "https://so.news.cn/?keyword={query}",
    "people.com.cn": "https://search.people.cn/s?keyword={query}",
    "paper.people.com.cn": "http://paper.people.com.cn/",
    "cctv.com": "https://search.cctv.com/search.php?qtext={query}&type=web",
    "chinanews.com.cn": "https://sou.chinanews.com/search.do?q={query}",
    "farmer.com.cn": "https://www.farmer.com.cn/farmer/search.shtml?key={query}&id=",
    "sohu.com": "https://search.sohu.com/?keyword={query}",
    "weibo.com": "https://s.weibo.com/weibo?q={query}",
    "brownfieldagnews.com": "https://www.brownfieldagnews.com/?s={query}",
    "agriculture.com": "https://www.agriculture.com/search?q={query}",
    "timesofindia.indiatimes.com": "https://timesofindia.indiatimes.com/topic/{query}",
}

DEFAULT_SITE_ENCODING = {
    "news.cn": "utf-8",
    "people.com.cn": "utf-8",
    "paper.people.com.cn": "utf-8",
    "cctv.com": "gbk",
    "chinanews.com.cn": "gb18030",
    "farmer.com.cn": "utf-8",
    "sohu.com": "utf-8",
    "weibo.com": "utf-8",
    "brownfieldagnews.com": "utf-8",
    "agriculture.com": "utf-8",
    "timesofindia.indiatimes.com": "utf-8",
}

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
]

REFERENCE_SITE_SOURCES_PATH = Path(__file__).resolve().parent.parent / "reference" / "SITE-SOURCES.json"


def load_site_sources_from_reference() -> tuple[Dict[str, str], Dict[str, str]]:
    """Load site search URLs and encodings from reference/SITE-SOURCES.json."""
    if REFERENCE_SITE_SOURCES_PATH.exists():
        try:
            data = json.loads(REFERENCE_SITE_SOURCES_PATH.read_text(encoding="utf-8"))
            sites = data.get("sites", {})
            search_map: Dict[str, str] = {}
            encoding_map: Dict[str, str] = {}
            for domain, item in sites.items():
                if isinstance(item, dict):
                    search_url = item.get("searchUrl")
                    encoding = item.get("encoding", "utf-8")
                    if search_url:
                        search_map[domain] = search_url
                        encoding_map[domain] = encoding
            if search_map:
                return search_map, encoding_map
        except Exception:
            pass
    return DEFAULT_SITE_SEARCH, DEFAULT_SITE_ENCODING


SITE_SEARCH, SITE_ENCODING = load_site_sources_from_reference()


EXTERNAL_BROWSER_FALLBACK_DOMAINS = {
    "brownfieldagnews.com",
    "agriculture.com",
}

TRACKING_IMAGE_TOKENS = (
    "/adsct",
    "analytics.twitter.com",
    "t.co/i/",
    "facebook.com/tr",
    "doubleclick.net",
    "googletagmanager.com",
    "google-analytics.com",
    "addtoany",
    "brn-twitter",
    "brn-facebook",
    "brn-youtube",
    "brn-linkedin",
    "outbrain",
    "taboola",
)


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


def setup_stdout_encoding() -> None:
    """Ensure UTF-8 console output on Windows terminals."""
    if sys.platform.startswith("win"):
        try:
            sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
            sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
        except Exception:
            pass


def maybe_cloudscraper():
    try:
        import cloudscraper  # type: ignore

        return cloudscraper.create_scraper(
            browser={"browser": "chrome", "platform": "windows", "mobile": False}
        )
    except Exception:
        return None


def is_same_domain(url: str, domain: str) -> bool:
    try:
        host = urlparse(url).hostname or ""
        host = host.lower()
        return host == domain or host.endswith("." + domain)
    except Exception:
        return False


def domain_needs_browser_fallback(url: str) -> bool:
    host = (urlparse(url or "").hostname or "").lower()
    return any(host == domain or host.endswith("." + domain) for domain in EXTERNAL_BROWSER_FALLBACK_DOMAINS)


def looks_like_cloudflare_challenge(text: str) -> bool:
    lowered = (text or "").lower()
    return (
        "attention required" in lowered
        and "cloudflare" in lowered
    ) or "cf-browser-verification" in lowered


def looks_like_search_page(url: str) -> bool:
    u = url.lower()
    return any(x in u for x in ["search", "sou", "query", "keyword", "/s?"])


def looks_like_listing_page(url: str) -> bool:
    u = (url or "").lower()
    parsed = urlparse(u)
    path = parsed.path or ""
    return (
        path in {"", "/"}
        or path.endswith("/sitemap.shtml")
        or path.endswith("/index.shtml")
        or path.endswith("/list.shtml")
        or "/list/" in path
        or "/column/" in path
        or "/channel/" in path
    )


def is_brownfield_article_url(url: str) -> bool:
    if not is_same_domain(url, "brownfieldagnews.com"):
        return False
    path = (urlparse(url).path or "").lower()
    if path.startswith(("/news/", "/market-news/")):
        return True
    return False


def is_timesofindia_article_url(url: str) -> bool:
    if not is_same_domain(url, "timesofindia.indiatimes.com"):
        return False
    path = (urlparse(url).path or "").lower()
    return "/articleshow/" in path and path.endswith(".cms")


def is_agriculture_article_url(url: str) -> bool:
    if not is_same_domain(url, "agriculture.com"):
        return False
    parsed = urlparse(url)
    path = (parsed.path or "").lower()
    if not path or path in {"/", "/search"}:
        return False
    if "/search" in path:
        return False
    return True


VIDEO_LIVE_URL_TOKENS = [
    "/video",
    "video.",
    "type=video",
    "/live",
    "live.",
    "type=live",
    "zhibo",
    "shipin",
    "vplay",
    "player",
    "/vod",
]

VIDEO_LIVE_TITLE_TOKENS = [
    "视频",
    "直播",
    "回放",
    "实况",
    "短视频",
    "直播间",
    "节目回看",
]


def is_video_or_live_url(url: str) -> bool:
    u = (url or "").lower()
    return any(t in u for t in VIDEO_LIVE_URL_TOKENS)


def is_video_or_live_title(title: str) -> bool:
    t = (title or "").strip().lower()
    return any(k.lower() in t for k in VIDEO_LIVE_TITLE_TOKENS)


def clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text


def sanitize_path_part(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", (name or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned or "unknown"


def normalize_title_for_dedup(title: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", clean_text(title).lower())


def detect_meta_charset(raw: bytes) -> Optional[str]:
    head = raw[:4096].decode("ascii", errors="ignore").lower()
    m = re.search(r'charset=["\']?([a-z0-9_\-]+)', head)
    if m:
        return m.group(1).strip()
    return None


def text_quality_score(text: str) -> float:
    if not text:
        return -1.0
    length = len(text)
    chinese = len(re.findall(r"[\u4e00-\u9fff]", text))
    replacement = text.count("\ufffd")
    latin_noise = len(re.findall(r"[ÃÂÐÕÎæøåçðþ]", text))
    mojibake_punc = len(re.findall(r"[鈥銆锛锟锝锘�]", text))
    common = "的是在人有和了这中大为上个国我以要他时来用们生到作地于出就分对成会可主发年动同工也能下过子说产种面而方后多定行学法所民得经十三之进着等部度家电力里如水化高自二理起小物现实加量都两体制机当使点从业本去把性好应开它合还因由其些然前外天政四日那社义事平"
    common_hits = sum(text.count(ch) for ch in common)
    suspicious_cjk = sum(text.count(ch) for ch in "鈥锛锟鏂缁鍏绔")
    # Higher Chinese ratio, lower replacement/noise ratio = better.
    return (
        (chinese / max(length, 1))
        + 0.4 * (common_hits / max(length, 1))
        - (replacement / max(length, 1))
        - (latin_noise / max(length, 1))
        - 0.8 * (mojibake_punc / max(length, 1))
        - 0.6 * (suspicious_cjk / max(length, 1))
    )


def try_fix_utf8_gbk_mojibake(text: str) -> Optional[str]:
    """
    Fix common mojibake like '浜哄伐鏅鸿兘' -> '人工智能'.
    This happens when utf-8 bytes were decoded as gbk.
    """
    try:
        fixed = text.encode("gbk", errors="ignore").decode("utf-8", errors="ignore")
        if fixed and fixed != text:
            return fixed
    except Exception:
        return None
    return None


def looks_like_english_document(text: str) -> bool:
    if not text:
        return False
    sample = text[:50000]
    lowered = sample.lower()
    cjk_ratio = len(re.findall(r"[\u4e00-\u9fff]", sample)) / max(len(sample), 1)
    if cjk_ratio > 0.03:
        return False
    html_signals = (
        'lang="en',
        "lang='en",
        "og:locale",
        "en_us",
        "brownfield ag news",
    )
    english_words = len(
        re.findall(
            r"\b(the|and|for|with|from|that|this|were|will|farm|farmer|soybeans|corn|news)\b",
            lowered,
        )
    )
    return any(signal in lowered for signal in html_signals) or english_words >= 20


def normalize_external_english_text(text: str) -> str:
    """Clean common artifacts from English pages without applying Chinese mojibake repair."""
    if not text:
        return text
    replacements = {
        "閳ユ獨": "'s",
        "閳ユ獧e": "'re",
        "閳ユ獩": "'t",
        "閳ユ獓": "'d",
        "閳ユ凡": "'W",
        "閳ワ拷": '"',
        "螖": "",
    }
    for bad, good in replacements.items():
        text = text.replace(bad, good)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text


def mojibake_indicator_score(text: str) -> float:
    if not text:
        return 0.0
    # Frequent artifacts when UTF-8 bytes are decoded as GBK.
    artifacts = "鏄鐨鍦浜涓鍙浠鏃鎴鏂鏈闂鍒缁绔"
    cnt = sum(text.count(ch) for ch in artifacts)
    return cnt / max(len(text), 1)


def common_chinese_score(text: str) -> float:
    if not text:
        return 0.0
    common = "的是在人有和了这中大为上个国我以要他时来用们生到作地于出就分对成会可主发年动同工也能下过子说产种面而方后多定行学法所民得经十三之进着等部度家电力里如水化高自二理起小物现实加量都两体制机当使点从业本去把性好应开它合还因由其些然前外天政四日那社义事平"
    cnt = sum(text.count(ch) for ch in common)
    return cnt / max(len(text), 1)


def normalize_mojibake_text(text: str) -> str:
    orig_bad = mojibake_indicator_score(text)
    orig_common = common_chinese_score(text)
    orig_quality = text_quality_score(text)

    # Guardrail: avoid converting already readable Chinese text.
    if orig_bad < 0.01 and orig_common > 0.08 and orig_quality > 0.10:
        return text

    fixed = try_fix_utf8_gbk_mojibake(text)
    if not fixed:
        return text

    fix_bad = mojibake_indicator_score(fixed)
    fix_common = common_chinese_score(fixed)
    fix_quality = text_quality_score(fixed)

    # Only switch when the repaired text is clearly better.
    if (
        fix_quality > (orig_quality + 0.03)
        and (fix_bad < orig_bad or fix_common > (orig_common + 0.02))
        and (orig_bad > 0.01 or orig_common < 0.08)
    ):
        return fixed
    return text


def decode_html(raw: bytes, preferred: str, header_encoding: Optional[str]) -> str:
    try:
        utf8_text = raw.decode("utf-8", errors="replace")
        replacement_ratio = utf8_text.count("\ufffd") / max(len(utf8_text), 1)
        if replacement_ratio < 0.001 and looks_like_english_document(utf8_text):
            return utf8_text
    except Exception:
        pass

    candidates: List[str] = []
    for enc in [header_encoding, detect_meta_charset(raw), "utf-8", "gb18030", "gbk", preferred]:
        if enc:
            e = enc.lower().strip()
            if e not in candidates:
                candidates.append(e)

    best = ""
    best_score = -9e9
    for enc in candidates:
        try:
            txt = raw.decode(enc, errors="replace")
            score = text_quality_score(txt)
            if score > best_score:
                best_score = score
                best = txt

            fixed = try_fix_utf8_gbk_mojibake(txt)
            if fixed:
                fixed_score = text_quality_score(fixed)
                if fixed_score > best_score:
                    best_score = fixed_score
                    best = fixed
        except Exception:
            continue
    return best or raw.decode("utf-8", errors="replace")


def extract_time(soup: BeautifulSoup) -> str:
    candidates = []
    for tag in soup.select(
        "meta[property='article:published_time'], "
        "meta[property='article:modified_time'], "
        "meta[name='publishdate'], meta[name='pubdate'], meta[itemprop='datePublished']"
    ):
        value = tag.get("content", "").strip()
        if value:
            candidates.append(value)

    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text("", strip=True)
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except Exception:
            continue
        stack = [payload]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                for key in ("datePublished", "dateCreated", "uploadDate", "dateModified"):
                    value = str(item.get(key, "")).strip()
                    if value:
                        candidates.append(value)
                        break
                for value in item.values():
                    if isinstance(value, (dict, list)):
                        stack.append(value)
            elif isinstance(item, list):
                stack.extend(value for value in item if isinstance(value, (dict, list)))

    text = soup.get_text(" ", strip=True)
    m = re.search(r"(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}(?:日)?(?:\s+\d{1,2}:\d{1,2}(?::\d{1,2})?)?)", text)
    if m:
        candidates.append(m.group(1))
    m = re.search(
        r"\b("
        r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
        r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Sept|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
        r")\s+\d{1,2},\s+\d{4}\b",
        text,
        flags=re.IGNORECASE,
    )
    if m:
        candidates.append(m.group(0))

    return candidates[0] if candidates else datetime.now().strftime("%Y-%m-%d")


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
        if any(token in src.lower() for token in TRACKING_IMAGE_TOKENS):
            continue
        if "logo" in src.lower():
            continue
        if src not in seen:
            seen.add(src)
            images.append(src)
        if len(images) >= max_images:
            break
    return images


def extract_brownfield_article_content(soup: BeautifulSoup, base_url: str) -> Optional[Dict]:
    if not is_same_domain(base_url, "brownfieldagnews.com"):
        return None

    title = ""
    for selector in ("h1.entry-title", "h1", "meta[property='og:title']"):
        node = soup.select_one(selector)
        if not node:
            continue
        if node.name == "meta":
            title = clean_text(str(node.get("content", "")))
        else:
            title = clean_text(node.get_text(" ", strip=True))
        if title:
            break
    if not title and soup.title:
        title = clean_text(soup.title.get_text(" ", strip=True))
    title = re.sub(r"\s*[-|]\s*Brownfield Ag News\s*$", "", title).strip() or "untitled"

    body_root = soup.body or soup
    body_text = body_root.get_text("\n", strip=True)
    body_text = re.sub(r"\n{3,}", "\n\n", body_text)
    start_candidates = [
        title.upper(),
        title,
    ]
    start_idx = -1
    for marker in start_candidates:
        if not marker:
            continue
        start_idx = body_text.rfind(marker)
        if start_idx >= 0:
            start_idx += len(marker)
            break
    if start_idx < 0:
        start_idx = 0

    article_text = body_text[start_idx:].strip()
    end_markers = [
        "\n0 comments",
        "\nTags:",
        "\nStay Up to Date",
        "\nSubscribe",
        "\nComments",
        "\nLeave a Reply",
        "\nBrownfield Ag News",
    ]
    for marker in end_markers:
        idx = article_text.find(marker)
        if idx > 200:
            article_text = article_text[:idx].strip()
            break

    article_text = clean_text(article_text)
    # Drop category/date boilerplate that appears immediately before the lead.
    article_text = re.sub(r"^NEWS\s+", "", article_text, flags=re.IGNORECASE)
    article_text = normalize_external_english_text(article_text)
    if len(article_text) < 120:
        description = soup.select_one("meta[property='og:description']")
        if description:
            article_text = normalize_external_english_text(clean_text(str(description.get("content", ""))))
    if len(article_text) < 120:
        return None

    return {
        "title": title,
        "published_date": extract_time(soup),
        "full_text": article_text,
        "images": extract_images(soup, base_url),
    }


def extract_timesofindia_article_content(soup: BeautifulSoup, base_url: str) -> Optional[Dict]:
    if not is_same_domain(base_url, "timesofindia.indiatimes.com"):
        return None

    title = ""
    for selector in ("meta[property='og:title']", "h1", "title"):
        node = soup.select_one(selector)
        if not node:
            continue
        if node.name == "meta":
            title = clean_text(str(node.get("content", "")))
        else:
            title = clean_text(node.get_text(" ", strip=True))
        if title:
            break
    title = re.sub(r"\s*\|\s*.*?Times of India.*$", "", title, flags=re.IGNORECASE).strip() or "untitled"

    body_selectors = [
        "div[data-articlebody='1']",
        "div._s30J.clearfix",
        "div[itemprop='articleBody']",
        "article",
    ]
    body_text = ""
    for selector in body_selectors:
        node = soup.select_one(selector)
        if not node:
            continue
        body_text = node.get_text(" ", strip=True)
        body_text = clean_text(body_text)
        if len(body_text) > 200:
            break

    if not body_text:
        return None

    body_text = re.sub(
        r"\b\d{2}:\d{2}\s+[^.]{0,120}?You Should(?:n't| not) Miss\.?\s*",
        " ",
        body_text,
        flags=re.IGNORECASE,
    )
    end_markers = [
        "End of Article",
        "Read More",
        "Top Trending",
        "Follow us on social media",
    ]
    for marker in end_markers:
        idx = body_text.find(marker)
        if idx > 200:
            body_text = body_text[:idx].strip()
            break

    body_text = normalize_external_english_text(clean_text(body_text))
    if len(body_text) < 120:
        return None

    return {
        "title": title,
        "published_date": extract_time(soup),
        "full_text": body_text,
        "images": extract_images(soup, base_url),
    }


def extract_agriculture_article_content(soup: BeautifulSoup, base_url: str) -> Optional[Dict]:
    if not is_same_domain(base_url, "agriculture.com"):
        return None

    title = ""
    for selector in ("meta[property='og:title']", "h1", "title"):
        node = soup.select_one(selector)
        if not node:
            continue
        if node.name == "meta":
            title = clean_text(str(node.get("content", "")))
        else:
            title = clean_text(node.get_text(" ", strip=True))
        if title:
            break
    title = re.sub(r"\s*\|\s*Successful Farming.*$", "", title, flags=re.IGNORECASE).strip() or "untitled"
    title = title.replace("每", "-")

    body_selectors = [
        "article",
        "[data-testid='article-content']",
        "div[class*='article']",
        "div[class*='content']",
    ]
    body_text = ""
    for selector in body_selectors:
        node = soup.select_one(selector)
        if not node:
            continue
        body_text = clean_text(node.get_text(" ", strip=True))
        if len(body_text) > 200:
            break

    if not body_text:
        return None

    body_text = re.sub(r"^SKIP TO CONTENT\s+", "", body_text, flags=re.IGNORECASE)
    end_markers = [
        "Was this page helpful?",
        "Advertisement",
        "Read More",
        "More from",
    ]
    for marker in end_markers:
        idx = body_text.find(marker)
        if idx > 200:
            body_text = body_text[:idx].strip()
            break

    body_text = normalize_external_english_text(clean_text(body_text))
    body_text = body_text.replace("每", "-")
    if len(body_text) < 120:
        return None

    return {
        "title": title,
        "published_date": extract_time(soup),
        "full_text": body_text,
        "images": extract_images(soup, base_url),
    }


def extract_people_paper_article_content(soup: BeautifulSoup, base_url: str) -> Optional[Dict]:
    if "paper.people.com.cn/rmrb/pc/content/" not in base_url:
        return None

    title_parts: List[str] = []
    for tag_name in ("h3", "h1", "h2"):
        node = soup.find(tag_name)
        if node:
            text = clean_text(node.get_text(" ", strip=True))
            if text:
                title_parts.append(text)
    title = "\n".join(title_parts).strip() or "无标题"

    body_parts: List[str] = []
    body_root = soup.find("div", attrs={"id": "ozoom"})
    if body_root:
        for p in body_root.find_all("p"):
            text = clean_text(p.get_text(" ", strip=True))
            if text:
                body_parts.append(text)
    full_text = "\n".join(body_parts).strip()
    if len(full_text) < 60:
        return None

    m = re.search(r"/(\d{4})(\d{2})/(\d{2})/", base_url)
    published_date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else extract_time(soup)
    images = extract_images(soup, base_url)
    return {
        "title": title,
        "published_date": published_date,
        "full_text": full_text,
        "images": images,
    }


def extract_article_content(html: str, base_url: str) -> Optional[Dict]:
    soup = BeautifulSoup(html, "html.parser")

    brownfield = extract_brownfield_article_content(soup, base_url)
    if brownfield:
        return brownfield

    agriculture = extract_agriculture_article_content(soup, base_url)
    if agriculture:
        return agriculture

    timesofindia = extract_timesofindia_article_content(soup, base_url)
    if timesofindia:
        return timesofindia

    people_paper = extract_people_paper_article_content(soup, base_url)
    if people_paper:
        return people_paper

    title = ""
    if soup.title and soup.title.text:
        title = clean_text(soup.title.text)
    if not title:
        h1 = soup.find("h1")
        if h1:
            title = clean_text(h1.get_text(" ", strip=True))
    if not title:
        title = "无标题"
    title = normalize_mojibake_text(title)
    title = re.sub(r"\s*[-|_]+\s*(人民网|人民日报|新闻|新闻网).*?$", "", title).strip()
    if is_video_or_live_title(title):
        return None

    for bad in soup(["script", "style", "noscript", "iframe", "header", "footer", "nav", "aside"]):
        bad.extract()

    article_selectors = [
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
    body_text = ""
    for sel in article_selectors:
        node = soup.select_one(sel)
        if node:
            body_text = clean_text(node.get_text(" ", strip=True))
            if len(body_text) > 120:
                break

    if len(body_text) < 120:
        boilerplate_keywords = [
            "人民网",
            "人民日报",
            "版权",
            "举报",
            "联系我们",
            "网站声明",
            "京ICP",
            "互联网新闻信息服务",
            "违法和不良信息",
            "扫一扫",
            "微信",
            "微博",
            "分享",
            "登录",
            "注册",
            "订阅",
            "收藏",
        ]
        paragraphs = []
        for p in soup.find_all("p"):
            txt = clean_text(p.get_text(" ", strip=True))
            if len(txt) < 20:
                continue
            if any(k in txt for k in boilerplate_keywords):
                continue
            if len(re.findall(r"[A-Za-z0-9_]{8,}", txt)) > 6:
                continue
            paragraphs.append(txt)
        body_text = clean_text(" ".join(paragraphs))

    if len(body_text) < 120:
        # Last fallback: choose the densest block rather than whole-page paragraphs.
        candidates = []
        for node in soup.find_all(["div", "section", "article"]):
            txt = clean_text(node.get_text(" ", strip=True))
            if len(txt) >= 120:
                candidates.append(txt)
        if candidates:
            body_text = max(candidates, key=len)
    body_text = normalize_mojibake_text(body_text)

    if len(body_text) < 120:
        return None

    published_date = extract_time(soup)
    images = extract_images(soup, base_url)
    return {
        "title": title,
        "published_date": published_date,
        "full_text": body_text,
        "images": images,
    }


def fetch_html(session: requests.Session, scraper, url: str, timeout: int, encoding: str) -> Optional[str]:
    headers = {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Connection": "keep-alive",
    }
    try:
        resp = session.get(url, headers=headers, timeout=timeout, allow_redirects=True)
        decoded = decode_html(resp.content, preferred=encoding, header_encoding=resp.encoding)
        if resp.status_code >= 400 or looks_like_cloudflare_challenge(decoded):
            if domain_needs_browser_fallback(url):
                browser_html = fetch_html_with_browser(url, timeout=timeout)
                if browser_html:
                    return browser_html
            raise RuntimeError(f"HTTP {resp.status_code}")
        return decoded
    except SSLError:
        try:
            # Fallback for sites with broken TLS chains in current network path.
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            resp = session.get(url, headers=headers, timeout=timeout, allow_redirects=True, verify=False)
            if resp.status_code >= 400:
                return None
            return decode_html(resp.content, preferred=encoding, header_encoding=resp.encoding)
        except Exception:
            pass
    except Exception:
        if scraper is None:
            if domain_needs_browser_fallback(url):
                return fetch_html_with_browser(url, timeout=timeout)
            return None
        try:
            resp = scraper.get(url, headers=headers, timeout=timeout)
            header_enc = resp.encoding if hasattr(resp, "encoding") else None
            decoded = decode_html(resp.content, preferred=encoding, header_encoding=header_enc)
            if resp.status_code >= 400 or looks_like_cloudflare_challenge(decoded):
                if domain_needs_browser_fallback(url):
                    return fetch_html_with_browser(url, timeout=timeout)
                return None
            return decoded
        except Exception:
            if domain_needs_browser_fallback(url):
                return fetch_html_with_browser(url, timeout=timeout)
            return None


def fetch_html_with_browser(url: str, timeout: int) -> Optional[str]:
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except Exception as exc:
        print(f"[browser fallback] playwright unavailable={exc}")
        return None

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(user_agent=random.choice(USER_AGENTS))
            page.goto(url, wait_until="domcontentloaded", timeout=max(timeout, 30) * 1000)
            page.wait_for_timeout(6000)
            html_text = page.content()
            browser.close()
            if looks_like_cloudflare_challenge(html_text):
                return None
            return html_text
    except Exception as exc:
        print(f"[browser fallback] failed: {url} err={exc}")
        return None


def fetch_chinanews_search_html(
    session: requests.Session,
    scraper,
    query: str,
    timeout: int,
    page: int,
) -> Optional[str]:
    headers = {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Origin": "https://sou.chinanews.com",
        "Referer": f"https://sou.chinanews.com/search.do?q={quote(query)}",
        "Content-Type": "application/x-www-form-urlencoded",
        "Connection": "keep-alive",
    }
    if page <= 1:
        return fetch_html(
            session=session,
            scraper=scraper,
            url=f"https://sou.chinanews.com/search.do?q={quote(query)}",
            timeout=timeout,
            encoding="utf-8",
        )

    data = {
        "q": query,
        "searchField": "all",
        "sortType": "time",
        "dateType": "all",
        "startDate": "",
        "endDate": "",
        "channel": "all",
        "editor": "",
        "shouQiFlag": "show",
        "pageNum": str(page),
    }

    try:
        resp = session.post(
            "https://sou.chinanews.com/search/news",
            data=data,
            headers=headers,
            timeout=timeout,
            allow_redirects=True,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}")
        return decode_html(resp.content, preferred="utf-8", header_encoding=resp.encoding)
    except SSLError:
        try:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            resp = session.post(
                "https://sou.chinanews.com/search/news",
                data=data,
                headers=headers,
                timeout=timeout,
                allow_redirects=True,
                verify=False,
            )
            if resp.status_code >= 400:
                return None
            return decode_html(resp.content, preferred="utf-8", header_encoding=resp.encoding)
        except Exception:
            pass
    except Exception:
        if scraper is None:
            return None
        try:
            resp = scraper.post("https://sou.chinanews.com/search/news", data=data, headers=headers, timeout=timeout)
            if resp.status_code >= 400:
                return None
            header_enc = resp.encoding if hasattr(resp, "encoding") else None
            return decode_html(resp.content, preferred="utf-8", header_encoding=header_enc)
        except Exception:
            return None
    return None


def fetch_sohu_search_urls(query: str, per_site_limit: int, page: int) -> Tuple[List[str], int]:
    if page > 1:
        return [], 1
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except Exception as exc:
        print(f"[discover] sohu.com: playwright unavailable={exc}")
        return [], 1

    search_url = f"https://search.sohu.com/?keyword={quote(query)}"
    found: List[str] = []
    seen: Set[str] = set()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page_obj = browser.new_page()
            page_obj.goto(search_url, wait_until="networkidle", timeout=60000)
            page_obj.wait_for_timeout(2500)
            links = page_obj.eval_on_selector_all(
                "#news-list a",
                """els => els.map(a => ({ href: a.href || '', text: (a.innerText || '').trim() }))""",
            )
            browser.close()
    except Exception as exc:
        print(f"[discover] sohu.com: browser fetch failed={exc}")
        return [], 1

    for item in links:
        if not isinstance(item, dict):
            continue
        href = clean_text(str(item.get("href") or ""))
        if not href.startswith("http"):
            continue
        if not is_same_domain(href, "sohu.com"):
            continue
        if "/a/" not in urlparse(href).path:
            continue
        if looks_like_search_page(href):
            continue
        if looks_like_listing_page(href):
            continue
        if is_video_or_live_url(href):
            continue
        if href in seen:
            continue
        seen.add(href)
        found.append(href)
        if len(found) >= per_site_limit:
            break
    return found, 1


def extract_people_article_urls(raw_html: str, search_url: str, per_site_limit: int) -> List[str]:
    candidates: List[str] = []
    seen: Set[str] = set()
    text = html.unescape(raw_html).replace("\\/", "/")

    patterns = [
        r"https?://[\w.-]*people\.com\.cn/[^\s\"'<>]+?\.(?:html|shtml)",
        r"//[\w.-]*people\.com\.cn/[^\s\"'<>]+?\.(?:html|shtml)",
        r"/n\d+/[^\s\"'<>]+?\.(?:html|shtml)",
    ]

    for pattern in patterns:
        for match in re.findall(pattern, text, flags=re.IGNORECASE):
            href = match.strip()
            if href.startswith("//"):
                href = "https:" + href
            elif href.startswith("/"):
                href = urljoin(search_url, href)
            if not href.startswith("http"):
                continue
            if not is_same_domain(href, "people.com.cn"):
                continue
            if looks_like_search_page(href):
                continue
            if looks_like_listing_page(href):
                continue
            if is_video_or_live_url(href):
                continue
            if href in seen:
                continue
            seen.add(href)
            candidates.append(href)
            if len(candidates) >= per_site_limit:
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


def extract_generic_search_total_pages(search_url: str, raw_html: str) -> int:
    text = html.unescape(raw_html or "")
    candidates: Set[int] = set()
    for pattern in [
        r"[?&]page=(\d+)",
        r"[?&]curPage=(\d+)",
        r"[?&]pageNum=(\d+)",
        r"/page/(\d+)/",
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

    soup = BeautifulSoup(text, "html.parser")
    current_path = urlparse(search_url).path
    for a in soup.find_all("a"):
        href = clean_text(a.get("href") or "")
        if not href:
            continue
        full_href = urljoin(search_url, href)
        parsed = urlparse(full_href)
        if current_path and parsed.path and parsed.path != current_path:
            continue
        qs = parse_qs(parsed.query)
        for key in ("page", "curPage", "pageNum"):
            for value in qs.get(key, []):
                if str(value).isdigit():
                    candidates.add(int(value))

    return max(candidates) if candidates else 0


def build_brownfield_search_url(query: str, page: int) -> str:
    encoded_query = quote(query)
    if page <= 1:
        return f"https://www.brownfieldagnews.com/?s={encoded_query}"
    return f"https://www.brownfieldagnews.com/page/{page}/?s={encoded_query}"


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
    html_text = fetch_html(session, scraper, search_url, timeout, "utf-8")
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
        if looks_like_listing_page(href):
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


def parse_iso_date(raw: str) -> date:
    return datetime.strptime(raw, "%Y-%m-%d").date()


def iter_days(start_day: date, end_day: date) -> List[date]:
    days: List[date] = []
    cur = start_day
    while cur <= end_day:
        days.append(cur)
        cur += timedelta(days=1)
    return days


def normalize_query_text(text: str) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"\s+", "", text)
    return text


def query_matches_text(query: str, text: str) -> bool:
    q = normalize_query_text(query)
    t = normalize_query_text(text)
    if not q:
        return True
    return q in t


def build_people_paper_index_url(day: date) -> str:
    return f"http://paper.people.com.cn/rmrb/pc/layout/{day.strftime('%Y%m')}/{day.strftime('%d')}/node_01.html"


def discover_people_paper_urls(
    session: requests.Session,
    scraper,
    query: str,
    timeout: int,
    start_raw: str,
    end_raw: str,
    per_site_limit: int,
    page: int = 1,
) -> List[str]:
    if not start_raw or not end_raw:
        return []

    start_day = parse_iso_date(start_raw)
    end_day = parse_iso_date(end_raw)
    if start_day > end_day:
        return []

    all_candidates: List[str] = []
    seen: Set[str] = set()
    for day in iter_days(start_day, end_day):
        index_url = build_people_paper_index_url(day)
        html_text = fetch_html(session, scraper, index_url, timeout, "utf-8")
        if not html_text:
            continue

        soup = BeautifulSoup(html_text, "html.parser")
        page_nodes = []
        page_list = soup.find("div", attrs={"id": "pageList"})
        if page_list and page_list.ul:
            page_nodes = page_list.ul.find_all("div", attrs={"class": "right_title-name"})
        if not page_nodes:
            swiper = soup.find("div", attrs={"class": "swiper-container"})
            if swiper:
                page_nodes = swiper.find_all("div", attrs={"class": "swiper-slide"})

        page_urls: List[str] = []
        day_prefix = f"http://paper.people.com.cn/rmrb/pc/layout/{day.strftime('%Y%m')}/{day.strftime('%d')}/"
        for node in page_nodes:
            anchor = node.find("a")
            if not anchor:
                continue
            href = (anchor.get("href") or "").strip()
            if not href:
                continue
            page_urls.append(urljoin(day_prefix, href))

        for page_url in page_urls:
            page_html = fetch_html(session, scraper, page_url, timeout, "utf-8")
            if not page_html:
                continue
            page_soup = BeautifulSoup(page_html, "html.parser")
            title_nodes = []
            title_list = page_soup.find("div", attrs={"id": "titleList"})
            if title_list and title_list.ul:
                title_nodes = title_list.ul.find_all("li")
            if not title_nodes:
                news_list = page_soup.find("ul", attrs={"class": "news-list"})
                if news_list:
                    title_nodes = news_list.find_all("li")

            content_prefix = f"http://paper.people.com.cn/rmrb/pc/content/{day.strftime('%Y%m')}/{day.strftime('%d')}/"
            for title_node in title_nodes:
                anchors = title_node.find_all("a")
                title_text = clean_text(title_node.get_text(" ", strip=True))
                if query and title_text and not query_matches_text(query, title_text):
                    continue
                for anchor in anchors:
                    href = (anchor.get("href") or "").strip()
                    if not href or "content" not in href:
                        continue
                    article_url = urljoin(content_prefix, href)
                    if article_url in seen:
                        continue
                    seen.add(article_url)
                    all_candidates.append(article_url)

    offset = max(0, page - 1) * per_site_limit
    return all_candidates[offset : offset + per_site_limit]


def discover_urls_for_site(
    session: requests.Session,
    scraper,
    query: str,
    domain: str,
    per_site_limit: int,
    timeout: int,
    page: int = 1,
) -> Tuple[List[str], int]:
    people_paper_dates = getattr(scraper, "_people_paper_dates", None) or getattr(session, "_people_paper_dates", None)
    if domain == "paper.people.com.cn" and people_paper_dates:
        start_raw, end_raw = people_paper_dates
        people_urls = discover_people_paper_urls(
            session=session,
            scraper=scraper,
            query=query,
            timeout=timeout,
            start_raw=start_raw,
            end_raw=end_raw,
            per_site_limit=per_site_limit,
            page=page,
        )
        if people_urls:
            return people_urls, 0

    if domain == "people.com.cn":
        people_urls, _ = discover_people_search_urls(
            session=session,
            scraper=scraper,
            query=query,
            timeout=timeout,
            page=page,
        )
        return people_urls[:per_site_limit], 0
    if domain == "sohu.com":
        return fetch_sohu_search_urls(query=query, per_site_limit=per_site_limit, page=page)

    tpl = SITE_SEARCH.get(domain)
    if not tpl:
        return [], 0

    if domain == "brownfieldagnews.com":
        search_url = build_brownfield_search_url(query, page)
    else:
        search_url = tpl.format(query=quote(query))
    if domain == "chinanews.com.cn":
        html = fetch_chinanews_search_html(
            session=session,
            scraper=scraper,
            query=query,
            timeout=timeout,
            page=page,
        )
    else:
        if page > 1 and domain != "brownfieldagnews.com":
            sep = "&" if "?" in search_url else "?"
            search_url = f"{search_url}{sep}page={page}"
        html = fetch_html(session, scraper, search_url, timeout, "utf-8")
    if not html:
        return [], 0

    detected_total_pages = extract_generic_search_total_pages(search_url, html)

    soup = BeautifulSoup(html, "html.parser")
    found: List[str] = []
    seen: Set[str] = set()

    if domain == "cctv.com":
        for a in soup.find_all("a"):
            href = (a.get("href") or "").strip()
            if not href:
                continue
            if href.startswith("//"):
                href = "https:" + href
            elif href.startswith("/"):
                href = urljoin(search_url, href)
            if "link_p.php" not in href or "targetpage=" not in href:
                continue
            try:
                parsed = urlparse(href)
                target = clean_text(parse_qs(parsed.query).get("targetpage", [""])[0])
            except Exception:
                target = ""
            if not target or not target.startswith("http"):
                continue
            if not is_same_domain(target, domain):
                continue
            if looks_like_search_page(target):
                continue
            if looks_like_listing_page(target):
                continue
            if is_video_or_live_url(target):
                continue
            if target in seen:
                continue
            seen.add(target)
            found.append(target)
            if len(found) >= per_site_limit:
                return found, detected_total_pages

    if domain == "chinanews.com.cn":
        match = re.search(r"var\s+docArr\s*=\s*(\[[\s\S]*?\]);", html)
        if match:
            try:
                items = json.loads(match.group(1))
            except Exception:
                items = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                href = clean_text(str(item.get("url") or ""))
                if not href:
                    continue
                if href.startswith("//"):
                    href = "https:" + href
                elif href.startswith("/"):
                    href = urljoin(search_url, href)
                if not href.startswith("http"):
                    continue
                if not is_same_domain(href, domain):
                    continue
                if looks_like_search_page(href):
                    continue
                if looks_like_listing_page(href):
                    continue
                if is_video_or_live_url(href):
                    continue
                if href in seen:
                    continue
                seen.add(href)
                found.append(href)
                if len(found) >= per_site_limit:
                    return found, detected_total_pages

    if domain == "agriculture.com":
        for a in soup.select("a.mntl-document-card[href]"):
            href = clean_text(a.get("href") or "")
            if not href:
                continue
            if href.startswith("//"):
                href = "https:" + href
            elif href.startswith("/"):
                href = urljoin(search_url, href)
            if not href.startswith("http"):
                continue
            if not is_same_domain(href, domain):
                continue
            if not is_agriculture_article_url(href):
                continue
            if href in seen:
                continue
            seen.add(href)
            found.append(href)
            if len(found) >= per_site_limit:
                return found, detected_total_pages

    for a in soup.find_all("a"):
        href = (a.get("href") or "").strip()
        if not href:
            continue
        if href.startswith("//"):
            href = "https:" + href
        elif href.startswith("/"):
            href = urljoin(search_url, href)
        if not href.startswith("http"):
            continue
        if not is_same_domain(href, domain):
            continue
        if domain == "brownfieldagnews.com" and not is_brownfield_article_url(href):
            continue
        if domain == "agriculture.com" and not is_agriculture_article_url(href):
            continue
        if domain == "timesofindia.indiatimes.com" and not is_timesofindia_article_url(href):
            continue
        if looks_like_search_page(href):
            continue
        if looks_like_listing_page(href):
            continue
        if is_video_or_live_url(href):
            continue
        if href in seen:
            continue
        seen.add(href)
        found.append(href)
        if len(found) >= per_site_limit:
            break

    if domain == "people.com.cn" and len(found) < per_site_limit:
        for href in extract_people_article_urls(html, search_url, per_site_limit):
            if href in seen:
                continue
            seen.add(href)
            found.append(href)
            if len(found) >= per_site_limit:
                break
    return found, detected_total_pages


def save_output(
    topic: str,
    urls: List[str],
    articles: List[Article],
    output_root: str = "",
    output_subdir: str = "",
) -> Dict[str, str]:
    existing_records, existing_urls, _, _, used_titles = load_existing_overview(topic, output_root=output_root, output_subdir=output_subdir)
    safe_topic = sanitize_path_part(topic)
    topic_dir = resolve_output_dir(topic, output_root=output_root, output_subdir=output_subdir)
    topic_dir.mkdir(parents=True, exist_ok=True)

    date = datetime.now().strftime("%Y-%m-%d")
    urls_path = topic_dir / f"{date}-{safe_topic}-site-search-urls.txt"
    json_path = topic_dir / f"{date}-{safe_topic}.json"
    merged_urls = list(existing_urls)
    for url in urls:
        if url and url not in merged_urls:
            merged_urls.append(url)
    urls_path.write_text("\n".join(merged_urls), encoding="utf-8")

    json_payload = list(existing_records)
    for a in articles:
        json_payload.append(
            {
                "id": a.id,
                "title": a.title,
                "topic": topic,
                "url": a.url,
                "publishedDate": a.published_date,
                "crawledAt": a.crawled_at,
                "fetchMode": a.fetch_mode,
                "snippet": a.full_text[:220],
                "fullContent": {
                    "fullText": a.full_text,
                    "images": a.images,
                    "author": "unknown",
                    "publishedAt": a.published_date,
                    "comments": [],
                },
            }
        )
    json_path.write_text(json.dumps(json_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    summary_path = write_source_summary(
        topic,
        output_root=output_root,
        output_subdir=output_subdir,
        article_count=len(json_payload),
    )

    title_dirs: Dict[str, str] = {}
    for a in articles:
        base_title = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", a.title)[:64] or "untitled"
        folder_name = base_title
        seq = 2
        while folder_name in used_titles:
            folder_name = f"{base_title}_{seq}"
            seq += 1
        used_titles.add(folder_name)

        article_dir = topic_dir / folder_name
        article_dir.mkdir(parents=True, exist_ok=True)
        title_dirs[a.title] = str(article_dir)

        source = sanitize_path_part((urlparse(a.url).hostname or "unknown-source").lower())
        article_json = article_dir / "article.json"
        article_md = article_dir / "article.md"
        images_txt = article_dir / "images.txt"

        article_payload = {
            "id": a.id,
            "title": a.title,
            "topic": topic,
            "url": a.url,
            "source": source,
            "publishedDate": a.published_date,
            "crawledAt": a.crawled_at,
            "fetchMode": a.fetch_mode,
            "snippet": a.full_text[:220],
            "fullContent": {
                "fullText": a.full_text,
                "images": a.images,
                "author": "unknown",
                "publishedAt": a.published_date,
                "comments": [],
            },
        }
        article_json.write_text(json.dumps(article_payload, ensure_ascii=False, indent=2), encoding="utf-8")

        lines = [
            f"# {a.title}",
            "",
            f"- 来源: {a.url}",
            f"- 来源域名: {source}",
            f"- 发布时间: {a.published_date}",
            f"- 抓取时间: {a.crawled_at}",
            f"- 抓取模式: {a.fetch_mode}",
            "",
            "## 正文",
            "",
            a.full_text,
            "",
            f"## 配图 ({len(a.images)})",
            "",
        ]
        lines.extend([f"{i+1}. {img}" for i, img in enumerate(a.images)])
        article_md.write_text("\n".join(lines), encoding="utf-8")
        images_txt.write_text("\n".join(a.images), encoding="utf-8")

    return {
        "root": str(topic_dir),
        "urls": str(urls_path),
        "json": str(json_path),
        "titles": json.dumps(title_dirs, ensure_ascii=False),
        "summary": str(summary_path),
    }

def read_urls_file(urls_file: str) -> List[str]:
    p = Path(urls_file)
    if not p.exists():
        return []
    items = []
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        u = line.strip().lstrip("\ufeff")
        if not u or u.startswith("#"):
            continue
        items.append(u)
    # Deduplicate while preserving order
    out = []
    seen = set()
    for u in items:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def load_seen_urls(seen_urls_file: str) -> Set[str]:
    if not seen_urls_file:
        return set()
    p = Path(seen_urls_file)
    if not p.exists():
        return set()

    out: Set[str] = set()
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        u = line.strip()
        if not u or u.startswith("#"):
            continue
        out.add(u)
    return out


def save_seen_urls(seen_urls_file: str, seen_urls: Set[str]) -> None:
    if not seen_urls_file:
        return
    p = Path(seen_urls_file)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(sorted(seen_urls)) + ("\n" if seen_urls else ""), encoding="utf-8")


def run(args) -> int:
    topic = args.topic or args.query
    raw_sites = [s.strip().lower() for s in args.site.split(",")] if args.site else list(SITE_SEARCH.keys())
    if (not args.allow_multi_site) and len(raw_sites) > 1:
        print("当前默认按来源分批抓取：一次仅允许一个 --site。")
        print("如需一次多来源，请显式添加 --allow-multi-site。")
        return 2

    sites = raw_sites
    sites = [s for s in sites if s in SITE_SEARCH]
    if raw_sites and (not sites):
        print("没有可用站点，请检查 --site 是否在支持列表中。")
        print("支持站点:", ", ".join(sorted(SITE_SEARCH.keys())))
        return 2
    if not sites and not args.urls_file:
        print("没有可用站点。")
        return 2

    session = make_session()
    scraper = maybe_cloudscraper()
    session._people_paper_dates = (args.start_date, args.end_date)
    if scraper is not None:
        scraper._people_paper_dates = (args.start_date, args.end_date)

    print(f"站内搜索爬虫启动 query={args.query} topic={topic}")
    if sites:
        print("站点:", ", ".join(sites))

    existing_records, existing_overview_urls, overview_seen_urls, overview_seen_titles, _ = load_existing_overview(
        topic,
        output_root=args.output_root,
        output_subdir=args.output_subdir,
    )
    existing_count = len(existing_records)
    target_count = max(1, args.limit)
    discovered_urls: List[str] = list(existing_overview_urls)
    seen_urls: Set[str] = set(overview_seen_urls)
    source_discovered_urls: Dict[str, Set[str]] = {}
    source_crawled_urls: Dict[str, Set[str]] = {}
    articles: List[Article] = []
    crawl_attempt = 0

    if existing_count:
        print(f"检测到本地已有文章: {existing_count}，将按总览增量模式继续抓取。")

    def try_crawl_url(url: str, domain_hint: str = "") -> bool:
        nonlocal articles, crawl_attempt, overview_seen_titles
        host = (urlparse(url).hostname or "").lower()
        source = domain_hint or host
        source_crawled_urls.setdefault(source, set())
        if url in source_crawled_urls[source]:
            return False
        source_crawled_urls[source].add(url)

        if is_video_or_live_url(url):
            print("  跳过: 视频/直播链接")
            return False
        if looks_like_listing_page(url):
            print("  跳过: 列表/导航页")
            return False

        encoding = SITE_ENCODING.get(source, "utf-8")
        crawl_attempt += 1
        print(f"[crawl {crawl_attempt}] {url}")
        html = fetch_html(session, scraper, url, args.timeout, encoding)
        mode = "requests"
        if not html:
            print("  失败: 无法拉取HTML")
            return False

        parsed = extract_article_content(html, url)
        if not parsed:
            print("  跳过: 正文不足")
            return False
        if source == "people.com.cn" and args.start_date and args.end_date:
            combined_text = f"{parsed['title']} {parsed['full_text']}"
            if not query_matches_text(args.query, combined_text):
                print("  跳过: 与查询词不匹配")
                return False
        if is_video_or_live_title(parsed["title"]):
            print("  跳过: 视频/直播标题")
            return False

        topic_slug = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", topic)[:20]
        art = Article(
            id=f"{topic_slug}-{int(time.time()*1000)}-{random.randint(1000,9999)}",
            title=parsed["title"],
            url=url,
            published_date=parsed["published_date"],
            crawled_at=datetime.now().isoformat(),
            fetch_mode=mode,
            full_text=parsed["full_text"],
            images=parsed["images"],
        )
        title_key = normalize_title_for_dedup(art.title)
        if title_key and title_key in overview_seen_titles:
            print("  跳过: 标题重复")
            return False
        articles.append(art)
        if title_key:
            overview_seen_titles.add(title_key)
        if url not in seen_urls:
            seen_urls.add(url)
        print(f"  成功: {art.title[:50]} ({len(art.full_text)}字)")
        time.sleep(args.delay_ms / 1000)
        return True

    if args.urls_file:
        input_urls = read_urls_file(args.urls_file)
        print(f"使用URL文件: {args.urls_file}")
        for u in input_urls:
            if existing_count + len(articles) >= target_count:
                break
            if u in seen_urls:
                continue
            host = (urlparse(u).hostname or "unknown-source").lower()
            source_discovered_urls.setdefault(host, set())
            if u in source_discovered_urls[host]:
                continue
            source_discovered_urls[host].add(u)
            discovered_urls.append(u)
            try_crawl_url(u, domain_hint=host)
    else:
        for site in sites:
            if existing_count + len(articles) >= target_count:
                break
            source_discovered_urls.setdefault(site, set())

            if site == "people.com.cn":
                per_page = 10
                page = 1
                total_pages = 0
                if args.crawl_all_pages:
                    page_limit = float("inf")
                else:
                    page_limit = max(1, math.ceil(target_count / per_page))

                while existing_count + len(articles) < target_count and page <= page_limit:
                    urls, detected_total_pages = discover_people_search_urls(
                        session=session,
                        scraper=scraper,
                        query=args.query,
                        timeout=args.timeout,
                        page=page,
                    )
                    if detected_total_pages > 0:
                        total_pages = detected_total_pages
                        if args.crawl_all_pages:
                            page_limit = detected_total_pages
                        else:
                            page_limit = min(page_limit, detected_total_pages)

                    new_urls = []
                    for u in urls:
                        if u in source_discovered_urls[site]:
                            continue
                        if u in seen_urls:
                            continue
                        source_discovered_urls[site].add(u)
                        new_urls.append(u)

                    limit_label = "ALL" if args.crawl_all_pages and total_pages <= 0 else int(page_limit)
                    print(f"[discover] {site} page={page}/{limit_label}: new={len(new_urls)}")
                    if not new_urls:
                        break

                    for u in new_urls:
                        if existing_count + len(articles) >= target_count:
                            break
                        discovered_urls.append(u)
                        try_crawl_url(u, domain_hint=site)
                    page += 1
                    time.sleep(0.4)
                continue

            page = 1
            page_limit = max(1, args.max_fetch_rounds)
            traversed_without_new = True
            stagnant_rounds = 0
            while existing_count + len(articles) < target_count and page <= page_limit:
                remaining = target_count - existing_count - len(articles)
                # web_fetch 单次有限制：超过上限时自动分轮补抓直到达到目标或无新结果。
                batch_fetch_limit = min(
                    args.web_fetch_limit,
                    max(args.per_site_limit, remaining * args.candidate_multiplier),
                )
                urls, detected_total_pages = discover_urls_for_site(
                    session=session,
                    scraper=scraper,
                    query=args.query,
                    domain=site,
                    per_site_limit=batch_fetch_limit,
                    timeout=args.timeout,
                    page=page,
                )
                new_urls = []
                for u in urls:
                    if u in source_discovered_urls[site]:
                        continue
                    if u in seen_urls:
                        continue
                    source_discovered_urls[site].add(u)
                    new_urls.append(u)

                if detected_total_pages > 0:
                    page_limit = min(page_limit, max(1, detected_total_pages))

                limit_label = "ALL" if detected_total_pages <= 0 else int(page_limit)
                print(f"[discover] {site} page={page}/{limit_label}: new={len(new_urls)}")
                if not new_urls:
                    stagnant_rounds += 1
                    if stagnant_rounds >= max(1, args.max_stagnant_rounds):
                        print(
                            f"[discover] {site}: 连续 {stagnant_rounds} 轮无新增URL，"
                            "停止该来源"
                        )
                        break
                    if page >= page_limit:
                        print(f"[discover] {site}: 已遍历完搜索页且无新增URL，停止该来源")
                        break
                    page += 1
                    continue
                traversed_without_new = False
                stagnant_rounds = 0

                for u in new_urls:
                    if existing_count + len(articles) >= target_count:
                        break
                    discovered_urls.append(u)
                    try_crawl_url(u, domain_hint=site)

                page += 1
                time.sleep(0.4)

            if traversed_without_new and existing_count + len(articles) < target_count:
                print(f"[discover] {site}: 已遍历完搜索页但没有发现可新增URL")

    print(f"候选URL(同来源去重后): {len(discovered_urls)}")
    print(f"本地已有文章: {existing_count}")
    print(f"本轮新增文章: {len(articles)}")
    print(f"当前累计文章: {existing_count + len(articles)}/{target_count}")

    save_seen_urls(args.seen_urls_file, seen_urls)

    if not articles and existing_count == 0:
        print("没有抓到有效文章。")
        return 4

    out = save_output(
        topic,
        discovered_urls,
        articles,
        output_root=args.output_root,
        output_subdir=args.output_subdir,
    )
    print("\n完成")
    print("输出根目录:", out["root"])
    print("URL清单:", out["urls"])
    print("JSON:", out["json"])
    print("标题目录映射:", out["titles"])
    print(f"成功率: {len(articles)}/{max(len(discovered_urls),1)}")
    return 0


def main():
    setup_stdout_encoding()
    parser = argparse.ArgumentParser(description="Python 站内搜索新闻爬虫")
    parser.add_argument("--query", default="", help="搜索关键词（使用 --urls-file 时可不填）")
    parser.add_argument("--topic", default="", help="主题名称（默认同 query）")
    parser.add_argument("--site", default="", help="站点域名，逗号分隔")
    parser.add_argument("--urls-file", default="", help="直接抓取URL文件（每行一个URL）")
    parser.add_argument("--per-site-limit", type=int, default=10, help="每站点候选URL上限")
    parser.add_argument("--limit", type=int, default=50, help="总候选URL上限")
    parser.add_argument("--timeout", type=int, default=30, help="请求超时秒")
    parser.add_argument("--delay-ms", type=int, default=900, help="抓取间隔毫秒")
    parser.add_argument("--web-fetch-limit", type=int, default=20, help="单轮 web_fetch URL 上限")
    parser.add_argument("--max-fetch-rounds", type=int, default=12, help="单来源最大抓取轮次")
    parser.add_argument("--max-stagnant-rounds", type=int, default=2, help="连续无新URL轮次上限")
    parser.add_argument("--candidate-multiplier", type=int, default=2, help="候选放大倍数（用于补齐图文目标）")
    parser.add_argument("--output-root", default="", help="统一输出根目录（默认: 当前执行路径）")
    parser.add_argument("--output-subdir", default="", help="输出根目录下的附加子目录（可选）")
    parser.add_argument("--crawl-all-pages", action="store_true", help="对支持分页的来源遍历所有存在页码")
    parser.add_argument("--allow-multi-site", action="store_true", help="允许一次抓取多个来源（默认关闭）")
    parser.add_argument("--start-date", default="", help="optional start date for source-specific discovery (YYYY-MM-DD)")
    parser.add_argument("--end-date", default="", help="optional end date for source-specific discovery (YYYY-MM-DD)")
    parser.add_argument("--seen-urls-file", default="", help="persisted seen URLs file for incremental crawling")
    args = parser.parse_args()
    if not args.query and not args.urls_file:
        print("缺少参数：--query 或 --urls-file 至少提供一个")
        raise SystemExit(1)
    raise SystemExit(run(args))


if __name__ == "__main__":
    main()
