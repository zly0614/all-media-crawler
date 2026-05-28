#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, Literal, Optional

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
for candidate in (SCRIPT_DIR, ROOT_DIR):
    candidate_text = str(candidate)
    if candidate_text not in sys.path:
        sys.path.append(candidate_text)

from analyze_source_policies import DEFAULT_SOURCE_CONFIGS, save_json
from mcp_server import crawl_external, crawl_news, crawl_self_media, get_topic_summary
from source_onboarding import (
    DEFAULT_CANDIDATE_CONFIG,
    DEFAULT_REPORT_JSON,
    build_onboarding_result,
    build_report,
    load_source_registry,
    merge_candidate_configs,
)


class NewsRequest(BaseModel):
    topic: str = Field(..., description="抓取主题")


class SelfMediaRequest(BaseModel):
    topic: str = Field(..., description="抓取主题")
    source: str = Field(..., description="自媒体来源，例如 xiaohongshu.com")
    cookie: str = Field(..., description="登录 cookie")
    include_comments: bool = Field(False, description="是否抓取评论")
    max_notes_count: Optional[int] = Field(None, description="最多抓取多少条帖子")


class ExternalRequest(BaseModel):
    topic: str = Field(..., description="抓取主题")
    proxy: str = Field(..., description="代理地址")


class CrawlRequest(BaseModel):
    scope: Literal["news", "self_media", "external"] = Field(..., description="抓取范围")
    topic: str = Field(..., description="抓取主题")
    source: Optional[str] = Field(None, description="自媒体来源，仅 self_media 需要")
    cookie: Optional[str] = Field(None, description="自媒体 cookie，仅 self_media 需要")
    include_comments: bool = Field(False, description="是否抓取评论，仅 self_media 需要")
    max_notes_count: Optional[int] = Field(None, description="最多抓取多少条帖子，仅 self_media 需要")
    proxy: Optional[str] = Field(None, description="代理地址，仅 external 需要")


class SourceOnboardingRequest(BaseModel):
    url: str = Field(..., description="待接入的信息源网址或域名")
    scope_hint: Optional[Literal["news", "self_media", "external"]] = Field(None, description="可选范围提示")
    write_candidate: bool = Field(False, description="是否写入候选来源配置文件")
    disable_ai: bool = Field(False, description="是否跳过 AI 二次分析")


app = FastAPI(
    title="All Media Crawler REST API",
    version="1.1.0",
    description="对全媒体抓取能力做的一层 REST 包装，同时提供来源接入分析入口。",
)


def normalize_error(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    return HTTPException(status_code=400, detail=str(exc) or exc.__class__.__name__)


@app.get("/health")
async def health() -> Dict[str, Any]:
    return {
        "ok": True,
        "service": "all-media-crawler-rest",
    }


@app.post("/api/news/crawl")
async def api_crawl_news(payload: NewsRequest) -> Dict[str, Any]:
    try:
        return await crawl_news(payload.topic)
    except Exception as exc:
        raise normalize_error(exc)


@app.post("/api/crawl")
async def api_crawl(payload: CrawlRequest) -> Dict[str, Any]:
    try:
        if payload.scope == "news":
            return await crawl_news(payload.topic)
        if payload.scope == "self_media":
            return await crawl_self_media(
                topic=payload.topic,
                source=str(payload.source or "").strip(),
                cookie=str(payload.cookie or "").strip(),
                include_comments=bool(payload.include_comments),
                max_notes_count=payload.max_notes_count,
            )
        return await crawl_external(
            topic=payload.topic,
            proxy=str(payload.proxy or "").strip(),
        )
    except Exception as exc:
        raise normalize_error(exc)


@app.post("/api/sources/onboard")
async def api_onboard_source(payload: SourceOnboardingRequest) -> Dict[str, Any]:
    try:
        registry = load_source_registry(DEFAULT_SOURCE_CONFIGS)
        result = build_onboarding_result(
            raw_input=payload.url,
            scope_hint=str(payload.scope_hint or "").strip(),
            timeout_sec=20,
            use_ai=not payload.disable_ai,
            registry=registry,
        )
        response = {
            "ok": True,
            "result": result,
            "candidateConfigPath": str(DEFAULT_CANDIDATE_CONFIG.resolve()),
            "reportPath": str(DEFAULT_REPORT_JSON.resolve()),
            "candidateWritten": False,
            "reportWritten": False,
        }
        if payload.write_candidate:
            merge_candidate_configs(DEFAULT_CANDIDATE_CONFIG.resolve(), [result])
            save_json(DEFAULT_REPORT_JSON.resolve(), build_report([result]))
            response["candidateWritten"] = True
            response["reportWritten"] = True
        return response
    except Exception as exc:
        raise normalize_error(exc)


@app.post("/api/self-media/crawl")
async def api_crawl_self_media(payload: SelfMediaRequest) -> Dict[str, Any]:
    try:
        return await crawl_self_media(
            topic=payload.topic,
            source=payload.source,
            cookie=payload.cookie,
            include_comments=payload.include_comments,
            max_notes_count=payload.max_notes_count,
        )
    except Exception as exc:
        raise normalize_error(exc)


@app.post("/api/external/crawl")
async def api_crawl_external(payload: ExternalRequest) -> Dict[str, Any]:
    try:
        return await crawl_external(payload.topic, payload.proxy)
    except Exception as exc:
        raise normalize_error(exc)


@app.get("/api/summary")
async def api_get_summary(scope: Literal["news", "self_media", "external"], topic: str) -> Dict[str, Any]:
    try:
        return get_topic_summary(scope, topic)
    except Exception as exc:
        raise normalize_error(exc)


def main() -> None:
    host = os.environ.get("ALL_MEDIA_REST_HOST", "0.0.0.0")
    port = int(os.environ.get("ALL_MEDIA_REST_PORT", "18000"))
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
