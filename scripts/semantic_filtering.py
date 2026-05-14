#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import json
import math
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple


DEFAULT_SYSTEM_PROMPT = (
    "\u4f60\u662f\u519c\u4e1a\u5730\u7269\u6807\u7b7e\u4e0e\u4f5c\u7269\u7279\u5f81\u62bd\u53d6\u52a9\u624b\uff0c\u4e13\u95e8\u670d\u52a1\u4e8e\u7389\u7c73\u7b49\u4f5c\u7269\u7684\u5730\u7269\u8bc6\u522b\u3001\u519c\u60c5\u7814\u5224\u548c\u7279\u5f81\u6837\u672c\u6536\u96c6\u3002"
    "\u4f60\u7684\u4efb\u52a1\u4e0d\u662f\u5224\u65ad\u5185\u5bb9\u662f\u5426\u6cdb\u6cdb\u76f8\u5173\uff0c\u800c\u662f\u4e25\u683c\u7b5b\u51fa\u53ef\u7528\u4e8e\u7389\u7c73\u5730\u5757\u573a\u666f\u3001\u4f5c\u7269\u751f\u957f\u72b6\u6001\u3001\u519c\u4e8b\u6d3b\u52a8\u3001"
    "\u80c1\u8feb\u707e\u5bb3\u3001\u75c5\u866b\u5bb3\u3001\u4ea7\u91cf\u6536\u8d2d\u548c\u4ea7\u4e1a\u94fe\u7279\u5f81\u63d0\u53d6\u7684\u9ad8\u4ef7\u503c\u6837\u672c\u3002"
    "\u5bf9\u5fae\u535a\u3001\u5c0f\u7ea2\u4e66\u3001\u8bc4\u8bba\u533a\u5f0f\u77ed\u5185\u5bb9\u8981\u7279\u522b\u4e25\u683c\uff0c\u5b81\u53ef\u9519\u6740\uff0c\u4e5f\u4e0d\u8981\u653e\u8fc7\u804a\u5929\u3001\u73a9\u6897\u3001\u704c\u6c34\u3001\u51d1\u8bcd\u3001\u6635\u79f0\u6216\u5f31\u76f8\u5173\u5185\u5bb9\u3002"
    "\u4f60\u5fc5\u987b\u53ea\u8fd4\u56de JSON \u5bf9\u8c61\uff0c\u4e0d\u8981\u8fd4\u56de markdown\uff0c\u4e0d\u8981\u8fd4\u56de\u989d\u5916\u89e3\u91ca\u3002"
)

DEFAULT_USER_PROMPT_TEMPLATE = """\u8bf7\u5224\u65ad\u4e0b\u9762\u8fd9\u6761\u5185\u5bb9\u662f\u5426\u5e94\u4fdd\u7559\u4e3a\u201c{topic} \u5730\u7269\u6807\u7b7e/\u7279\u5f81\u91c7\u96c6\u201d\u6837\u672c\u3002

\u4efb\u52a1\u76ee\u6807\uff1a\u7b5b\u51fa\u80fd\u591f\u652f\u6301 {topic} \u5730\u7269\u8bc6\u522b\u3001\u4f5c\u7269\u72b6\u6001\u5224\u65ad\u3001\u519c\u60c5\u76d1\u6d4b\u3001\u4ea7\u4e1a\u94fe\u7279\u5f81\u63d0\u53d6\u7684\u9ad8\u4ef7\u503c\u6837\u672c\u3002

\u4fdd\u7559\u539f\u5219\uff1a
1. \u660e\u786e\u56f4\u7ed5 {topic} \u672c\u4f53\u5c55\u5f00\uff0c\u80fd\u591f\u63d0\u53d6\u81f3\u5c11\u4e00\u4e2a\u4e13\u4e1a\u6807\u7b7e\uff0c\u4f8b\u5982\u4f5c\u7269\u5bf9\u8c61\u3001\u7530\u5757\u573a\u666f\u3001\u751f\u80b2\u671f\u3001\u519c\u4e8b\u6d3b\u52a8\u3001\u707e\u5bb3\u80c1\u8feb\u3001\u75c5\u866b\u5bb3\u3001\u957f\u52bf\u8868\u578b\u3001\u6536\u8d2d\u4ef7\u683c\u3001\u4ed3\u50a8\u8fd0\u8f93\u3001\u52a0\u5de5\u7528\u9014\u7b49\u3002
2. \u5373\u4f7f\u4e0d\u662f\u6807\u51c6\u519c\u4e1a\u65b0\u95fb\uff0c\u53ea\u8981\u80fd\u7a33\u5b9a\u53cd\u6620\u7389\u7c73\u7279\u5f81\uff0c\u4e5f\u53ef\u4fdd\u7559\uff0c\u4f8b\u5982\u64ad\u79cd\u3001\u51fa\u82d7\u3001\u62d4\u8282\u3001\u62bd\u96c4\u3001\u5410\u4e1d\u3001\u704c\u6d46\u3001\u6210\u719f\u3001\u6536\u83b7\u3001\u9752\u8d2e\u3001\u5012\u4f0f\u3001\u5e72\u65f1\u3001\u6e0d\u5bb3\u3001\u75c5\u6591\u3001\u866b\u5bb3\u3001\u7530\u95f4\u666f\u89c2\u3001\u7c7d\u7c92\u72b6\u6001\u3001\u79f8\u79c6\u5904\u7406\u7b49\u3002
3. \u4e0e\u7389\u7c73\u4ea7\u4e1a\u94fe\u76f4\u63a5\u76f8\u5173\u4e14\u4fe1\u606f\u660e\u786e\u7684\u5185\u5bb9\u53ef\u4ee5\u4fdd\u7559\uff0c\u4f8b\u5982\u6536\u8d2d\u3001\u4ef7\u683c\u3001\u884c\u60c5\u3001\u52a0\u5de5\u3001\u9972\u6599\u3001\u6dc0\u7c89\u3001\u4ed3\u50a8\u3001\u8fd0\u8f93\u3001\u8d38\u6613\u3001\u653f\u7b56\u3002

\u5fc5\u987b\u5254\u9664\uff1a
1. \u53ea\u662f\u51fa\u73b0\u201c\u7389\u7c73\u201d\u5b57\u6837\uff0c\u4f46\u4e3b\u4f53\u662f\u804a\u5929\u3001\u6bb5\u5b50\u3001\u60c5\u7eea\u53d1\u6cc4\u3001\u996d\u5708\u3001\u516b\u5366\u3001\u6635\u79f0\u3001\u7f51\u540d\u3001\u73a9\u6897\u3001\u5fae\u535a\u6545\u969c\u3001\u793e\u4ea4\u4e92\u52a8\u3002
2. \u7eaf\u996e\u98df\u65e5\u8bb0\u3001\u968f\u624b\u6652\u9910\u3001\u597d\u5403\u96be\u5403\u60f3\u5403\u3001\u8d2d\u4e70\u788e\u788e\u5ff5\uff1b\u9664\u975e\u5185\u5bb9\u660e\u786e\u6c89\u6dc0\u51fa\u7389\u7c73\u54c1\u7c7b\u3001\u7528\u9014\u3001\u52a0\u5de5\u5c5e\u6027\u6216\u6d88\u8d39\u7279\u5f81\u3002
3. \u201c\u7389\u7c73\u201d\u53ea\u662f\u7528\u6237\u540d\u4e00\u90e8\u5206\u3001\u6bd4\u55bb\u3001\u5916\u53f7\u3001\u88c5\u9970\u6807\u7b7e\uff0c\u6216\u4e0e\u4e00\u5806\u522b\u7684\u98df\u7269\u8bcd\u5e76\u5217\u5806\u780c\uff0c\u6ca1\u6709\u56f4\u7ed5\u7389\u7c73\u5c55\u5f00\u8868\u8fbe\u3002
4. \u9605\u8bfb\u540e\u65e0\u6cd5\u56de\u7b54\u201c\u8fd9\u6761\u5185\u5bb9\u5177\u4f53\u5728\u8bf4\u7389\u7c73\u7684\u4ec0\u4e48\u7279\u5f81\u3001\u573a\u666f\u3001\u72b6\u6001\u3001\u95ee\u9898\u6216\u4ea7\u4e1a\u4fe1\u606f\u201d\uff0c\u4e00\u5f8b\u4e0d\u4fdd\u7559\u3002
5. \u6807\u9898\u6216\u6b63\u6587\u660e\u663e\u704c\u6c34\u3001\u91cd\u590d\u3001\u8bed\u4e49\u6df7\u4e71\u3001\u6ca1\u6709\u4e13\u4e1a\u4fe1\u606f\u5bc6\u5ea6\uff0c\u4e00\u5f8b\u4e0d\u4fdd\u7559\u3002

\u6807\u7b7e\u8f93\u51fa\u8981\u6c42\uff1a
1. `matched_aspects` \u5fc5\u987b\u8f93\u51fa\u4e13\u4e1a\u77ed\u6807\u7b7e\uff0c\u4f18\u5148\u8d34\u8fd1\u519c\u4e1a\u5730\u7269/\u519c\u60c5\u8868\u8fbe\u3002
2. `feature_signals` \u5c3d\u91cf\u7ed3\u6784\u5316\u62bd\u53d6\u4ee5\u4e0b\u5b57\u6bb5\uff1a`crop`\u3001`growth_stage`\u3001`field_scene`\u3001`farming_activity`\u3001`stress_or_disaster`\u3001`pest_or_disease`\u3001`phenotype`\u3001`industry_chain`\u3002
3. \u5982\u679c\u4e0d\u80fd\u62bd\u51fa\u4efb\u4f55\u6709\u6548\u4e13\u4e1a\u6807\u7b7e\uff0c\u901a\u5e38\u5e94\u5224\u5b9a\u4e3a `keep=false`\u3002
4. \u5bf9\u5fae\u535a\u77ed\u5e16\u8981\u4ece\u4e25\u5904\u7406\uff1b\u53ea\u8981\u7389\u7c73\u4e0d\u662f\u6838\u5fc3\u5bf9\u8c61\uff0c\u6216\u4fe1\u606f\u5bc6\u5ea6\u4e0d\u8db3\uff0c`score` \u5e94\u660e\u663e\u4f4e\u4e8e 0.75\u3002

\u8bf7\u8f93\u51fa JSON\uff1a
{{
  \"keep\": true \u6216 false,
  \"reason\": \"\u4e00\u53e5\u7b80\u77ed\u4e2d\u6587\u539f\u56e0\",
  \"score\": 0 \u5230 1 \u4e4b\u95f4\u7684\u5c0f\u6570,
  \"matched_aspects\": [\"\u4e13\u4e1a\u6807\u7b7e1\", \"\u4e13\u4e1a\u6807\u7b7e2\"],
  \"feature_signals\": {{
    \"crop\": [],
    \"growth_stage\": [],
    \"field_scene\": [],
    \"farming_activity\": [],
    \"stress_or_disaster\": [],
    \"pest_or_disease\": [],
    \"phenotype\": [],
    \"industry_chain\": []
  }}
}}

\u8f93\u5165\u4fe1\u606f\uff1a
- source: {source}
- query: {query}
- topic: {topic}
- title: {title}
- author: {author}
- url: {url}
- crop_tags: {crop_tags}
- content:
{content}
"""


def _parse_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    text = str(value).strip().lower()
    if not text:
        return default
    return text in {"1", "true", "yes", "y", "on"}


def _parse_int(value: Any, default: int) -> int:
    try:
        return int(str(value).strip())
    except Exception:
        return default


def _parse_float(value: Any, default: float) -> float:
    try:
        return float(str(value).strip())
    except Exception:
        return default


def _decode_env_value(raw: str) -> str:
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1]
    text = text.replace("\\n", "\n").replace("\\r", "\r").replace("\\t", "\t")
    return text


def _looks_like_mojibake(text: str) -> bool:
    raw = str(text or "").strip()
    if not raw:
        return False
    suspicious_hits = sum(raw.count(token) for token in ("浣", "銆", "锛", "鈥", "鍙", "鐜", "绫", "閲", "姘"))
    replacement_hits = raw.count("\ufffd") + raw.count("?")
    return suspicious_hits >= 6 or replacement_hits >= 8


def _resolve_prompt(raw_value: str, default_value: str) -> str:
    text = str(raw_value or "").strip()
    if not text or _looks_like_mojibake(text):
        return default_value
    return text


def _resolve_openai_endpoint(raw_value: str, default_suffix: str) -> str:
    text = str(raw_value or "").strip()
    if not text:
        return ""
    if text.endswith(default_suffix):
        return text
    if text.endswith("/"):
        text = text[:-1]
    if text.endswith("/v1"):
        return text + default_suffix
    return text


def load_dotenv_file(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not path.exists() or not path.is_file():
        return values

    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw_value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        values[key] = _decode_env_value(raw_value)
    return values


def load_semantic_env(root_dir: Path, l2_project_path: Optional[str] = None) -> Dict[str, str]:
    merged: Dict[str, str] = {}
    candidate_paths = [root_dir / ".env"]
    if l2_project_path:
        candidate_paths.append(Path(l2_project_path) / ".env")
    for path in candidate_paths:
        merged.update(load_dotenv_file(path))
    for key, value in os.environ.items():
        if key.startswith("SEMANTIC_FILTER_"):
            merged[key] = value
    return merged


def build_semantic_filter_config(root_dir: Path, l2_project_path: Optional[str] = None) -> Dict[str, Any]:
    env = load_semantic_env(root_dir=root_dir, l2_project_path=l2_project_path)
    enabled = _parse_bool(env.get("SEMANTIC_FILTER_ENABLED", ""), default=False)

    chat_url = str(env.get("SEMANTIC_FILTER_CHAT_URL", "")).strip()
    base_url = str(env.get("SEMANTIC_FILTER_BASE_URL", "")).strip()
    if not chat_url and base_url:
        chat_url = base_url.rstrip("/") + "/v1/chat/completions"
    embedding_url = _resolve_openai_endpoint(env.get("SEMANTIC_FILTER_EMBEDDING_URL", ""), "/embeddings")
    if not embedding_url and base_url:
        embedding_url = base_url.rstrip("/") + "/v1/embeddings"
    rerank_url = _resolve_openai_endpoint(env.get("SEMANTIC_FILTER_RERANK_URL", ""), "/rerank")

    model = str(env.get("SEMANTIC_FILTER_MODEL", "")).strip()
    embedding_model = str(env.get("SEMANTIC_FILTER_EMBEDDING_MODEL", "")).strip() or model
    query_generation_model = str(env.get("SEMANTIC_FILTER_QUERY_GENERATION_MODEL", "")).strip() or model
    rerank_model = str(env.get("SEMANTIC_FILTER_RERANK_MODEL", "")).strip()
    system_prompt = _resolve_prompt(env.get("SEMANTIC_FILTER_SYSTEM_PROMPT", ""), DEFAULT_SYSTEM_PROMPT)
    user_prompt_template = _resolve_prompt(env.get("SEMANTIC_FILTER_USER_PROMPT_TEMPLATE", ""), DEFAULT_USER_PROMPT_TEMPLATE)
    method = str(env.get("SEMANTIC_FILTER_METHOD", "query_rerank")).strip().lower() or "query_rerank"

    return {
        "enabled": enabled and bool(chat_url) and bool(model),
        "rawEnabled": enabled,
        "method": method,
        "chatUrl": chat_url,
        "embeddingUrl": embedding_url,
        "rerankUrl": rerank_url,
        "apiKey": str(env.get("SEMANTIC_FILTER_API_KEY", "")).strip(),
        "model": model,
        "embeddingModel": embedding_model,
        "queryGenerationModel": query_generation_model,
        "rerankModel": rerank_model,
        "systemPrompt": system_prompt,
        "userPromptTemplate": user_prompt_template,
        "timeoutSec": _parse_int(env.get("SEMANTIC_FILTER_TIMEOUT_SEC", 120), default=120),
        "temperature": _parse_float(env.get("SEMANTIC_FILTER_TEMPERATURE", 0), default=0.0),
        "maxTextChars": _parse_int(env.get("SEMANTIC_FILTER_MAX_TEXT_CHARS", 3000), default=3000),
        "maxTitleChars": _parse_int(env.get("SEMANTIC_FILTER_MAX_TITLE_CHARS", 180), default=180),
        "failOpen": _parse_bool(env.get("SEMANTIC_FILTER_FAIL_OPEN", "false"), default=False),
        "minScore": _parse_float(env.get("SEMANTIC_FILTER_MIN_SCORE", 0.75), default=0.75),
        "embeddingThreshold": _parse_float(env.get("SEMANTIC_FILTER_EMBEDDING_THRESHOLD", 0.58), default=0.58),
        "rerankThreshold": _parse_float(env.get("SEMANTIC_FILTER_RERANK_THRESHOLD", 0.15), default=0.15),
        "queryCount": _parse_int(env.get("SEMANTIC_FILTER_QUERY_COUNT", 10), default=10),
        "queryMaxTextChars": _parse_int(env.get("SEMANTIC_FILTER_QUERY_MAX_TEXT_CHARS", 220), default=220),
        "embeddingBatchSize": _parse_int(env.get("SEMANTIC_FILTER_EMBEDDING_BATCH_SIZE", 16), default=16),
        "fallbackToJudge": _parse_bool(env.get("SEMANTIC_FILTER_FALLBACK_TO_JUDGE", "true"), default=True),
        "debug": _parse_bool(env.get("SEMANTIC_FILTER_DEBUG", "false"), default=False),
    }


def _iter_json_records(path: Path) -> List[Dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".jsonl":
        records: List[Dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            raw = line.strip()
            if not raw:
                continue
            try:
                item = json.loads(raw)
            except Exception:
                continue
            if isinstance(item, dict):
                records.append(item)
        return records
    if suffix == ".json":
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return []
        if isinstance(payload, dict):
            return [payload]
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
    return []


def _write_json_records(path: Path, records: List[Dict[str, Any]]) -> None:
    suffix = path.suffix.lower()
    if suffix == ".jsonl":
        path.write_text(
            "\n".join(json.dumps(item, ensure_ascii=False) for item in records) + ("\n" if records else ""),
            encoding="utf-8",
        )
        return
    if suffix == ".json":
        if len(records) == 1:
            path.write_text(json.dumps(records[0], ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")


def _is_content_file(path: Path) -> bool:
    return "content" in path.name.lower()


def _is_comment_file(path: Path) -> bool:
    return "comment" in path.name.lower()


def _trim_text(text: str, max_chars: int) -> str:
    compact = re.sub(r"\s+", " ", text or "").strip()
    if len(compact) <= max_chars:
        return compact
    return compact[:max_chars].rstrip() + " ..."


def _extract_record_fields(
    record: Dict[str, Any],
    topic: str,
    query: str,
    source: str,
    cfg: Dict[str, Any],
) -> Dict[str, str]:
    title = ""
    for key in ("title", "desc", "content", "text"):
        value = str(record.get(key, "")).strip()
        if value:
            title = value
            break

    content = ""
    for key in ("content", "desc", "text", "note_text", "article_text"):
        value = str(record.get(key, "")).strip()
        if value:
            content = value
            break

    author = ""
    for key in ("nickname", "author", "user_name", "screen_name", "creator_name", "blogger_name"):
        value = str(record.get(key, "")).strip()
        if value:
            author = value
            break

    url = ""
    for key in ("note_url", "url", "detail_url", "post_url", "share_url"):
        value = str(record.get(key, "")).strip()
        if value:
            url = value
            break

    crop_tags = record.get("cropTags", [])
    if not isinstance(crop_tags, list):
        crop_tags = []

    return {
        "topic": topic,
        "query": query,
        "source": source,
        "title": _trim_text(title, int(cfg.get("maxTitleChars", 180))),
        "content": _trim_text(content, int(cfg.get("maxTextChars", 3000))),
        "author": author,
        "url": url,
        "crop_tags": json.dumps(crop_tags, ensure_ascii=False),
    }


def _text_contains_crop_alias(text: str, topic: str) -> bool:
    haystack = str(text or "").lower()
    topic_text = str(topic or "").strip()
    aliases = {
        "玉米": ("玉米", "苞米", "青贮玉米", "水果玉米", "甜玉米", "糯玉米", "黑玉米", "花玉米"),
    }
    candidates = aliases.get(topic_text, (topic_text,)) if topic_text else tuple()
    normalized = tuple(alias.lower() for alias in candidates if alias)
    return any(alias in haystack for alias in normalized)


def _has_professional_corn_signal(text: str) -> bool:
    haystack = str(text or "").strip().lower()
    signal_tokens = (
        "玉米田",
        "农田",
        "地块",
        "田间",
        "播种",
        "出苗",
        "苗情",
        "长势",
        "拔节",
        "抽雄",
        "吐丝",
        "灌浆",
        "成熟",
        "收获",
        "青贮",
        "病虫害",
        "虫害",
        "病害",
        "倒伏",
        "干旱",
        "墒情",
        "灌溉",
        "施肥",
        "植保",
        "穗",
        "籽粒",
        "亩产",
        "产量",
        "收购",
        "粮站",
        "行情",
        "价格",
        "现货",
        "期货",
        "仓储",
        "烘干",
        "深加工",
        "淀粉",
        "酒精",
        "饲料",
        "采购",
        "入库",
        "流通",
        "贸易",
    )
    return any(token in haystack for token in signal_tokens)


def _is_alias_only_noise(text: str) -> bool:
    haystack = str(text or "").strip().lower()
    reject_patterns = (
        "玉米症",
        "笑得都有玉米症",
        "这个点才收到",
        "死微博",
        "没给我题",
        "上次聊天",
        "今天聊天",
        "微博延迟",
        "哈哈哈",
        "笑晕",
        "晚安",
    )
    return any(token in haystack for token in reject_patterns)


def _looks_like_social_noise(text: str) -> bool:
    haystack = str(text or "").strip().lower()
    if not haystack:
        return True
    noise_tokens = (
        "微博",
        "消息",
        "笑死",
        "笑晕",
        "晚安",
        "哈哈",
        "你坤",
        "有人这个点才收到",
        "我不行了",
        "给我买",
        "大半夜",
        "你特么",
    )
    return any(token in haystack for token in noise_tokens)


def apply_presemantic_hard_filter(
    record: Dict[str, Any],
    topic: str,
    query: str,
    source: str,
) -> Optional[Dict[str, Any]]:
    fields = _extract_record_fields(record=record, topic=topic, query=query, source=source, cfg={})
    title = fields.get("title", "")
    content = fields.get("content", "")
    combined_text = f"{title}\n{content}".strip()
    has_crop_alias = _text_contains_crop_alias(combined_text, topic)

    if _is_alias_only_noise(combined_text):
        return {
            "keep": False,
            "reason": "虽出现玉米字样，但属于社交噪声或玩梗，不是玉米实体信息",
            "score": 0.0,
            "matched_aspects": [],
            "feature_signals": {},
            "rule": "hard_filter:alias_only_noise",
        }

    # For self-media feature collection, reject noisy social chatter that does not
    # explicitly mention the target crop in title/body.
    if not has_crop_alias and _looks_like_social_noise(combined_text):
        return {
            "keep": False,
            "reason": "正文/标题未体现玉米实体语义，属于社交闲聊噪声",
            "score": 0.0,
            "matched_aspects": [],
            "feature_signals": {},
            "rule": "hard_filter:no_crop_alias_social_noise",
        }

    if not has_crop_alias and len(combined_text) < 80:
        return {
            "keep": False,
            "reason": "正文/标题未体现玉米实体语义，且信息量过低",
            "score": 0.0,
            "matched_aspects": [],
            "feature_signals": {},
            "rule": "hard_filter:no_crop_alias_short_text",
        }

    return None


def _render_prompt_template(template: str, fields: Dict[str, str]) -> str:
    rendered = str(template or "")
    for key, value in fields.items():
        rendered = rendered.replace("{" + key + "}", str(value))
    return rendered


def _extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except Exception:
        pass

    match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _normalize_feature_signals(payload: Any) -> Dict[str, List[str]]:
    normalized: Dict[str, List[str]] = {}
    if not isinstance(payload, dict):
        return normalized
    for key, value in payload.items():
        name = str(key).strip()
        if not name:
            continue
        if isinstance(value, list):
            values = [str(item).strip() for item in value if str(item).strip()]
        elif value is None:
            values = []
        else:
            text = str(value).strip()
            values = [text] if text else []
        normalized[name] = values
    return normalized


def _normalize_result(payload: Optional[Dict[str, Any]], min_score: float) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        return {
            "keep": False,
            "reason": "model returned invalid payload",
            "score": 0.0,
            "matched_aspects": [],
            "feature_signals": {},
        }

    score = payload.get("score", payload.get("relevance_score", payload.get("confidence", 0.0)))
    try:
        score_value = float(score)
    except Exception:
        score_value = 0.0

    keep_raw = payload.get("keep")
    if isinstance(keep_raw, bool):
        keep = keep_raw
    else:
        keep = _parse_bool(keep_raw, default=False)
    if score_value < min_score:
        keep = False

    matched_aspects = payload.get("matched_aspects", payload.get("matchedAspects", payload.get("tags", [])))
    if not isinstance(matched_aspects, list):
        matched_aspects = []

    feature_signals = _normalize_feature_signals(
        payload.get("feature_signals", payload.get("featureSignals", {}))
    )

    return {
        "keep": keep,
        "reason": str(payload.get("reason", "")).strip(),
        "score": score_value,
        "matched_aspects": [str(item).strip() for item in matched_aspects if str(item).strip()],
        "feature_signals": feature_signals,
    }


def _build_openai_headers(cfg: Dict[str, Any]) -> Dict[str, str]:
    headers = {"Content-Type": "application/json"}
    api_key = str(cfg.get("apiKey", "")).strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _call_openai_compatible_json(url: str, body: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
    request = urllib.request.Request(
        url=url,
        data=json.dumps(body).encode("utf-8"),
        headers=_build_openai_headers(cfg),
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=int(cfg["timeoutSec"])) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"semantic filter http error {exc.code}: {raw[:500]}") from exc
    except Exception as exc:
        raise RuntimeError(f"semantic filter request failed: {exc}") from exc

    try:
        payload = json.loads(raw)
    except Exception as exc:
        raise RuntimeError(f"semantic filter invalid response json: {raw[:500]}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError(f"semantic filter invalid response payload: {raw[:500]}")
    return payload


def _generate_query_seed_lines(topic: str, query: str, source: str) -> str:
    primary_topic = str(topic or "").strip() or str(query or "").strip()
    return (
        "请围绕目标主题生成用于召回和筛选的短查询模板，强调农业地物和作物特征。\n"
        f"主题: {primary_topic}\n"
        f"原始查询: {query}\n"
        f"来源: {source}\n"
        "输出 10 条中文短查询，每行一条，不要编号，不要解释。\n"
        "优先覆盖：田块场景、生育期、农事活动、病虫害、灾害胁迫、长势表型、收购价格、仓储运输、加工用途。"
    )


def _normalize_query_lines(lines: Sequence[str], query: str, topic: str, max_count: int) -> List[str]:
    normalized: List[str] = []
    for raw in lines:
        text = re.sub(r"^\s*[-*\d\.\)\u3001]+\s*", "", str(raw or "").strip())
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        if "[" in text or "]" in text:
            continue
        if "输出" in text or "模板" in text or "替换" in text or "提供" in text:
            continue
        if text not in normalized:
            normalized.append(text)
        if len(normalized) >= max_count:
            break
    for fallback in (str(query or "").strip(), str(topic or "").strip()):
        if fallback and fallback not in normalized:
            normalized.append(fallback)
        if len(normalized) >= max_count:
            break
    return normalized[:max_count]


def _build_default_semantic_queries(topic: str, query: str) -> List[str]:
    primary = str(topic or "").strip() or str(query or "").strip() or "目标作物"
    return [
        f"{primary} 田块 场景",
        f"{primary} 生育期 长势",
        f"{primary} 出苗 拔节 抽雄 吐丝",
        f"{primary} 病虫害 倒伏",
        f"{primary} 干旱 渍害 墒情",
        f"{primary} 播种 施肥 灌溉 收获",
        f"{primary} 青贮 籽粒 成熟",
        f"{primary} 收购 价格 行情",
        f"{primary} 仓储 运输 烘干",
        f"{primary} 深加工 饲料 淀粉",
    ]


def generate_semantic_queries(topic: str, query: str, source: str, cfg: Dict[str, Any]) -> List[str]:
    req_body = {
        "model": cfg.get("queryGenerationModel") or cfg.get("model"),
        "messages": [
            {
                "role": "system",
                "content": "你是农业检索查询扩展助手，只输出查询模板，不输出解释。",
            },
            {
                "role": "user",
                "content": _generate_query_seed_lines(topic=topic, query=query, source=source),
            },
        ],
        "temperature": 0.2,
    }
    payload = _call_openai_compatible_json(str(cfg["chatUrl"]), req_body, cfg)
    content = ""
    choices = payload.get("choices", [])
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            message = first.get("message", {})
            if isinstance(message, dict):
                content = str(message.get("content", "")).strip()
    query_lines = _normalize_query_lines(
        [line for line in content.splitlines() if str(line).strip()],
        query=query,
        topic=topic,
        max_count=max(1, int(cfg.get("queryCount", 10))),
    )
    defaults = _build_default_semantic_queries(topic=topic, query=query)
    merged = _normalize_query_lines(
        list(query_lines) + defaults,
        query=query,
        topic=topic,
        max_count=max(1, int(cfg.get("queryCount", 10))),
    )
    if not merged:
        raise RuntimeError("query generation returned empty result")
    return merged


def request_embeddings(inputs: Sequence[str], cfg: Dict[str, Any]) -> List[List[float]]:
    if not inputs:
        return []
    req_body = {
        "model": cfg.get("embeddingModel") or cfg.get("model"),
        "input": list(inputs),
    }
    payload = _call_openai_compatible_json(str(cfg["embeddingUrl"]), req_body, cfg)
    data = payload.get("data", [])
    if not isinstance(data, list) or len(data) != len(inputs):
        raise RuntimeError("embedding response size mismatch")
    vectors: List[List[float]] = []
    for item in data:
        if not isinstance(item, dict):
            raise RuntimeError("embedding response item invalid")
        embedding = item.get("embedding", [])
        if not isinstance(embedding, list) or not embedding:
            raise RuntimeError("embedding vector missing")
        vectors.append([float(x) for x in embedding])
    return vectors


def request_rerank_scores(query_text: str, documents: Sequence[str], cfg: Dict[str, Any]) -> List[float]:
    if not documents:
        return []
    req_body = {
        "model": cfg.get("rerankModel"),
        "query": query_text,
        "documents": list(documents),
    }
    payload = _call_openai_compatible_json(str(cfg["rerankUrl"]), req_body, cfg)
    results = payload.get("results", payload.get("data", []))
    if not isinstance(results, list):
        raise RuntimeError("rerank response invalid")
    scores = [0.0] * len(documents)
    for idx, item in enumerate(results):
        if not isinstance(item, dict):
            continue
        index = item.get("index", idx)
        try:
            target = int(index)
        except Exception:
            target = idx
        if not (0 <= target < len(documents)):
            continue
        score_raw = (
            item.get("relevance_score", item.get("score", item.get("relevanceScore", 0.0)))
        )
        try:
            scores[target] = float(score_raw)
        except Exception:
            scores[target] = 0.0
    return scores


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(float(a) * float(b) for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(float(a) * float(a) for a in vec_a))
    norm_b = math.sqrt(sum(float(b) * float(b) for b in vec_b))
    if norm_a <= 0 or norm_b <= 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _build_embedding_text(fields: Dict[str, str], cfg: Dict[str, Any]) -> str:
    crop_tags = str(fields.get("crop_tags", "")).strip()
    text = "\n".join(
        part
        for part in (
            f"topic: {fields.get('topic', '')}",
            f"title: {fields.get('title', '')}",
            f"content: {fields.get('content', '')}",
            f"crop_tags: {crop_tags}",
        )
        if str(part).strip()
    ).strip()
    return _trim_text(text, int(cfg.get("maxTextChars", 3000)))


def invoke_query_embedding_filter(
    record: Dict[str, Any],
    topic: str,
    query: str,
    source: str,
    cfg: Dict[str, Any],
    query_texts: Sequence[str],
    query_vectors: Sequence[Sequence[float]],
) -> Dict[str, Any]:
    fields = _extract_record_fields(record=record, topic=topic, query=query, source=source, cfg=cfg)
    record_text = _build_embedding_text(fields, cfg)
    record_vector = request_embeddings([record_text], cfg)[0]
    scored_queries: List[Tuple[float, str]] = []
    for query_text, query_vector in zip(query_texts, query_vectors):
        scored_queries.append((cosine_similarity(record_vector, query_vector), str(query_text)))
    scored_queries.sort(key=lambda item: item[0], reverse=True)
    top_score = float(scored_queries[0][0]) if scored_queries else 0.0
    top_queries = [text for _score, text in scored_queries[:3] if text]
    keep = top_score >= float(cfg.get("embeddingThreshold", 0.58))
    reason = (
        f"embedding top similarity={top_score:.3f}, top_query={top_queries[0]}"
        if top_queries
        else f"embedding top similarity={top_score:.3f}"
    )
    return {
        "keep": keep,
        "reason": reason,
        "score": top_score,
        "matched_aspects": top_queries,
        "feature_signals": {
            "query_templates": top_queries,
        },
        "method": "query_embedding",
    }


def invoke_query_rerank_filter(
    record: Dict[str, Any],
    topic: str,
    query: str,
    source: str,
    cfg: Dict[str, Any],
    query_texts: Sequence[str],
) -> Dict[str, Any]:
    fields = _extract_record_fields(record=record, topic=topic, query=query, source=source, cfg=cfg)
    record_text = _build_embedding_text(fields, cfg)
    scores = request_rerank_scores(record_text, query_texts, cfg)
    scored_queries = list(zip(scores, [str(item) for item in query_texts]))
    scored_queries.sort(key=lambda item: item[0], reverse=True)
    top_score = float(scored_queries[0][0]) if scored_queries else 0.0
    top_queries = [text for _score, text in scored_queries[:3] if text]
    keep = top_score >= float(cfg.get("rerankThreshold", 0.15))
    reason = (
        f"rerank top score={top_score:.3f}, top_query={top_queries[0]}"
        if top_queries
        else f"rerank top score={top_score:.3f}"
    )
    return {
        "keep": keep,
        "reason": reason,
        "score": top_score,
        "matched_aspects": top_queries,
        "feature_signals": {
            "query_templates": top_queries,
        },
        "method": "query_rerank",
    }


def invoke_semantic_filter_model(
    record: Dict[str, Any],
    topic: str,
    query: str,
    source: str,
    cfg: Dict[str, Any],
) -> Dict[str, Any]:
    fields = _extract_record_fields(record=record, topic=topic, query=query, source=source, cfg=cfg)
    user_prompt = _render_prompt_template(str(cfg["userPromptTemplate"]), fields)
    req_body = {
        "model": cfg["model"],
        "messages": [
            {"role": "system", "content": cfg["systemPrompt"]},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": cfg["temperature"],
        "response_format": {"type": "json_object"},
    }
    payload = _call_openai_compatible_json(str(cfg["chatUrl"]), req_body, cfg)

    content = ""
    if isinstance(payload, dict):
        choices = payload.get("choices", [])
        if isinstance(choices, list) and choices:
            first = choices[0]
            if isinstance(first, dict):
                message = first.get("message", {})
                if isinstance(message, dict):
                    content = str(message.get("content", "")).strip()

    result = _normalize_result(_extract_json_object(content), float(cfg["minScore"]))
    result["raw"] = content
    return result


def apply_semantic_filter_to_output_dir(
    root: str | Path,
    topic: str,
    query: str,
    source: str,
    cfg: Dict[str, Any],
) -> Tuple[int, int, int, int]:
    base = Path(root)
    if not base.exists():
        return 0, 0, 0, 0

    files = 0
    records = 0
    kept = 0
    errors = 0
    retained_note_ids: Set[str] = set()
    comment_paths: List[Path] = []
    query_texts: List[str] = []
    query_vectors: List[List[float]] = []
    method = str(cfg.get("method", "query_rerank")).strip().lower()
    use_query_rerank = (
        method == "query_rerank"
        and bool(str(cfg.get("rerankUrl", "")).strip())
        and bool(str(cfg.get("rerankModel", "")).strip())
    )
    use_query_embedding = (
        method == "query_embedding"
        and bool(str(cfg.get("embeddingUrl", "")).strip())
        and bool(str(cfg.get("embeddingModel", "")).strip())
    )
    if use_query_rerank or use_query_embedding:
        try:
            query_texts = generate_semantic_queries(topic=topic, query=query, source=source, cfg=cfg)
            if use_query_embedding:
                query_vectors = request_embeddings(query_texts, cfg)
        except Exception:
            if bool(cfg.get("fallbackToJudge", True)):
                use_query_rerank = False
                use_query_embedding = False
                query_texts = []
                query_vectors = []
            else:
                raise

    for path in base.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in (".json", ".jsonl"):
            continue
        if _is_comment_file(path):
            comment_paths.append(path)
            continue
        if not _is_content_file(path):
            continue

        original_records = _iter_json_records(path)
        if not original_records:
            continue

        output_records: List[Dict[str, Any]] = []
        for record in original_records:
            records += 1
            keep_record = True
            semantic_result: Dict[str, Any]
            hard_filter_result = apply_presemantic_hard_filter(
                record=record,
                topic=topic,
                query=query,
                source=source,
            )
            if hard_filter_result is not None:
                semantic_result = hard_filter_result
                keep_record = False
            else:
                try:
                    if use_query_rerank:
                        semantic_result = invoke_query_rerank_filter(
                            record=record,
                            topic=topic,
                            query=query,
                            source=source,
                            cfg=cfg,
                            query_texts=query_texts,
                        )
                    elif use_query_embedding:
                        semantic_result = invoke_query_embedding_filter(
                            record=record,
                            topic=topic,
                            query=query,
                            source=source,
                            cfg=cfg,
                            query_texts=query_texts,
                            query_vectors=query_vectors,
                        )
                    else:
                        semantic_result = invoke_semantic_filter_model(
                            record=record,
                            topic=topic,
                            query=query,
                            source=source,
                            cfg=cfg,
                        )
                    keep_record = bool(semantic_result.get("keep", False))
                except Exception as exc:
                    if (use_query_rerank or use_query_embedding) and bool(cfg.get("fallbackToJudge", True)):
                        try:
                            semantic_result = invoke_semantic_filter_model(
                                record=record,
                                topic=topic,
                                query=query,
                                source=source,
                                cfg=cfg,
                            )
                            semantic_result["method"] = "judge_fallback"
                            keep_record = bool(semantic_result.get("keep", False))
                        except Exception as judge_exc:
                            errors += 1
                            semantic_result = {
                                "keep": bool(cfg.get("failOpen", True)),
                                "reason": f"semantic filter error: embedding={exc}; judge={judge_exc}",
                                "score": 0.0,
                                "matched_aspects": [],
                                "feature_signals": {},
                            }
                            keep_record = bool(cfg.get("failOpen", True))
                    else:
                        errors += 1
                        semantic_result = {
                            "keep": bool(cfg.get("failOpen", True)),
                            "reason": f"semantic filter error: {exc}",
                            "score": 0.0,
                            "matched_aspects": [],
                            "feature_signals": {},
                        }
                        keep_record = bool(cfg.get("failOpen", True))

            record["semanticFilter"] = {
                "enabled": True,
                "model": cfg.get("model", ""),
                "method": semantic_result.get("method", "judge"),
                "keep": keep_record,
                "reason": semantic_result.get("reason", ""),
                "score": semantic_result.get("score", 0.0),
                "matchedAspects": semantic_result.get("matched_aspects", []),
                "featureSignals": semantic_result.get("feature_signals", {}),
            }
            if (use_query_rerank or use_query_embedding) and query_texts:
                record["semanticFilter"]["queryTemplates"] = list(query_texts)
            if semantic_result.get("rule"):
                record["semanticFilter"]["rule"] = semantic_result.get("rule")
            if cfg.get("debug") and semantic_result.get("raw"):
                record["semanticFilter"]["rawResponse"] = semantic_result.get("raw")

            if keep_record:
                output_records.append(record)
                kept += 1
                note_id = str(record.get("note_id", "")).strip()
                if note_id:
                    retained_note_ids.add(note_id)

        _write_json_records(path, output_records)
        files += 1

    for path in comment_paths:
        comments = _iter_json_records(path)
        if not comments:
            continue
        filtered_comments: List[Dict[str, Any]] = []
        for comment in comments:
            note_id = str(comment.get("note_id", "")).strip()
            if note_id and note_id in retained_note_ids:
                filtered_comments.append(comment)
        _write_json_records(path, filtered_comments)
        files += 1

    return files, records, kept, errors
