---
name: all-media-crawler
description: 精简后的媒体抓取技能。统一来源接入、抓取、评估和汇总，新闻站点优先走 L1，自媒体优先走平台专用链路。
---

# All Media Crawler

## 核心入口

- 来源接入：`scripts/source_onboarding.py`
- robots 规则分析：`scripts/analyze_source_policies.py`
- 统一抓取入口：`scripts/run_by_source.py`
- 外部 API：`scripts/rest_api_server.py`

## 当前支持的主链路

### 新闻站点

- `people.com.cn` -> `scripts/people_crawler.py`
- `news.cn` -> `scripts/news_cn_crawler.py`
- `farmer.com.cn` -> `scripts/farmer_crawler.py`
- `sohu.com` -> `scripts/sohu_crawler.py`
- 其他公开站点 -> `reference/workflow-simple/scripts/site_search_crawler.py`

### 自媒体

- 小红书 -> `scripts/spider_xhs_adapter.py`
- 其他平台型来源 -> `reference/workflow-complex/scripts/MediaCrawler/main.py`

## 评估链路

抓取结果统一由这些脚本继续处理：

- `scripts/content_tagging.py`
- `scripts/semantic_filtering.py`
- `scripts/output_overview.py`

## 当前不再支持

- `paper.people.com.cn`
- 历史探测和本地向量库脚本

## 推荐工作流

1. 新来源先跑 `source_onboarding.py`
2. 再跑 `analyze_source_policies.py`
3. 再用 `run_by_source.py` 正式抓取
4. 结果看 `output/<topic>/topic-summary.json`
