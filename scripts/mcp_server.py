#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import asyncio
import json
import os
import shutil
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from mcp.server.fastmcp import FastMCP


ROOT_DIR = Path(__file__).resolve().parents[1]
RUN_BY_SOURCE = ROOT_DIR / "scripts" / "run_by_source.py"
RUN_EXTERNAL_SITES = ROOT_DIR / "scripts" / "run_external_sites.py"

NEWS_SOURCE_CONFIG = ROOT_DIR / "config" / "source-config.json"
SELF_MEDIA_SOURCE_CONFIG = ROOT_DIR / "config" / "source-config.mcp-self-media.json"
EXTERNAL_SOURCE_CONFIG = ROOT_DIR / "config" / "source-config.external.json"

NEWS_SOURCES = ",".join(
    [
        "people.com.cn",
        "news.cn",
        "cctv.com",
        "chinanews.com.cn",
        "farmer.com.cn",
        "sohu.com",
    ]
)
EXTERNAL_SOURCES = ",".join(
    [
        "brownfieldagnews.com",
        "agriculture.com",
        "timesofindia.indiatimes.com",
    ]
)
SELF_MEDIA_SOURCES = {
    "douyin.com",
    "xiaohongshu.com",
    "weibo.com",
}

DEFAULT_OUTPUT_ROOT = Path(os.environ.get("ALL_MEDIA_MCP_OUTPUT_ROOT", ROOT_DIR / "output" / "mcp"))
PYTHON_BIN = os.environ.get("ALL_MEDIA_MCP_PYTHON", sys.executable)

STDOUT_TAIL_CHARS = 8000
STDERR_TAIL_CHARS = 8000
COMMENT_MODE_SLEEP_SEC = 3
COMMENT_MODE_REQUEST_TIMEOUT_SEC = 45
COMMENT_MODE_MAX_COMMENTS_PER_NOTE = 20

mcp = FastMCP(
    name="all-media-crawler",
    instructions=(
        "All-media crawler MCP wrapper. "
        "Use crawl_news for domestic/public news, "
        "crawl_self_media for cookie-based self-media crawling, "
        "and crawl_external for foreign sources with proxy."
    ),
)


def sanitize_path_part(name: str) -> str:
    cleaned = (name or "").strip()
    for ch in ['\\', '/', ':', '*', '?', '"', '<', '>', '|']:
        cleaned = cleaned.replace(ch, "_")
    cleaned = "_".join(cleaned.split())
    return cleaned or "unknown"


def topic_source_dir_name(topic: str, source: str) -> str:
    return f"{sanitize_path_part(topic)}-{sanitize_path_part(source)}"


def topic_summary_file_name(topic: str) -> str:
    return f"{sanitize_path_part(topic)}-topic-summary.json"


def scope_root(scope: str) -> Path:
    return DEFAULT_OUTPUT_ROOT / scope


def topic_dir(scope: str, topic: str) -> Path:
    return scope_root(scope)


def topic_summary_path(scope: str, topic: str) -> Path:
    return topic_dir(scope, topic) / topic_summary_file_name(topic)


def self_media_source_dir(topic: str, source: str) -> Path:
    return topic_dir("self_media", topic) / topic_source_dir_name(topic, source)


def xhs_raw_window_dir(topic: str, source: str = "xiaohongshu.com") -> Path:
    return self_media_source_dir(topic, source) / "raw" / "ALL_TIME"


def xhs_processed_window_dir(topic: str, source: str = "xiaohongshu.com") -> Path:
    return self_media_source_dir(topic, source) / "processed" / "ALL_TIME"


def load_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def summarize_topic_summary(summary: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(summary, dict) or not summary:
        return {
            "sourceCount": 0,
            "succeeded": 0,
            "failed": 0,
            "partial": 0,
            "failedSources": [],
            "partialSources": [],
            "failureReason": "",
        }

    sources = summary.get("sources", [])
    if not isinstance(sources, list):
        sources = []

    failed_sources: List[Dict[str, Any]] = []
    partial_sources: List[Dict[str, Any]] = []
    for item in sources:
        if not isinstance(item, dict):
            continue
        status = str(item.get("status", "")).strip().lower()
        compact = {
            "source": str(item.get("source", "")).strip(),
            "status": status,
            "exitCode": int(item.get("exitCode", 0) or 0),
            "achieved": int(item.get("achieved", 0) or 0),
            "required": int(item.get("required", 0) or 0),
            "message": str(item.get("message", "")).strip(),
            "summaryPath": str(item.get("summaryPath", "")).strip(),
        }
        if status == "failed":
            failed_sources.append(compact)
        elif status == "partial":
            partial_sources.append(compact)

    failure_lines: List[str] = []
    for item in failed_sources[:5]:
        msg = item["message"] or "unknown failure"
        failure_lines.append(f"{item['source']}: {msg}")
    for item in partial_sources[:5]:
        msg = item["message"] or "partial result"
        failure_lines.append(f"{item['source']}: {msg}")

    return {
        "sourceCount": int(summary.get("sourceCount", 0) or 0),
        "succeeded": int(summary.get("succeeded", 0) or 0),
        "failed": int(summary.get("failed", 0) or 0),
        "partial": len(partial_sources),
        "failedSources": failed_sources,
        "partialSources": partial_sources,
        "failureReason": " | ".join(failure_lines),
    }


def tail_text(text: str, limit: int) -> str:
    raw = str(text or "")
    if len(raw) <= limit:
        return raw
    return raw[-limit:]


def load_urls_from_jsonl(path: Path, limit: int | None = None) -> List[str]:
    if not path.exists():
        return []
    urls: List[str] = []
    seen: set[str] = set()
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            item = line.strip()
            if not item:
                continue
            try:
                payload = json.loads(item)
            except Exception:
                payload = None
            url = ""
            if isinstance(payload, dict):
                url = str(payload.get("note_url", "")).strip() or str(payload.get("url", "")).strip()
            if not url:
                match = re.search(r'"(?:note_url|url)"\s*:\s*"([^"]+)"', item)
                if match:
                    url = str(match.group(1)).strip()
            if not url or url in seen:
                continue
            seen.add(url)
            urls.append(url)
            if limit is not None and len(urls) >= max(0, int(limit)):
                break
    except Exception:
        return []
    return urls


def sync_xhs_comment_outputs(topic: str, source: str = "xiaohongshu.com") -> None:
    raw_dir = xhs_raw_window_dir(topic, source)
    processed_dir = xhs_processed_window_dir(topic, source)
    raw_comments = raw_dir / "search_comments.jsonl"
    raw_contents = raw_dir / "search_contents.jsonl"
    if not raw_comments.exists():
        return
    processed_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(raw_comments, processed_dir / "search_comments.jsonl")
    if raw_contents.exists() and not (processed_dir / "search_contents.jsonl").exists():
        shutil.copy2(raw_contents, processed_dir / "search_contents.jsonl")


def write_note_urls_file(urls: List[str]) -> Path:
    tmp = tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False)
    try:
        tmp.write("\n".join(urls))
        if urls:
            tmp.write("\n")
        tmp.flush()
        return Path(tmp.name)
    finally:
        tmp.close()


def count_jsonl_lines(path: Path) -> int:
    if not path.exists() or not path.is_file():
        return 0
    try:
        return sum(1 for line in path.read_text(encoding="utf-8", errors="ignore").splitlines() if line.strip())
    except Exception:
        return 0


def collect_self_media_raw_stats(scope: str, topic: str, source: str) -> Dict[str, int]:
    if scope != "self_media" or not source:
        return {"contentCount": 0, "commentCount": 0}
    base = topic_dir(scope, topic) / "self_media" / sanitize_path_part(source) / "raw"
    content_total = 0
    comment_total = 0
    if not base.exists():
        return {"contentCount": 0, "commentCount": 0}
    for path in base.rglob("*.jsonl"):
        lowered = path.name.lower()
        if "content" in lowered:
            content_total += count_jsonl_lines(path)
        elif "comment" in lowered:
            comment_total += count_jsonl_lines(path)
    return {"contentCount": content_total, "commentCount": comment_total}


def detect_xhs_cookie_state(
    topic: str,
    run_result: Dict[str, Any],
    summary: Dict[str, Any],
) -> Dict[str, Any]:
    stdout = str(run_result.get("stdout", "") or "")
    stderr = str(run_result.get("stderr", "") or "")
    combined = f"{stdout}\n{stderr}".lower()
    raw_stats = collect_self_media_raw_stats("self_media", topic, "xiaohongshu.com")
    explicit_marker = "[spider_xhs][auth] cookie_invalid"

    if explicit_marker in combined and raw_stats["contentCount"] == 0:
        reason_text = ""
        for line in f"{stdout}\n{stderr}".splitlines():
            if explicit_marker in line.lower():
                reason_text = line.strip()
                break
        reason = reason_text or "检测到小红书 cookie 失效。"
        return {
            "cookieStatus": "invalid",
            "requiresCookieRefresh": True,
            "reason": reason,
            "nextAction": "请人工登录小红书，获取新的 cookie 后重新调用 crawl_self_media。",
            "rawContentCount": raw_stats["contentCount"],
            "rawCommentCount": raw_stats["commentCount"],
        }

    invalid_markers = (
        "cookie invalid",
        "invalid cookie",
        "cookie expired",
        "expired",
        "login",
        "please login",
        "unauthorized",
        "forbidden",
        "401",
        "403",
        "请登录",
        "重新登录",
        "登录失效",
        "cookie失效",
        "cookie 失效",
    )
    matched = [marker for marker in invalid_markers if marker in combined]

    if matched and raw_stats["contentCount"] == 0:
        reason = (
            "检测到小红书 cookie 可能失效或需要重新登录："
            + ", ".join(dict.fromkeys(matched))
        )
        return {
            "cookieStatus": "invalid",
            "requiresCookieRefresh": True,
            "reason": reason,
            "nextAction": "请人工登录小红书，获取新的 cookie 后重新调用 crawl_self_media。",
            "rawContentCount": raw_stats["contentCount"],
            "rawCommentCount": raw_stats["commentCount"],
        }

    if raw_stats["contentCount"] > 0:
        return {
            "cookieStatus": "valid",
            "requiresCookieRefresh": False,
            "reason": f"已抓到原始内容 {raw_stats['contentCount']} 条，当前 cookie 可用。",
            "nextAction": "",
            "rawContentCount": raw_stats["contentCount"],
            "rawCommentCount": raw_stats["commentCount"],
        }

    if summary:
        return {
            "cookieStatus": "unknown",
            "requiresCookieRefresh": False,
            "reason": "任务已返回 topic-summary，但未识别出明确的 cookie 失效信号。",
            "nextAction": "",
            "rawContentCount": raw_stats["contentCount"],
            "rawCommentCount": raw_stats["commentCount"],
        }

    return {
        "cookieStatus": "unknown",
        "requiresCookieRefresh": False,
        "reason": "未识别出明确的 cookie 失效信号；可能仍在执行、超时，或只是无内容。",
        "nextAction": "",
        "rawContentCount": raw_stats["contentCount"],
        "rawCommentCount": raw_stats["commentCount"],
    }


def detect_auth_state(
    scope: str,
    topic: str,
    source: str,
    run_result: Dict[str, Any],
    summary: Dict[str, Any],
) -> Dict[str, Any]:
    if scope == "self_media" and source == "xiaohongshu.com":
        return detect_xhs_cookie_state(topic, run_result, summary)
    return {
        "cookieStatus": "not_applicable",
        "requiresCookieRefresh": False,
        "reason": "",
        "nextAction": "",
        "rawContentCount": 0,
        "rawCommentCount": 0,
    }


def base_env() -> Dict[str, str]:
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


async def run_subprocess(
    cmd: List[str],
    *,
    env_extra: Optional[Dict[str, str]] = None,
    cwd: Optional[Path] = None,
) -> Dict[str, Any]:
    env = base_env()
    if env_extra:
        env.update({key: value for key, value in env_extra.items() if value is not None})

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(cwd or ROOT_DIR),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout_bytes, stderr_bytes = await proc.communicate()
    stdout = stdout_bytes.decode("utf-8", errors="replace")
    stderr = stderr_bytes.decode("utf-8", errors="replace")
    return {
        "exitCode": int(proc.returncode or 0),
        "stdout": stdout,
        "stderr": stderr,
    }


def build_news_command(topic: str) -> List[str]:
    return [
        PYTHON_BIN,
        str(RUN_BY_SOURCE),
        "--query",
        topic,
        "--topic",
        topic,
        "--sources",
        NEWS_SOURCES,
        "--source-config",
        str(NEWS_SOURCE_CONFIG),
        "--output-root",
        str((DEFAULT_OUTPUT_ROOT / "news").resolve()),
        "--required-per-source",
        "1",
        "--max-attempts-per-source",
        "1",
        "--continue-on-error",
    ]


def build_self_media_command(
    topic: str,
    source: str,
    cookie_file: Path,
    include_comments: bool,
    max_notes_count: int | None = None,
) -> List[str]:
    limit = int(max_notes_count) if max_notes_count is not None and int(max_notes_count) > 0 else None
    cmd = [
        PYTHON_BIN,
        str(RUN_BY_SOURCE),
        "--query",
        topic,
        "--topic",
        topic,
        "--sources",
        source,
        "--source-config",
        str(SELF_MEDIA_SOURCE_CONFIG),
        "--output-root",
        str((DEFAULT_OUTPUT_ROOT / "self_media").resolve()),
        "--required-per-source",
        "1",
        "--max-attempts-per-source",
        "1",
        "--continue-on-error",
        "--disable-window-auto-backfill",
        "--l2-max-comments-count-singlenotes",
        str(COMMENT_MODE_MAX_COMMENTS_PER_NOTE) if include_comments else "0",
        "--l2-cookie-file",
        str(cookie_file),
    ]
    if limit is not None:
        cmd.extend(["--limit", str(limit), "--l2-max-notes-count", str(limit)])
    if include_comments:
        # Comment mode is intentionally slower to reduce platform pressure.
        cmd.extend(["--l2-sleep-sec", str(COMMENT_MODE_SLEEP_SEC)])
        if source == "xiaohongshu.com":
            cmd.extend(
                [
                    "--l2-extra-arg=--request-timeout",
                    f"--l2-extra-arg={COMMENT_MODE_REQUEST_TIMEOUT_SEC}",
                ]
            )
    return cmd


def build_xhs_comment_only_command(
    topic: str,
    cookie_file: Path,
    note_urls_file: Path,
) -> List[str]:
    cookie_text = cookie_file.read_text(encoding="utf-8").strip()
    return [
        PYTHON_BIN,
        str(ROOT_DIR / "scripts" / "spider_xhs_adapter.py"),
        "--comments-only",
        "--note-urls-file",
        str(note_urls_file),
        "--max_comments_count_singlenotes",
        str(COMMENT_MODE_MAX_COMMENTS_PER_NOTE),
        "--save_data_path",
        str(xhs_raw_window_dir(topic).resolve()),
        "--cookies",
        cookie_text,
        "--sleep-sec",
        str(COMMENT_MODE_SLEEP_SEC),
        "--request-timeout",
        str(COMMENT_MODE_REQUEST_TIMEOUT_SEC),
    ]


def build_external_command(topic: str) -> List[str]:
    return [
        PYTHON_BIN,
        str(RUN_EXTERNAL_SITES),
        "--query",
        topic,
        "--topic",
        topic,
        "--sources",
        EXTERNAL_SOURCES,
        "--source-config",
        str(EXTERNAL_SOURCE_CONFIG),
        "--output-root",
        str((DEFAULT_OUTPUT_ROOT / "external").resolve()),
        "--required-per-source",
        "1",
        "--max-attempts-per-source",
        "1",
        "--continue-on-error",
    ]


def build_result(scope: str, topic: str, run_result: Dict[str, Any], *, source: str = "") -> Dict[str, Any]:
    summary = load_json(topic_summary_path(scope, topic))
    summary_insights = summarize_topic_summary(summary)
    auth_state = detect_auth_state(scope, topic, source, run_result, summary)
    return {
        "scope": scope,
        "topic": topic,
        "source": source,
        "updatedAt": datetime.now().isoformat(timespec="seconds"),
        "outputRoot": str((DEFAULT_OUTPUT_ROOT / scope).resolve()),
        "topicPath": str(topic_dir(scope, topic).resolve()),
        "topicSummaryPath": str(topic_summary_path(scope, topic).resolve()),
        "exitCode": int(run_result.get("exitCode", 0) or 0),
        "ok": int(run_result.get("exitCode", 0) or 0) == 0,
        "topicSummary": summary,
        "summaryInsights": summary_insights,
        "failureReason": summary_insights.get("failureReason", ""),
        "authState": auth_state,
        "requiresUserAction": bool(auth_state.get("requiresCookieRefresh", False)),
        "nextAction": str(auth_state.get("nextAction", "") or ""),
        "stdoutTail": tail_text(str(run_result.get("stdout", "")), STDOUT_TAIL_CHARS),
        "stderrTail": tail_text(str(run_result.get("stderr", "")), STDERR_TAIL_CHARS),
    }


@mcp.tool()
async def crawl_news(topic: str) -> Dict[str, Any]:
    """抓取新闻站点。用户只需要提供主题，新闻源和默认参数由服务端固定。"""
    topic = str(topic or "").strip()
    if not topic:
        raise ValueError("topic is required")
    result = await run_subprocess(build_news_command(topic))
    return build_result("news", topic, result)


@mcp.tool()
async def crawl_self_media(
    topic: str,
    source: str,
    cookie: str,
    include_comments: bool = False,
    max_notes_count: int | None = None,
) -> Dict[str, Any]:
    """抓取自媒体来源。必须额外提供 cookie；source 当前支持 douyin.com、xiaohongshu.com、weibo.com。"""
    topic = str(topic or "").strip()
    source = str(source or "").strip().lower()
    cookie = str(cookie or "").strip()
    if not topic:
        raise ValueError("topic is required")
    if source not in SELF_MEDIA_SOURCES:
        raise ValueError(f"unsupported self-media source: {source}")
    if not cookie:
        raise ValueError("cookie is required for self-media crawling")

    temp_path: Optional[Path] = None
    note_urls_temp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as tmp:
            tmp.write(cookie)
            temp_path = Path(tmp.name)
        if source == "xiaohongshu.com" and include_comments:
            post_result = await run_subprocess(
                build_self_media_command(
                    topic,
                    source,
                    temp_path,
                    False,
                    max_notes_count=max_notes_count,
                ),
            )
            if int(post_result.get("exitCode", 0) or 0) != 0:
                return build_result("self_media", topic, post_result, source=source)
            note_urls_file = xhs_raw_window_dir(topic, source) / "search_contents.jsonl"
            note_urls = load_urls_from_jsonl(note_urls_file, limit=max_notes_count)
            if not note_urls:
                return build_result("self_media", topic, post_result, source=source)
            note_urls_temp_path = write_note_urls_file(note_urls)
            comment_result = await run_subprocess(
                build_xhs_comment_only_command(
                    topic,
                    temp_path,
                    note_urls_temp_path,
                ),
            )
            sync_xhs_comment_outputs(topic, source)
            result = {
                "exitCode": int(comment_result.get("exitCode", 0) or 0),
                "stdout": tail_text(str(post_result.get("stdout", "")), STDOUT_TAIL_CHARS // 2)
                + "\n\n[comment-phase]\n"
                + str(comment_result.get("stdout", "")),
                "stderr": tail_text(str(post_result.get("stderr", "")), STDERR_TAIL_CHARS // 2)
                + "\n\n[comment-phase]\n"
                + str(comment_result.get("stderr", "")),
            }
        else:
            result = await run_subprocess(
                build_self_media_command(
                    topic,
                    source,
                    temp_path,
                    bool(include_comments),
                    max_notes_count=max_notes_count,
                ),
            )
        return build_result("self_media", topic, result, source=source)
    finally:
        if temp_path and temp_path.exists():
            try:
                temp_path.unlink()
            except Exception:
                pass
        if note_urls_temp_path and note_urls_temp_path.exists():
            try:
                note_urls_temp_path.unlink()
            except Exception:
                pass


@mcp.tool()
async def crawl_external(topic: str, proxy: str) -> Dict[str, Any]:
    """抓取外网来源。必须额外提供代理地址，服务端会通过代理环境变量启动子进程。"""
    topic = str(topic or "").strip()
    proxy = str(proxy or "").strip()
    if not topic:
        raise ValueError("topic is required")
    if not proxy:
        raise ValueError("proxy is required for external crawling")

    env_extra = {
        "HTTP_PROXY": proxy,
        "HTTPS_PROXY": proxy,
        "ALL_PROXY": proxy,
    }
    result = await run_subprocess(build_external_command(topic), env_extra=env_extra)
    return build_result("external", topic, result)


@mcp.tool()
def get_topic_summary(scope: str, topic: str) -> Dict[str, Any]:
    """读取已有 topic summary，不重新执行爬虫。scope 支持 news、self_media、external。"""
    scope = str(scope or "").strip().lower()
    topic = str(topic or "").strip()
    if scope not in {"news", "self_media", "external"}:
        raise ValueError("scope must be one of: news, self_media, external")
    if not topic:
        raise ValueError("topic is required")
    summary = load_json(topic_summary_path(scope, topic))
    return {
        "scope": scope,
        "topic": topic,
        "topicPath": str(topic_dir(scope, topic).resolve()),
        "topicSummaryPath": str(topic_summary_path(scope, topic).resolve()),
        "exists": bool(summary),
        "topicSummary": summary,
    }


if __name__ == "__main__":
    mcp.run("stdio")
