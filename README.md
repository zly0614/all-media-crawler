# All Media Crawler

## 当前目标

这个仓库现在只保留两条主线：

- 信息获取：按来源抓取新闻站点、自媒体和外网来源
- 信息评估：对抓取结果做去重、打标、语义过滤，并输出汇总统计

已经移除或停用的方向：

- `paper.people.com.cn` 人民日报网专用链路
- 探测/试跑类辅助脚本
- 本地向量库与批处理启动壳脚本

## 当前结构统计

- `scripts/` 下 Python 脚本：`28`
- 核心采集/评估/基础模块脚本：`18`
  - 含模块拆分后的新文件（`router.py`, `l1_builder.py`, `l2_builder.py`, `dedup.py`, `l2_normalizer.py`, `pipeline.py`, `output_paths.py`, `base_site_crawler.py`）
- 编排/服务层脚本：`8`
- 来源合规扫描脚本：`1`（`compliance_scanner.py`）
- 已删除的历史脚本：`6`
  - `paper_people_crawler.py`
  - `l1_source_probe.py`
  - `local_vector_store.py`
  - `start_batch_crawl.bat`
  - `start_batch_crawl.ps1`
  - `start_batch_crawl.sh`

## 精简后的主流程

### 1. 信息源接入与合规评估

先接入来源，再决定怎么抓：

1. `scripts/source_onboarding.py`
   - 输入一个网址或域名
   - 归一化来源
   - 推断是 `news`、`self_media` 还是 `external`
   - 生成候选配置
2. `scripts/analyze_source_policies.py`
   - 拉取 `robots.txt`
   - 解析 `Allow / Disallow / Crawl-delay`
   - 输出策略建议
   - 严格站点给出更保守的抓取方案
3. `scripts/compliance_scanner.py`
   - 合规扫描引擎（法律声明解析 + 风险评估）
   - 覆盖 robots.txt / ToS / 隐私政策 / 版权声明
   - 输出到 `output/_compliance/registry.json`

### 2. 按来源抓取

统一入口只有一个：

- `scripts/run_by_source.py`

它负责：

- 读取参数和来源配置
- 调用拆分后的模块完成路由、命令构建、去重
- 控制窗口、重试、结果目录
- 写 `topic-summary.json`

内部模块（2026-06 重构拆分）：

| 模块 | 职责 |
|------|------|
| `router.py` | 路由解析、source 分类、配置加载 |
| `l1_builder.py` | 新闻站点（people/news_cn/farmer/sohu/L1）命令构建 |
| `l2_builder.py` | 自媒体（L2）命令构建、关键字批处理 |
| `dedup.py` | L1/L2 去重逻辑 |
| `l2_normalizer.py` | L2 输出规范化 → article 目录 |
| `pipeline.py` | 编排工具函数（配置加载、时间窗口、汇总） |

路由分为三类：

- L1 新闻/公开站点
- L2 自媒体/平台型来源
- 专用站点（people/news_cn/farmer/sohu）

四个专用爬虫已统一继承 `base_site_crawler.py` 基类：

| 爬虫 | 基类 |
|------|------|
| `people_crawler.py` | `BaseSiteCrawler` |
| `news_cn_crawler.py` | `BaseSiteCrawler` |
| `farmer_crawler.py` | `BaseSiteCrawler` |
| `sohu_crawler.py` | `BaseSiteCrawler` |

### 3. 结果评估

抓取完成后，继续在 `run_by_source.py` 内完成评估链：

1. `scripts/content_tagging.py`
   - 作物相关打标
   - 自媒体标签筛选
   - 排除词过滤
2. `scripts/semantic_filtering.py`
   - 语义相关性过滤
3. `scripts/output_overview.py`
   - 维护输出目录
   - 汇总 `summary.json`
   - 汇总 `topic-summary.json`

## 哪个脚本负责哪一块

### 核心采集/评估脚本

- `scripts/run_by_source.py`
  - 总控入口
  - 负责来源路由、命令拼装、执行、后处理、汇总
  - 内部逻辑已拆分为以下子模块
- `scripts/router.py`
  - 路由解析、source 分类、配置加载
- `scripts/l1_builder.py`
  - L1 / people / news_cn / farmer / sohu 命令构建
- `scripts/l2_builder.py`
  - L2 命令构建、关键字构建、config 覆盖注入
- `scripts/dedup.py`
  - L1/L2 去重逻辑、L2 内容辅助函数
- `scripts/l2_normalizer.py`
  - L2 输出规范化 → article 目录
- `scripts/pipeline.py`
  - 编排工具函数（配置加载、时间窗口、汇总）
- `scripts/output_paths.py`
  - 路径构建逻辑集中管理
- `scripts/base_site_crawler.py`
  - 爬虫基类（Session 管理、HTML 获取、文本评分、输出保存）
- `scripts/source_onboarding.py`
  - 新来源接入入口
  - 输入域名，输出候选来源配置
- `scripts/analyze_source_policies.py`
  - `robots.txt` 合规分析
  - 输出建议抓取策略
- `scripts/compliance_scanner.py`
  - 合规扫描引擎
  - 自动扫描 robots.txt / ToS / 隐私 / 版权 / 法律声明
  - 输出合规风险评估
- `scripts/content_tagging.py`
  - 内容打标与规则过滤
- `scripts/semantic_filtering.py`
  - 语义过滤
- `scripts/output_overview.py`
  - 输出目录和 summary 维护
- `scripts/spider_xhs_adapter.py`
  - 小红书专用适配层
  - 负责 XHS cookie 预检、帖子抓取、按 URL 抓评论
- `reference/workflow-simple/scripts/site_search_crawler.py`
  - 通用 L1 新闻站点抓取器
- `reference/workflow-complex/scripts/MediaCrawler/main.py`
  - 平台型自媒体主抓取入口
- `reference/workflow-complex/scripts/MediaCrawler/tools/manual_auth.py`
  - 人工辅助登录等待逻辑

### 站点专用抓取脚本

均已统一继承 `scripts/base_site_crawler.py` 基类：

- `scripts/people_crawler.py`
  - `people.com.cn`
- `scripts/news_cn_crawler.py`
  - `news.cn`
- `scripts/farmer_crawler.py`
  - `farmer.com.cn`
- `scripts/sohu_crawler.py`
  - `sohu.com`

### 编排脚本

- `scripts/run_non_self_media_topics.py`
  - 多主题跑国内新闻来源
- `scripts/run_news_sources_parallel.py`
  - 单主题下，多个新闻来源并发抓取
- `scripts/run_external_sites.py`
  - 单主题跑外网站点
- `scripts/run_external_multi_topics.py`
  - 多主题跑外网站点
- `scripts/run_multi_topics.py`
  - 通用多主题串行入口

### 服务接口

- `scripts/rest_api_server.py`
  - 对外 REST API
  - 推荐外部系统直接调用
- `scripts/mcp_server.py`
  - MCP 封装层
  - 内部工具化调用

## 当前推荐使用方式

### 单主题抓取

```bash
python scripts/run_by_source.py --query 小麦 --topic 小麦 --sources people.com.cn,news.cn,cctv.com,chinanews.com.cn,farmer.com.cn,sohu.com
```

### 新闻来源并发抓取

```bash
python scripts/run_news_sources_parallel.py --query 小麦
```

### 新来源接入与规则分析

```bash
python scripts/source_onboarding.py --url https://example.com
python scripts/analyze_source_policies.py --sources example.com
```

### 对外调用

```bash
python scripts/rest_api_server.py
```

统一 REST 入口：

- `POST /api/crawl`

## 输出结果

合规扫描输出：

- `output/_compliance/registry.json` — 全来源合规台账

主题级输出：

- `output/<topic>/topic-summary.json`

来源级输出：

- `output/<topic>/<category>/<source>/summary.json`

自媒体来源额外保留：

- `raw/`
- `processed/`

## 当前设计结论

这个仓库现在的最小可理解结构可以概括成一句话：

`onboarding → compliance_scanner / analyze_source_policies → run_by_source → 站点或平台抓取脚本 → content_tagging/semantic_filtering → output_overview/summary`

如果后续继续精简，优先只动两类文件：

- 过时的文档和测试配置
- 不再被 `run_by_source.py`、`rest_api_server.py`、`mcp_server.py` 引用的历史脚本
