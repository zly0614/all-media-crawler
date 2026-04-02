#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Tuple
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from scripts.output_overview import load_existing_overview, resolve_output_dir, write_source_summary


HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,image/apng,*/*;q=0.8",
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
}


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


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)
    return session


def fetch_url(session: requests.Session, url: str, timeout: int) -> str:
    resp = session.get(url, timeout=timeout)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding or "utf-8"
    return resp.text


def parse_cli_date(raw: str) -> date:
    return datetime.strptime(raw, "%Y-%m-%d").date()


def iter_dates(start_day: date, end_day: date) -> List[date]:
    cur = start_day
    days: List[date] = []
    while cur <= end_day:
        days.append(cur)
        cur += timedelta(days=1)
    return days


def build_layout_url(day: date) -> str:
    return f"http://paper.people.com.cn/rmrb/pc/layout/{day.strftime('%Y%m')}/{day.strftime('%d')}/node_01.html"


def get_page_list(session: requests.Session, day: date, timeout: int) -> List[str]:
    html = fetch_url(session, build_layout_url(day), timeout)
    soup = BeautifulSoup(html, "html.parser")
    page_list_root = soup.find("div", attrs={"id": "pageList"})
    if page_list_root and page_list_root.ul:
        page_nodes = page_list_root.ul.find_all("div", attrs={"class": "right_title-name"})
    else:
        swiper = soup.find("div", attrs={"class": "swiper-container"})
        page_nodes = swiper.find_all("div", attrs={"class": "swiper-slide"}) if swiper else []

    prefix = f"http://paper.people.com.cn/rmrb/pc/layout/{day.strftime('%Y%m')}/{day.strftime('%d')}/"
    page_urls: List[str] = []
    seen: set[str] = set()
    for node in page_nodes:
        anchor = node.find("a")
        href = anchor.get("href", "").strip() if anchor else ""
        if not href:
            continue
        full_url = urljoin(prefix, href)
        if full_url not in seen:
            seen.add(full_url)
            page_urls.append(full_url)
    return page_urls


def get_title_list(session: requests.Session, day: date, page_url: str, timeout: int) -> List[str]:
    html = fetch_url(session, page_url, timeout)
    soup = BeautifulSoup(html, "html.parser")
    title_root = soup.find("div", attrs={"id": "titleList"})
    if title_root and title_root.ul:
        title_nodes = title_root.ul.find_all("li")
    else:
        news_list = soup.find("ul", attrs={"class": "news-list"})
        title_nodes = news_list.find_all("li") if news_list else []

    prefix = f"http://paper.people.com.cn/rmrb/pc/content/{day.strftime('%Y%m')}/{day.strftime('%d')}/"
    article_urls: List[str] = []
    seen: set[str] = set()
    for node in title_nodes:
        for anchor in node.find_all("a"):
            href = anchor.get("href", "").strip()
            if not href or "content" not in href:
                continue
            full_url = urljoin(prefix, href)
            if full_url not in seen:
                seen.add(full_url)
                article_urls.append(full_url)
    return article_urls


def parse_article(html: str, url: str, article_id: str, published_date: str) -> Article:
    soup = BeautifulSoup(html, "html.parser")
    title_parts = []
    for selector in ("h3", "h1", "h2"):
        node = soup.find(selector)
        text = node.get_text(" ", strip=True) if node else ""
        if text:
            title_parts.append(text)
    title = "\n".join(title_parts) or "人民日报"

    body_root = soup.find("div", attrs={"id": "ozoom"})
    paragraphs = body_root.find_all("p") if body_root else []
    body_lines = [p.get_text(" ", strip=True) for p in paragraphs]
    body_lines = [line for line in body_lines if line]
    full_text = "\n".join(body_lines)

    images: List[str] = []
    if body_root:
        for img in body_root.find_all("img"):
            src = (img.get("src") or "").strip()
            if src:
                images.append(urljoin(url, src))

    return Article(
        id=article_id,
        title=title,
        url=url,
        published_date=published_date,
        crawled_at=datetime.now().isoformat(timespec="seconds"),
        fetch_mode="paper_people",
        full_text=full_text,
        images=images,
    )


def matches_query(article: Article, query: str) -> bool:
    q = (query or "").strip().lower()
    if not q:
        return True
    haystack = f"{article.title}\n{article.full_text}".lower()
    return q in haystack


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

    date_label = datetime.now().strftime("%Y-%m-%d")
    urls_path = topic_dir / f"{date_label}-{safe_topic}-site-search-urls.txt"
    json_path = topic_dir / f"{date_label}-{safe_topic}.json"
    merged_urls = list(existing_urls)
    for url in urls:
        if url and url not in merged_urls:
            merged_urls.append(url)
    urls_path.write_text("\n".join(merged_urls), encoding="utf-8")

    payload = list(existing_records)
    for article in articles:
        payload.append(
            {
                "id": article.id,
                "title": article.title,
                "topic": topic,
                "url": article.url,
                "source": "paper.people.com.cn",
                "publishedDate": article.published_date,
                "crawledAt": article.crawled_at,
                "fetchMode": article.fetch_mode,
                "snippet": article.full_text[:220],
                "fullContent": {
                    "fullText": article.full_text,
                    "images": article.images,
                    "author": "人民日报",
                    "publishedAt": article.published_date,
                    "comments": [],
                },
            }
        )
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    summary_path = write_source_summary(
        topic,
        output_root=output_root,
        output_subdir=output_subdir,
        article_count=len(payload),
    )

    title_dirs: Dict[str, str] = {}
    for article in articles:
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

        article_payload = {
            "id": article.id,
            "title": article.title,
            "topic": topic,
            "url": article.url,
            "source": "paper.people.com.cn",
            "publishedDate": article.published_date,
            "crawledAt": article.crawled_at,
            "fetchMode": article.fetch_mode,
            "snippet": article.full_text[:220],
            "fullContent": {
                "fullText": article.full_text,
                "images": article.images,
                "author": "人民日报",
                "publishedAt": article.published_date,
                "comments": [],
            },
        }
        (article_dir / "article.json").write_text(
            json.dumps(article_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (article_dir / "article.md").write_text(
            "\n".join(
                [
                    f"# {article.title}",
                    "",
                    f"- 来源: {article.url}",
                    "- 来源域名: paper.people.com.cn",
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

    return {
        "root": str(topic_dir),
        "urls": str(urls_path),
        "json": str(json_path),
        "titles": json.dumps(title_dirs, ensure_ascii=False),
        "summary": str(summary_path),
    }


def run(args: argparse.Namespace) -> int:
    topic = args.topic or args.query or "paper_people"
    today = datetime.now().date()
    start_day = parse_cli_date(args.start_date) if args.start_date else today
    end_day = parse_cli_date(args.end_date) if args.end_date else start_day
    if start_day > end_day:
        print("start-date must be <= end-date")
        return 1

    session = make_session()
    existing_records, existing_urls, seen_urls, _, _ = load_existing_overview(
        topic,
        output_root=args.output_root,
        output_subdir=args.output_subdir,
    )
    existing_count = len(existing_records)
    articles: List[Article] = []
    discovered_urls: List[str] = list(existing_urls)
    total_days = iter_dates(start_day, end_day)

    if existing_count:
        print(f"检测到本地已有文章: {existing_count}，将按总览增量模式继续抓取。")

    for day in total_days:
        page_urls = get_page_list(session, day, args.timeout)
        page_no = 0
        for page_url in page_urls:
            page_no += 1
            try:
                title_urls = get_title_list(session, day, page_url, args.timeout)
            except Exception as exc:
                print(f"[warn] failed page list {page_url}: {exc}")
                continue

            title_no = 0
            for article_url in title_urls:
                if article_url in seen_urls:
                    continue
                title_no += 1
                article_id = f"{day.strftime('%Y%m%d')}-{str(page_no).zfill(2)}-{str(title_no).zfill(2)}"
                try:
                    html = fetch_url(session, article_url, args.timeout)
                    article = parse_article(html, article_url, article_id, day.isoformat())
                except Exception as exc:
                    print(f"[warn] failed article {article_url}: {exc}")
                    continue
                if not article.full_text.strip():
                    continue
                if not matches_query(article, args.query):
                    continue

                seen_urls.add(article_url)
                discovered_urls.append(article_url)
                articles.append(article)
                print(f"[ok] {article_id} {article.title.splitlines()[0]}")
                if args.limit > 0 and existing_count + len(articles) >= args.limit:
                    break
                time.sleep(max(0, args.delay_ms) / 1000.0)

            if args.limit > 0 and existing_count + len(articles) >= args.limit:
                break
        if args.limit > 0 and existing_count + len(articles) >= args.limit:
            break

    if not articles and existing_count == 0:
        print("没有抓到有效文章。")
        return 4

    out = save_output(
        topic=topic,
        urls=discovered_urls,
        articles=articles,
        output_root=args.output_root,
        output_subdir=args.output_subdir,
    )
    print("\n完成")
    print("输出根目录:", out["root"])
    print("URL清单:", out["urls"])
    print("JSON:", out["json"])
    print("标题目录映射:", out["titles"])
    print(f"成功率: {len(articles)}/{max(len(discovered_urls), 1)}")
    return 0


def main() -> None:
    setup_stdout_encoding()
    parser = argparse.ArgumentParser(description="人民日报版面抓取脚本")
    parser.add_argument("--query", default="", help="可选关键词过滤")
    parser.add_argument("--topic", default="", help="主题名称")
    parser.add_argument("--start-date", default="", help="开始日期 YYYY-MM-DD")
    parser.add_argument("--end-date", default="", help="结束日期 YYYY-MM-DD")
    parser.add_argument("--output-root", default="", help="统一输出根目录（默认：当前执行路径）")
    parser.add_argument("--output-subdir", default="", help="输出根目录下的附加子目录")
    parser.add_argument("--timeout", type=int, default=30, help="请求超时秒")
    parser.add_argument("--delay-ms", type=int, default=900, help="抓取间隔毫秒")
    parser.add_argument("--limit", type=int, default=0, help="抓取文章上限，0 表示不限")
    raise SystemExit(run(parser.parse_args()))


if __name__ == "__main__":
    main()
