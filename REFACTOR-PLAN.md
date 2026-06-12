# All Media Crawler 重构规划

本文档记录项目的优化方向和逐项进度。每完成一项，在 `[ ]` 内打 `x` 并记录完成日期。

---

## 项 1：run_by_source.py 拆分为模块

**现状**：`scripts/run_by_source.py` 2758 行，包含路由、命令构建、去重、payload 构建、Markdown 渲染、质量评分等多个不相关的职责。

**方案**：拆分为以下模块，`run_by_source.py` 只保留 CLI 入口和编排逻辑。

| 新文件 | 职责 | 来源函数 |
|--------|------|----------|
| `scripts/router.py` | 路由解析、source 分类、配置加载 | `resolve_route`, `resolve_source_category`, `load_source_config`, `load_params_file` 等 |
| `scripts/l1_builder.py` | L1 / people / news_cn / farmer / sohu 命令构建 | `build_l1_command`, `build_people_command`, `build_news_cn_command`, `build_farmer_command`, `build_sohu_command` |
| `scripts/l2_builder.py` | L2 命令构建、关键字构建、config 覆盖注入 | `build_l2_command`, `build_l2_keywords_value`, `build_l2_keyword_batches`, `apply_l2_window_to_mediacrawler_config`, `apply_l2_runtime_overrides_to_mediacrawler_config` |
| `scripts/dedup.py` | L1/L2 去重逻辑 | `dedup_key_from_record`, `dedup_json_records_in_file`, `l2_is_near_duplicate`, `l2_register_dedup_tokens`, `dedup_l2_content_only` 等 |
| `scripts/l2_normalizer.py` | L2 输出规范化 | `normalize_l2_output_to_article_dirs`, `build_l2_article_payload`, `build_l2_article_markdown`, `build_l2_article_markdown_v2` |
| `scripts/pipeline.py` | 编排逻辑（main 中的循环） | `main()` 中的 `for source in sources` 循环、`build_time_windows`, `record_topic_source_result` 等 |

**注意事项**：
- 保留 `run_by_source.py` 的 CLI 接口不变，对外兼容
- 拆分后 `from scripts.dedup import ...` 等不会造成循环依赖
- `L2_NORMALIZED_MARKER` 等常量移到合适的模块

**状态**：[x] 已完成（2026-06-03）

---

## 项 2：爬虫公共基类

**现状**：`people_crawler.py`、`news_cn_crawler.py`、`farmer_crawler.py`、`sohu_crawler.py` 代码结构高度相似，重复以下逻辑：
- Session 管理 / retry / adapter 配置
- HTML 获取 + encoding 自动检测
- Meta charset 探测
- 文本质量评分（`text_quality_score`）
- 标题去重 / 输出保存（article.json + article.md + images.txt）
- 命令行参数解析

**方案**：提取 `scripts/base_site_crawler.py`，定义基类和模板方法。

```python
class BaseSiteCrawler(ABC):
    # 子类只需实现：
    @abstractmethod
    def discover_urls(self, session, query, ...) -> List[str]: ...
    @abstractmethod
    def extract_article(self, session, url, ...) -> Optional[Article]: ...

    # 基类提供：
    def make_session(self) -> requests.Session: ...
    def fetch_html(self, session, url, ...) -> Optional[str]: ...
    def decode_html(self, raw, preferred, header_encoding) -> str: ...
    def save_output(self, topic, urls, articles, ...) -> dict: ...
    def run(self, args) -> int: ...  # 通用主循环
```

**注意事项**：
- `news_cn_crawler` 有 cloudscraper fallback、mojibake 修复等特殊逻辑，基类预留 hook 点
- `farmer_crawler` 使用 POST API 而非 HTML 搜索，`discover_urls` 差异较大，基类接口需兼容
- 现有 crawler 逐个迁移，不一次性全部改动

**状态**：[x] 已完成（2026-06-04）

---

## 项 3：配置系统类型化

**现状**：配置是纯嵌套字典，取值时大量 `str(override.get("l2_xxx", "")).strip() or "default"`，无类型安全、无 IDE 补全、错误值只能在运行时暴露。

**方案**：引入 `pydantic` 或 `dataclass` 定义配置模型。

```python
from pydantic import BaseModel, Field
from typing import Optional

class L2Config(BaseModel):
    platform: str
    lt: str = "qrcode"
    headless: bool = False
    enable_cdp_mode: bool = True
    cookie: Optional[str] = None
    cookie_file: Optional[Path] = None
    limit: int = 50
    max_comments: int = 20
    sleep_sec: float = 0
    query_prefixes: list[str] = []
    query_batch_size: int = 0
    extra_args: list[str] = []

class SourceConfig(BaseModel):
    route: str
    category: Optional[str] = None
    l2: Optional[L2Config] = None
    l1_limit: int = 50
    timeout: int = 30
    delay_ms: int = 900
    # ...
```

**注意事项**：
- 先用类型化的模型包装现有 JSON 加载结果，不改变 JSON 文件格式
- `config/source-config.json` 结构保持不变以兼容外部调用方
- 模型验证失败时给出明确的错误消息（哪个字段、哪个 source）

**状态**：[ ] 待开始

---

## 项 4：消除运行时写 L2 源文件配置

**现状**：`apply_l2_window_to_mediacrawler_config()` 和 `apply_l2_runtime_overrides_to_mediacrawler_config()` 通过 `replace_python_config_constant()` 用正则修改 `MediaCrawler/config/*.py` 的常量。问题：
- 并发运行多个 L2 source 时可能冲突
- 修改残留会影响后续手动运行
- 正则替换脆弱（缩进、引号变化即失效）

**方案**：
- 优先：L2 MediaCrawler CLI 参数和环境变量已支持大部分配置（cookies、headless、type），补全缺失的（START_DAY/END_DAY、CDP_HEADLESS、CUSTOM_BROWSER_PATH、USER_DATA_DIR、CRAWLER_MAX_SLEEP_SEC）
- 兜底：如果必须改文件，改为先备份再写入，完成后恢复
- 为 MediaCrawler 增加 JSON 配置文件支持（如 `--config config.json`）

**注意事项**：
- 需要同时修改 `reference/workflow-complex/scripts/MediaCrawler` 中的参数解析
- 增加新 CLI 参数时保持向后兼容

**状态**：[ ] 待开始

---

## 项 5：输出路径逻辑集中管理

**现状**：路径构建函数分散在 `output_overview.py` 和 `run_by_source.py` 中：
- `output_overview.py`: `build_topic_source_dir_name`, `build_topic_summary_file_name`
- `run_by_source.py`: `build_classified_output_dir`, `build_topic_summary_path`, `build_l2_raw_dir`, `build_l2_processed_dir`, `build_l1_seen_urls_file`

**方案**：新建 `scripts/output_paths.py`，集中所有路径构建逻辑。

**注意事项**：
- 确保当前所有调用方统一指向新模块，不遗漏
- 路径模式（如 `{topic}/{source}/`）在模块头部用注释说明

**状态**：[x] 已完成（2026-06-05）

---

## 项 6：并行模式统一

**现状**：
- `run_news_sources_parallel.py`：ThreadPoolExecutor + subprocess，仅限新闻站点（L1），自动跳过 L2
- `run_by_source.py`：串行逐 source 执行，可选 `--continue-on-error`

**方案**：
- 在 `run_by_source.py` 中直接集成线程池并行（`--parallel` 参数，默认串行）
- `run_news_sources_parallel.py` 简化为 `run_by_source.py --parallel` 的别名/薄包装
- 或将并行逻辑提取为 `ParallelRunner` 类，被两个入口共同使用

**注意事项**：
- L2 浏览器自动化任务通常是 IO/CPU 密集，并行度不宜过高（默认 1-2 线程）
- L1 纯 HTTP 任务可适当提高并行度（默认 5 线程）
- 需要对并行中的错误隔离（一个 source 崩溃不影响其他）

**状态**：[x] 已完成（2026-06-05）

---

## 项 7：日志/监控增强

**现状**：所有脚本使用 `print()` 输出，父进程通过 `capture_output=True` 捕获。无结构化日志，无法按级别过滤，无法导出指标。

**方案**：
- 引入 `logging`（标准库）或 `structlog`，统一日志格式
- 日志级别：`ERROR` / `WARNING` / `INFO` / `DEBUG`
- 关键指标打点，便于后续接入监控：
  - `crawler.discovery.count` — 每轮发现的 URL 数量
  - `crawler.parse.success/fail` — 解析成功率
  - `crawler.dedup.before/after` — 去重前后记录数
  - `crawler.semantic.keep/discard` — 语义筛选保留/丢弃数
- 提供 `--log-level` 和 `--log-file` 参数

**状态**：[ ] 待开始

---

## 项 8：错误处理与数据流增强

**现状**：
- `source_result` 字典在各处手动构建/更新，容易遗漏字段
- 错误信息只保存在 `summary.json`，丢失层级信息（哪个 window、哪次 attempt 失败）
- 无重试层级：当前只有顶层 retry，window 级别的失败直接跳过

**方案**：
- 为 Pipeline 定义 `Result` / `Status` 类型（dataclass），替代手撸字典：

```python
@dataclass
class WindowResult:
    label: str
    start: Optional[date]
    end: Optional[date]
    status: WindowStatus
    records_before_dedup: int = 0
    records_after_dedup: int = 0
    errors: list[str] = field(default_factory=list)

@dataclass
class SourceResult:
    source: str
    route: str
    platform: str
    category: str
    output_path: Path
    status: SourceStatus
    windows: list[WindowResult] = field(default_factory=list)
    exit_code: int = 0
    error_chain: list[str] = field(default_factory=list)
```

- `error_chain` 支持跨层级追溯：`window-1/attempt-3: HTTP 503`
- 窗口级别重试（`--window-retry`），当前 window 失败自动重试而非跳过

**状态**：[ ] 待开始

---

## 项 9：Topic-Source 匹配度评估表

**现状**：当前无持久化的来源质量评估。每轮爬完产出 summary.json 记录本轮各 source 的 articleCount，但不跨轮次积累，无法回答"某个 topic 下哪个 source 长期有效率高、值得优先分配资源"。

**方案**：每个 topic 维护一张匹配度评估表，按来源类型使用不同的评估周期和指标。

### 周期规则

| 来源类型 | 评估周期 | 理由 |
|---------|---------|------|
| 自媒体（weibo/douyin/xhs/…） | **天** | 单轮产出大（100-500 条），样本充足，日有效率有统计意义 |
| 新闻站（people/news.cn/farmer/…） | **周** | 日产量低（3-15 条），需累积一周才有足够样本，避免小样本噪音 |

### 数据结构

持久化到 `output/_quality/topics/<topic>/source-fitness.json`：

```json
{
  "topic": "玉米",
  "updatedAt": "2026-05-29T16:30:00",
  "sources": {
    "weibo.com": {
      "sourceType": "self_media",
      "evalWindow": "daily",
      "累计爬取": 1200,
      "累计有效": 89,
      "有效率": 0.074,
      "近3轮有效率": [0.08, 0.06, 0.06],
      "趋势": "declining",
      "平均每轮产出": 80,
      "最新一轮": {
        "date": "2026-05-28",
        "crawled": 80,
        "effective": 5,
        "parseFail": 2,
        "deduped": 15,
        "semanticDiscarded": 58
      }
    },
    "people.com.cn": {
      "sourceType": "news",
      "evalWindow": "weekly",
      "累计爬取": 846,
      "累计有效": 623,
      "有效率": 0.736,
      "近3周有效率": [0.75, 0.72, 0.73],
      "趋势": "stable",
      "平均每周产出": 70.5,
      "最新一周": {
        "weekStart": "2026-05-22",
        "crawled": 52,
        "effective": 38,
        "parseFail": 8,
        "deduped": 3,
        "semanticDiscarded": 3
      }
    }
  }
}
```

### "有效"的定义

通过完整下游链路的记录才算有效：

```
原始爬取
  → 内容提取成功 (parse 通过)
    → 去重后保留
      → 语义筛选 keep=true
        = 有效
```

每轮的 parseFail / deduped / semanticDiscarded 分开记录，便于定位流失在哪一环。

### 数据流

```
run_by_source.py 完成单 source 爬取
  → content_tagging / semantic_filtering 完成
    → update_source_fitness.py 读取本轮产出记录
      → 加载 fitness JSON
        → 按当前时间确定所属周期（今天/本周）
          → 追加/合并到该周期
            → 重算有效率 / 趋势
              → 写回 fitness JSON
```

### 派生指标

| 指标 | 公式 | 用途 |
|------|------|------|
| 有效率 | effective / crawled | 核心匹配度 |
| 信息密度评分 | effectiveRate × (1 − 0.3 × 标准差因子) | 综合评分，惩罚波动大的来源 |
| 趋势 | 近 N 轮有效率的线性回归斜率 | 发现退化 |
| 累计可信度 | min(crawled / threshold, 1.0) | 数据量不足时有效率不可信 |

**信息密度评分说明**：A 来源 5 轮有效率都是 0.7 → score=0.7。B 来源 3 轮 [0.9, 0.3, 0.6] → 标准差大，score 折扣到 0.56。避免单轮运气好就高估。

### 使用场景

1. **自动裁剪 topic 配置**：自媒体来源累计 N 轮后，有效率持续 < 0.1，自动从 topic 的 `--sources` 中排除
2. **资源分配**：总 limit 固定时，按信息密度评分加权分配给各 source
3. **退化告警**：趋势 declining 且当前有效率低于累计有效率 30% 以上的，打出 WARNING
4. **评估新来源**：新 source 跑完初始评估周期后即可给出初步评分

**注意事项**：
- 新闻站单轮样本虽少，但周维度累积后同样适用"有效率"评价，只是决策阈值应比自媒体高（新闻站有效率天然 > 0.5）
- `update_source_fitness.py` 要同时处理日周期和周期，根据 `sourceType` 决定聚合桶
- 如果一周内有多次针对同一 topic+source 的爬取，周维度的 crawled/effective 应该累加
- 评估表只记录结果，不参与调度——调度策略由调用方根据评分自行决定

**状态**：[ ] 待开始

---

## 项 10：来源法律声明合规体系

**现状**：
- `analyze_source_policies.py` 只覆盖了 **robots.txt** 单一维度
- `source_onboarding.py` 接入了 robots 分析，但接入流程不强制检查 ToS/版权/隐私政策
- 完全缺失：网站服务条款、用户协议、版权声明、数据采集禁令、PIPL/GDPR 合规记录
- 无历史来源已存合规档案，无法审计追溯

**目标**：每个信息来源必须有完整的法律声明解析记录，新来源以合规检查为第一前置步骤，杜绝后续开发风险。

### 1. 法律声明覆盖维度

每个来源需要检查以下文档（存在情况因站而异）：

| 文档 | 获取方式 | 关键审查点 |
|------|---------|-----------|
| `robots.txt` | `{scheme}://{source}/robots.txt`（已有） | Disallow 路径、Crawl-delay |
| **服务条款 / Terms of Service** | `{scheme}://{source}/tos` `/terms` `/user-agreement` | 是否明确禁止爬取、禁止自动化工具、禁止数据存储/再分发 |
| **隐私政策 / Privacy Policy** | `{scheme}://{source}/privacy` `/privacy-policy` | 数据收集限制、用户内容权利声明 |
| **版权声明 / Copyright** | `{scheme}://{source}/copyright` 或页脚链接 | 内容是否允许转载、引用规范、商业使用限制 |
| **法律声明 / Legal Notice** | 常见于站底 `法律声明` `免责声明` 链接 | 网站运营主体、适用法律、争议管辖 |
| **API 服务条款**（如适用） | `developer.{source}/terms` | 是否有官方 API、API ToS 是否限制爬取 |

### 2. 操作步骤

#### 第一步：历史来源补齐（一次性）
对 `config/source-config.json` 中所有已注册来源，运行批量合规扫描：

```
scripts/compliance_scanner.py --all-sources --output output/_compliance/registry.json
```

产出每个来源的合规报告 + 总体合规台账。对风险评估为 `high` 或 `blocked` 的来源标红，决定是否继续使用。

#### 第二步：新来源接入强制前置
修改 `source_onboarding.py` 的流程，将合规检查设为不可跳过的前置步骤：

```
用户提供新来源
    │
    ▼
1. 合规扫描（robots + ToS + 版权 + 隐私）
    │
    ├─ risk=blocked → 拒绝接入，输出原因
    ├─ risk=high → 标记人工复核，挂起
    └─ risk=low/medium → 继续
        │
        ▼
2. 技术可行性分析（已有）
    │
    ▼
3. 写入候选配置（已有）
```

#### 第三步：建立合规档案
每个来源的合规记录持久化到 `output/_compliance/sources/{source}/compliance.json`：

```json
{
  "source": "people.com.cn",
  "lastChecked": "2026-05-29",
  "overallRisk": "low",
  "documents": {
    "robotsTxt": {
      "url": "https://people.com.cn/robots.txt",
      "status": 200,
      "exists": true,
      "crawlAllowed": true,
      "disallowPaths": ["/xxx/"],
      "crawlDelay": null,
      "notes": ""
    },
    "termsOfService": {
      "url": "https://www.people.com.cn/tos.html",
      "status": 200,
      "exists": true,
      "summary": "未明确禁止自动化数据采集，但要求注明来源",
      "prohibitsCrawling": false,
      "prohibitsAutomation": false,
      "requiresAttribution": true,
      "restrictsCommercialUse": true,
      "keyClauses": [
        "转载须注明来源人民网",
        "不得用于商业目的"
      ]
    },
    "privacyPolicy": {
      "url": "https://www.people.com.cn/privacy.html",
      "status": 200,
      "exists": true,
      "summary": "标准个人信息保护声明，不涉及公开新闻内容限制"
    },
    "copyrightNotice": {
      "url": "https://www.people.com.cn/copyright.html",
      "status": 200,
      "exists": true,
      "summary": "人民网版权所有，新闻内容转载需授权"
    },
    "legalNotice": {
      "url": "https://www.people.com.cn/legal.html",
      "status": 404,
      "exists": false,
      "summary": ""
    }
  },
  "usagePolicy": {
    "canCrawl": true,
    "canStore": true,
    "canRepublish": false,
    "mustAttribute": true,
    "maxStorageDays": null,
    "jurisdiction": "China",
    "notes": "新闻内容可爬取存储用于内部分析，不得原文再分发"
  },
  "reviewHistory": [
    {"date": "2026-05-29", "action": "initial_scan", "reviewer": "auto"}
  ]
}
```

### 3. 合规报告生成规则

| 条件 | overallRisk |
|------|-------------|
| robots.txt Disallow: / 且非白名单路径 | `blocked` |
| ToS 明确禁止爬取或自动化工具 | `high` |
| 无法获取 robots + ToS 均失败 | `high`（需人工） |
| 可爬取但有转载限制/署名要求 | `medium` |
| 所有文档均允许或未禁止 | `low` |

### 4. 需要新建的文件

| 文件 | 职责 |
|------|------|
| `scripts/compliance_scanner.py` | 合规扫描引擎：fetch + 解析 + 风险评估 |
| `scripts/compliance_report.py` | 合规报告生成与台账管理 |
| `config/compliance_targets.json` | 各来源已知的法律声明页面 URL 模式（ToS/隐私/版权的常见路径） |
| `output/_compliance/registry.json` | 全来源合规台账总表 |

### 5. `compliance_targets.json` 结构

预配置各来源的法律声明页面路径，避免盲扫：

```json
{
  "people.com.cn": {
    "termsOfService": ["https://www.people.com.cn/tos.html", "https://www.people.com.cn/user-agreement.html"],
    "privacyPolicy": ["https://www.people.com.cn/privacy.html"],
    "copyrightNotice": ["https://www.people.com.cn/copyright.html"],
    "legalNotice": ["https://www.people.com.cn/legal.html"]
  },
  "news.cn": {
    "termsOfService": [],
    "privacyPolicy": [],
    "copyrightNotice": [],
    "legalNotice": []
  }
}
```

已知的路径用精确 URL，未知的留空让 scanner 尝试常见路径。

**注意事项**：
- 国内站点的 ToS/法律声明通常放在 `域名/tos.html` `域名/useragreement.html` 或站底链接
- 海外站点（external）需要额外检查 GDPR 合规声明
- 合规扫描不应成为爬取的前置阻塞——它产生的是决策依据，而非执行门禁。建议流程是"先扫描后决策，但扫描不过不阻断技术接入测试"
- 合规档案后续可对接项 9 的评估表，作为"该 source 是否值得长期投入"的一个输入维度
- 现有 `analyze_source_policies.py` 的 robots 分析逻辑直接复用，不必重写

**状态**：[x] 已完成（2026-06-03）

---

## 项 11：爬取质量评估预研

**目标**：建立爬取质量评估体系，为后续产品化方案输出算法原型。

### 评估维度

| 维度 | 指标 | 数据来源 |
|------|------|---------|
| **内容完整度** | 正文提取率、图片缺失率 | crawl output vs 页面原始结构对比 |
| **时效性** | 爬取延迟（发布到抓取的时间差） | article.publishedDate vs crawledAt |
| **去重准确率** | 误杀率（不同文章被判定为重复）、漏杀率 | 人工标注样本 + 随机抽样 |
| **语义相关性** | 爬取内容与 query/topic 的主题匹配度 | semantic_filtering 结果 |
| **源站友好度** | 请求失败率、被 ban 频率、响应时间 | 爬取日志 + HTTP 状态码分布 |
| **ROI** | 有效文章数 / 请求数 | 产出 vs 资源消耗统计 |

### 预研输出

- 各维度的可计算指标定义（公式 + 阈值建议）
- 抽样评估脚本（自动标注小样本 + 人工校验入口）
- 质量评分聚合模型（加权综合评分 vs 多维度雷达图）
- 产品方案所需的数据埋点清单

**注意事项**：
- 预研阶段只出算法和思路，不做产品级 UI 或看板
- 指标定义需要可计算、可复现，避免主观评分
- 与项 9（Topic-Source 匹配度评估表）对接，质量评分可作为匹配度的输入因子

**状态**：[ ] 待开始

---

## 项 12：Agent 准入/降级/剔除策略

**目标**：建立爬虫实例（Agent）的自动化生命周期管理机制。

### 准入策略

- **新 Agent 观察期**：新上线来源先跑 N 轮观察，达标后进入正式池
- **最低存活条件**：连续 N 轮有效率 > 阈值，parse 成功率 > 阈值
- **自动准入**：满足条件后自动标记为 active，纳入调度

### 降级策略

- **效率衰减检测**：有效率连续下滑超过 N 轮 → 降级为 low_priority
- **源站惩罚响应**：HTTP 429/503 频率突增 → 降级并降低并发/增加延迟
- **内容枯竭**：连续 N 轮无新内容（去重后为 0）→ 降级为 backfill_only
- **降级通知**：降级事件写入日志，可选通知

### 剔除策略

- **硬剔除条件**：
  - 源站 robots.txt 改为 Disallow（需合规扫描联动）
  - 连续 N 个评估周期有效率为 0
  - 源站结构变更导致 parse 成功率持续 < 阈值
- **软剔除**：标记为 deprecated，保留数据但不再调度，人工确认后归档
- **自动恢复**：被剔除的来源如果在后续扫描中发现恢复迹象（如结构回滚），自动重新进入观察期

### 依赖关系

- 依赖项 11（质量评估预研）的输出作为判定依据
- 与项 9（匹配度评估表）共享数据管道
- 与合规体系（项 10）联动检查 robots.txt 变更

**注意事项**：
- 准入/降级/剔除的策略参数（阈值、轮数、窗口期）先在配置中硬编码，后续可视需要做成动态可调
- 初次实现聚焦 L1 新闻来源，L2 自媒体来源的评估周期和指标可能不同

**状态**：[ ] 待开始

---

## 项 13：L1 后处理链路补齐

**现状**：L2 自媒体来源拥有完整的后处理链路（去重 → 作物标签 → 相关度过滤 → 排除关键词 → 语义筛选 → 归一化），而 L1 新闻类来源（people / news_cn / farmer / sohu / 通用 site_search）在爬取成功后仅做计数统计，没有内容质量筛选和语义过滤。

### 补齐内容

为 L1 来源接入与 L2 类似的后处理链路：

| 环节 | L2 现状 | L1 目标 |
|------|---------|---------|
| **去重** | `dedup_l2_content_only` | 复用已有 `dedup_json_records_in_file` 或现有计数逻辑 |
| **作物标签标注** | `apply_crop_tags_to_l2_output` | 新增 `apply_crop_tags_to_l1_output` 或统一接口 |
| **作物相关度过滤** | `apply_crop_relevance_filter` | 可选，按 source-config 控制 |
| **排除关键词过滤** | `apply_exclude_keyword_filter` | 可选，按 source-config 控制 |
| **语义筛选** | `apply_semantic_filter_to_l2_output` | 接入同一 `apply_semantic_filter_to_output_dir` |
| **归一化** | `normalize_l2_output_to_article_dirs` | L1 输出结构已符合，无需额外归一化 |
| **效统计** | `count_l1_dedup_content_records` | 改用 after-filter 计数 |

### 收益

- 新闻类内容也能享受主题相关性过滤，减少噪音
- 统一的语义筛选入口，后续项 11（质量评估）可直接复用
- source-config 中的 `self_media_tags` / `self_media_exclude_keywords` 等参数可扩展到新闻来源

**注意事项**：
- L1 现有输出已经是 article.json + article.md + images.txt 结构，不需要 normalize_l2_output_to_article_dirs
- 语义筛选开启后需要处理 "被筛掉的文章是否保留在 JSON 中" 的策略（当前 L2 是保留全部、标记 keep 字段）
- 建议在 `run_by_source.py` 的 `_execute_one_source` 中统一后处理入口，按 route 分流参数

**状态**：[ ] 待开始

---

## 优先级建议

| 优先级 | 项 | 理由 |
|--------|-----|------|
| **P0** | **项 10：法律声明合规** | ✅ 已完成 |
| P0 | 项 1：模块拆分 | ✅ 已完成 |
| P1 | 项 2：爬虫基类 | ✅ 已完成 |
| P1 | 项 6：并行模式统一 | ✅ 已完成 |
| P2 | 项 5：路径集中 | ✅ 已完成 |
| **P2** | **项 13：L1 后处理链路补齐** | **当前未完成中优先级最高，补齐新闻类内容质量筛选** |
| P2 | 项 3：配置类型化 | 长期维护收益大，但需要 pydantic 依赖决策 |
| P3 | 项 8：错误处理增强 | 影响面大，需要与模块拆分配合 |
| P3 | 项 4：消除写源文件 | 依赖项 1 和 MediaCrawler 侧改动 |
| P4 | 项 7：日志/监控 | 不阻塞功能开发，可后续迭代 |
| P4 | 项 11：爬取质量评估预研 | 算法出思路，产品后续对方案 |
| P4 | 项 12：Agent 准入/降级/剔除策略 | 来源/爬虫的自动化准入、降级与剔除机制 |
