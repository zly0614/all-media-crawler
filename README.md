# All Media Crawler

## 搜狐入口说明

- `sohu.com` 现在走单独入口 `sohu`
- 统一入口会调用 [`sohu_crawler.py`](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/scripts/sohu_crawler.py)
- 原因是搜狐搜索结果依赖浏览器态渲染，不再归入通用 `public_sites / L1`
- 输出目录会落到 `output/<topic>/sohu/sohu.com/`

## 多主题批量运行

- 可以使用 [`run_multi_topics.py`](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/scripts/run_multi_topics.py) 顺序跑多个主题
- 示例：
  - `python scripts/run_multi_topics.py --params-file config/run_by_source.params.json --topics "小麦,玉米,大豆"`
  - `python scripts/run_multi_topics.py --params-file config/run_by_source.params.json --topics-file config/topics.txt`

## 抓取策略选择

当前工程里的来源，优先按下面这条原则处理：

- 如果通用脚本能稳定覆盖，就优先使用通用脚本
- 只有当通用脚本明显不稳定、拿不到正文链接、或站点本身有专用搜索接口时，才拆成单独脚本

可以把它理解成两类：

- 通用脚本
  - 文件：[`reference/workflow-simple/scripts/site_search_crawler.py`](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/reference/workflow-simple/scripts/site_search_crawler.py)
  - 对应分类：通常是 `public_sites`
  - 核心思路：先打开站内搜索页，再从搜索页里提取文章链接，再抓正文
  - 适合：搜索结果页能直接暴露文章链接，或者只需要很轻量的站点特例就能兼容的来源
  - 优点：统一、便宜、接入快、维护成本低
  - 缺点：依赖搜索页结构；如果搜索结果靠前端异步接口或专有分页规则，通用脚本很容易失效

- 单独脚本
  - 文件示例：
    - [`scripts/people_crawler.py`](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/scripts/people_crawler.py)
    - [`scripts/news_cn_crawler.py`](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/scripts/news_cn_crawler.py)
    - [`scripts/paper_people_crawler.py`](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/scripts/paper_people_crawler.py)
    - [`scripts/farmer_crawler.py`](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/scripts/farmer_crawler.py)
  - 对应分类：单独分类，如 `people`、`news_cn`、`paper_people`、`farmer`
  - 核心思路：不依赖通用搜索页 HTML，直接走该站自己的搜索接口、专有分页规则或专门正文结构
  - 适合：站点有明确专用接口、搜索页只是前端壳页、或正文结构和普通站点差异很大的来源
  - 优点：更稳、更贴近站点真实结构，分页和字段通常更准确
  - 缺点：开发成本更高，一个站点往往要维护一份专用逻辑

### 两者的核心区别

- 通用脚本的“发现链接”入口是搜索结果页 HTML
- 单独脚本的“发现链接”入口通常是站点自己的搜索接口或专用数据结构

- 通用脚本的正文抽取尽量通吃
- 单独脚本的正文抽取更贴站点本身结构

- 通用脚本更强调复用
- 单独脚本更强调稳定性

### 什么时候优先留在通用脚本

满足下面条件时，优先继续留在 `public_sites`：

- 搜索页里能直接拿到文章链接
- 即使有轻微站点差异，也能在通用脚本里用少量站点特例解决
- 不需要单独登录态、单独 cookie、单独搜索协议
- 正文页结构和普通资讯站差异不大

当前这类来源包括：

- `cctv.com`
- `chinanews.com.cn`
- `sohu.com`

### 什么时候拆成单独脚本

满足下面任一情况时，才建议拆成单独脚本：

- 通用脚本拿不到正文链接
- 搜索页只是前端壳页，真实结果来自专用接口
- 分页规则、请求头、cookie 或会话要求明显不同
- 正文抽取规则和普通资讯站差异很大
- 用通用脚本硬兼容，会让整体复杂度明显上升

当前已经拆成单独脚本的来源包括：

- `people.com.cn`
  - 直接走人民网自己的搜索与详情接口
- `paper.people.com.cn`
  - 按报纸版面与日期遍历，不适合通用站内搜索
- `news.cn`
  - 直接走新华网自己的搜索接口与专用正文规则
- `farmer.com.cn`
  - 搜索页可访问，但结果依赖站点自己的搜索接口，最终改为专用脚本

### 推荐判断顺序

新增来源时，建议按这个顺序判断：

1. 先做一次通用 L1 测试
2. 如果通用脚本能稳定拿到正文链接和正文内容，就继续留在 `public_sites`
3. 如果通用脚本只能拿到空结果、导航页、壳页，或需要大量站点专属兼容，就拆成单独脚本
4. 如果来源本身是平台型内容源，再考虑归到 `self_media`

## 快速开始

最常用的是统一入口：

```bash
conda run -n test python scripts/run_by_source.py --params-file config/run_by_source.params.example.json
```

只看路由，不实际执行：

```bash
conda run -n test python scripts/run_by_source.py --params-file config/run_by_source.params.example.json --dry-run
```

临时覆盖参数文件里的某个值：

```bash
conda run -n test python scripts/run_by_source.py --params-file config/run_by_source.params.example.json --topic 覆盖测试 --dry-run
```

如果你不用参数文件，也可以直接传命令行参数：

```bash
conda run -n test python scripts/run_by_source.py --query 人工智能 --topic 人工智能 --sources people.com.cn,news.cn,weibo.com --output-root output --continue-on-error
```

运行前最常改的文件：

- [run_by_source.params.example.json](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/config/run_by_source.params.example.json)
  - 统一入口默认参数
- [source-config.example.json](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/config/source-config.example.json)
  - 来源级路由、L2 平台、cookie 登录方式
- [cookies](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/config/cookies)
  - L2 cookie 默认目录，例如 `config/cookies/weibo.com.txt`

## 概览

这是一个统一媒体抓取技能，内部包含四类来源脚本：

- `people`：`scripts/people_crawler.py`
  - 人民网专用脚本
  - 固定走 `http://search.people.cn`，按关键词分页抓取
- `public_sites`：`reference/workflow-simple/scripts/site_search_crawler.py`
  - 原 L1 脚本
  - 适合传统新闻站、资讯站、站内搜索抓取、URL 直抓
- `paper_people`：`scripts/paper_people_crawler.py`
  - 人民日报版面专用脚本
  - 适合按日期抓取 `paper.people.com.cn` 版面内容
- `self_media`：`reference/workflow-complex/scripts/MediaCrawler/main.py`
  - 原 L2 脚本
  - 适合微博、小红书、抖音、快手、B 站、贴吧、知乎等平台型来源

统一入口脚本是：

- `scripts/run_by_source.py`

推荐优先通过这个脚本调度，而不是分别进入 L1/L2 目录手工执行。

## 舆情爬取整体数据流

先回答一个容易混淆的问题：

- 不是“所有来源先全部爬完，最后再统一筛选一次”。
- 当前实际流程是“按来源、按时间窗依次执行”；其中 `self_media / L2` 会在每一轮抓取成功后，立刻对该来源输出目录做去重和过滤，然后再标准化落盘。
- `public_sites / people / news_cn / sohu / paper_people / farmer` 这类 L1/专用入口，目前主要是抓取后直接汇总和落盘，还没有接入与 `self_media` 完全相同的这一整套语义筛选链。

可以把主流程理解成下面这张图：

```mermaid
flowchart TD
    A[输入参数<br/>query topic sources 时间窗 source-config] --> B[run_by_source.py 统一调度]
    B --> C{按 source 路由}

    C -->|people| D1[people_crawler.py]
    C -->|paper_people| D2[paper_people_crawler.py]
    C -->|news_cn / sohu / farmer| D3[专用站点脚本]
    C -->|public_sites L1| D4[site_search_crawler.py]
    C -->|self_media L2| D5[MediaCrawler main.py]

    D1 --> E1[来源目录原始结果/概览写入]
    D2 --> E1
    D3 --> E1
    D4 --> E1

    D5 --> F1[content 去重]
    F1 --> F2[crop_tags 标注]
    F2 --> F3[可选排除词过滤]
    F3 --> F4[可选 self_media tags 过滤]
    F4 --> F5[可选 semantic filter 语义过滤]
    F5 --> F6[标准化为 article 目录结构]

    E1 --> G[write_source_summary]
    F6 --> G
    G --> H[topic-summary.json]
```

### 分步说明

1. 入口层
   `scripts/run_by_source.py` 负责读取 `--query`、`--topic`、`--sources`、时间窗参数、`source-config` 和 `params-file`，并把每个来源路由到对应抓取脚本。

2. 抓取层
   不同来源走不同入口：
   - `people.com.cn` 走 `scripts/people_crawler.py`
   - `paper.people.com.cn` 走 `scripts/paper_people_crawler.py`
   - `news.cn`、`sohu.com`、`farmer.com.cn` 走各自专用脚本
   - 普通公开站点走 `reference/workflow-simple/scripts/site_search_crawler.py`
   - 微博、知乎、小红书、抖音等平台型来源走 `reference/workflow-complex/scripts/MediaCrawler/main.py`

3. L2 后处理层
   `self_media` 不是抓完所有来源再统一筛，而是在单个来源单次运行成功后，按下面顺序立即处理：
   - `dedup_l2_content_only`：先对 content 去重
   - `apply_crop_tags_to_l2_output`：打农业相关标签
   - `apply_exclude_keyword_filter_to_l2_output`：按排除词过滤
   - `apply_self_media_tag_filter_to_l2_output`：按自媒体标签过滤
   - `apply_semantic_filter_to_l2_output`：调用语义模型做最终相关性筛选
   - `normalize_l2_output_to_article_dirs`：把保留下来的内容整理成 `article.json`、`article.md`、`comments.json`

4. 汇总层
   每个来源处理结束后都会写 `summary.json`，整个主题跑完后再写 `topic-summary.json`。所以汇总是“来源级实时更新 + 主题级最终汇总”，不是最后一步才统一生成全部结果。

### 和你这次问题直接相关的结论

- 你看到的微博垃圾内容之所以会出现在输出里，说明它已经通过了 `self_media/L2` 的抓取阶段，并且在该来源当轮的过滤链里没有被挡住。
- 它不是因为“先统一爬完、最后还没来得及筛”才出现的。
- 也就是说，问题重点不在调度顺序，而在 `L2` 后处理里的过滤规则太松，尤其是语义筛选 prompt 和阈值设置。

## 自媒体舆情链路图

下面这张图单独展开 `self_media / L2` 的执行链路，重点回答“从 cookie 获取开始，到最终落盘，中间经过了哪些阶段”。

```mermaid
flowchart TD
    A["外部登录态输入<br/>--l2-cookie / --l2-cookie-file / --l2-cookie-env<br/>或 config/cookies/&lt;source&gt;.txt"] --> B["run_by_source.py<br/>读取 source-config 并路由到 L2"]
    B --> C["build_l2_command()<br/>组装 platform / keywords / cookies / headless / cdp / limit"]
    C --> D["MediaCrawler main.py"]

    D --> E["启动浏览器上下文<br/>标准模式或 CDP 模式"]
    E --> F["平台 Client 初始化<br/>以小红书/微博/抖音等平台适配器为核心"]
    F --> G["登录态检查 pong()"]
    G -->|未登录| H["cookie 注入浏览器会话<br/>并同步 cookies 到 API client"]
    G -->|已登录| I["直接进入搜索"]
    H --> I

    I --> J["按关键词搜索<br/>可选时间窗回填后变成 window_query"]
    J --> K["分页拉取搜索结果"]
    K --> L["过滤 rec_query / hot_query 等非正文结果"]
    L --> M["逐条拉取 note/detail"]
    M --> N["按需抓取 comments"]
    N --> O["原始平台数据落盘<br/>xhs/jsonl/search_contents_*.jsonl<br/>xhs/jsonl/search_comments_*.jsonl"]

    O --> P["dedup_l2_content_only<br/>内容去重"]
    P --> Q["apply_crop_tags_to_l2_output<br/>作物标签标注"]
    Q --> R["apply_crop_relevance_filter_to_l2_output<br/>农业地物/田间相关性过滤"]
    R --> S["apply_exclude_keyword_filter_to_l2_output<br/>排除词过滤"]
    S --> T["apply_self_media_tag_filter_to_l2_output<br/>自媒体标签过滤"]
    T --> U["apply_semantic_filter_to_l2_output<br/>语义筛选"]
    U --> V["normalize_l2_output_to_article_dirs<br/>转成 article.json / article.md / comments.json / images.txt"]
    V --> W["write_source_summary / topic-summary.json<br/>来源级与主题级汇总"]
```

### 链路说明

1. `run_by_source.py` 是统一入口，先决定来源是否走 `self_media / L2`。
2. 登录态优先级是：命令行外部输入 > `source-config` > `config/cookies/<source>.txt`。
3. `MediaCrawler` 不是单纯抓 HTML，而是“浏览器会话 + 平台接口”混合抓取。
4. 原始结果先以平台结构化数据落盘，后面再经过去重、标签、相关性、语义过滤。
5. 最终只有通过后处理链的内容，才会被标准化成统一的 `article` 目录结构。

### 自媒体内部搜索参数

下面这张表统计的是 `self_media / L2 / MediaCrawler` 这一层真正参与“搜索”的参数，分为：
- 通用抓取参数：命令行就能传，适用于多个平台
- 微博内部搜索参数：微博搜索接口和微博配置里实际使用的参数
- 抖音内部搜索参数：抖音搜索接口和抖音配置里实际使用的参数

#### 1. 通用抓取参数

| 参数名 | 层级 | 位置 | 含义 | 当前是否已由大项目外层透传 |
| --- | --- | --- | --- | --- |
| `platform` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 选择平台，常见值有 `wb`、`dy`、`xhs`、`zhihu`、`ks`、`bili`、`tieba` | 是 |
| `lt` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 登录方式，可选 `qrcode`、`phone`、`cookie` | 是 |
| `type` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 抓取模式，可选 `search`、`detail`、`creator` | 是 |
| `start` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 搜索起始页码 | 目前未单独透传，走内部默认值 |
| `keywords` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 搜索关键词，多个关键词用逗号分隔 | 是 |
| `get_comment` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 是否抓取一级评论 | 目前未单独透传 |
| `get_sub_comment` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 是否抓取二级评论 | 目前未单独透传 |
| `headless` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 是否启用无头浏览器 | 是 |
| `cookies` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 直接传入 cookie 登录态 | 是 |
| `specified_id` | 通用 | `MediaCrawler/cmd_arg/arg.py` | `detail` 模式下指定内容 ID 或 URL | 否 |
| `creator_id` | 通用 | `MediaCrawler/cmd_arg/arg.py` | `creator` 模式下指定创作者 ID 或 URL | 否 |
| `max_comments_count_singlenotes` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 每条内容最多抓取多少一级评论 | 是 |
| `max_notes_count` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 最多抓取多少条内容 | 是 |
| `max_concurrency_num` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 最大并发抓取数 | 目前未单独透传 |
| `save_data_path` | 通用 | `MediaCrawler/cmd_arg/arg.py` | L2 原始输出目录 | 是 |
| `enable_ip_proxy` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 是否启用代理池 | 目前未单独透传 |
| `enable_cdp_mode` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 是否启用 CDP 浏览器接管模式 | 是 |
| `ip_proxy_pool_count` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 代理池大小 | 目前未单独透传 |
| `ip_proxy_provider_name` | 通用 | `MediaCrawler/cmd_arg/arg.py` | 代理服务提供方 | 目前未单独透传 |

#### 2. 微博内部搜索参数

| 参数名 | 层级 | 位置 | 含义 | 默认/可选值 | 当前是否已由大项目外层透传 |
| --- | --- | --- | --- | --- | --- |
| `keyword` | 搜索请求 | `media_platform/weibo/client.py` | 本次搜索的关键词 | 来自 `keywords` | 是 |
| `page` | 搜索请求 | `media_platform/weibo/client.py` | 当前搜索页码 | 从 `start` 开始递增 | 间接受 `start` 控制 |
| `search_type` | 搜索请求 | `media_platform/weibo/client.py` | 微博搜索类型 | 见下方 `WEIBO_SEARCH_TYPE` | 否 |
| `WEIBO_SEARCH_TYPE` | 平台配置 | `config/weibo_config.py` | 控制微博搜索是综合、实时、热门还是视频 | `default` / `real_time` / `popular` / `video` | 否 |
| `START_PAGE` | 通用配置 | `cmd_arg/arg.py` | 搜索起始页 | 整数 | 目前未单独透传 |
| `CRAWLER_MAX_NOTES_COUNT` | 通用配置 | `cmd_arg/arg.py` | 微博最多抓多少条内容 | 整数 | 是 |
| `ENABLE_WEIBO_FULL_TEXT` | 平台配置 | `config/weibo_config.py` | 是否对搜索结果再补抓全文 | `True` / `False` | 否 |
| `containerid` | 搜索请求 | `media_platform/weibo/client.py` | 微博移动端搜索容器 ID，实际由 `search_type + keyword` 拼成 | `100103type=<type>&q=<keyword>` | 内部自动生成 |
| `page_type` | 搜索请求 | `media_platform/weibo/client.py` | 搜索页类型 | 固定 `searchall` | 内部固定 |

微博 `search_type` 枚举值：

| 配置值 | 实际枚举 | 含义 |
| --- | --- | --- |
| `default` | `SearchType.DEFAULT = "1"` | 综合 |
| `real_time` | `SearchType.REAL_TIME = "61"` | 实时 |
| `popular` | `SearchType.POPULAR = "60"` | 热门 |
| `video` | `SearchType.VIDEO = "64"` | 视频 |

#### 3. 抖音内部搜索参数

| 参数名 | 层级 | 位置 | 含义 | 默认/可选值 | 当前是否已由大项目外层透传 |
| --- | --- | --- | --- | --- | --- |
| `keyword` | 搜索请求 | `media_platform/douyin/client.py` | 本次搜索的关键词 | 来自 `keywords` | 是 |
| `offset` | 搜索请求 | `media_platform/douyin/client.py` | 搜索结果偏移量，不是页码 | 按页递增计算 | 内部自动生成 |
| `search_channel` | 搜索请求 | `media_platform/douyin/client.py` | 搜索频道 | `GENERAL` / `VIDEO` / `USER` / `LIVE` | 否 |
| `sort_type` | 搜索请求 | `media_platform/douyin/client.py` | 搜索排序方式 | `GENERAL` / `MOST_LIKE` / `LATEST` | 否 |
| `publish_time` | 搜索请求 | `media_platform/douyin/client.py` | 发布时间筛选 | `UNLIMITED` / `ONE_DAY` / `ONE_WEEK` / `SIX_MONTH` | 部分，当前主要走内部配置 |
| `search_id` | 搜索请求 | `media_platform/douyin/client.py` | 搜索会话 ID，用于分页续查 | 首次为空，后续取上一页 `extra.logid` | 内部自动生成 |
| `PUBLISH_TIME_TYPE` | 平台配置 | `config/dy_config.py` | 控制抖音搜索时间范围 | `0` / `1` / `7` / `180` | 否 |
| `count` | 搜索请求 | `media_platform/douyin/client.py` | 单次请求返回条数 | 当前固定 `15` | 否 |
| `enable_history` | 搜索请求 | `media_platform/douyin/client.py` | 是否带搜索历史上下文 | 当前固定 `1` | 否 |
| `search_source` | 搜索请求 | `media_platform/douyin/client.py` | 搜索来源标识 | 当前固定 `tab_search` | 否 |
| `query_correct_type` | 搜索请求 | `media_platform/douyin/client.py` | 是否开启查询纠错 | 当前固定 `1` | 否 |
| `is_filter_search` | 搜索请求 | `media_platform/douyin/client.py` | 是否启用筛选模式 | 默认 `0`，启用排序/时间筛选时为 `1` | 内部自动生成 |
| `need_filter_settings` | 搜索请求 | `media_platform/douyin/client.py` | 是否要求返回筛选配置 | 当前固定 `1` | 否 |
| `list_type` | 搜索请求 | `media_platform/douyin/client.py` | 结果列表类型 | 当前固定 `multi` | 否 |
| `filter_selected` | 搜索请求 | `media_platform/douyin/client.py` | 当启用时间/排序筛选时传入的筛选 JSON | 由 `sort_type + publish_time` 生成 | 内部自动生成 |
| `a_bogus` | 搜索请求 | `media_platform/douyin/client.py` | 抖音前端签名参数 | 浏览器环境实时生成 | 否 |
| `msToken` | 搜索请求 | `media_platform/douyin/client.py` | 从浏览器 `localStorage` 提取的前端态 | 浏览器会话提供 | 否 |

抖音枚举值：

| 参数 | 可选值 | 含义 |
| --- | --- | --- |
| `search_channel` | `GENERAL` | 综合搜索 |
| `search_channel` | `VIDEO` | 视频搜索 |
| `search_channel` | `USER` | 用户搜索 |
| `search_channel` | `LIVE` | 直播搜索 |
| `sort_type` | `GENERAL` | 综合排序 |
| `sort_type` | `MOST_LIKE` | 最多点赞 |
| `sort_type` | `LATEST` | 最新发布 |
| `publish_time` | `UNLIMITED` | 不限时间 |
| `publish_time` | `ONE_DAY` | 近一天 |
| `publish_time` | `ONE_WEEK` | 近一周 |
| `publish_time` | `SIX_MONTH` | 近半年 |

#### 4. 现阶段结论

- 大项目外层现在已经比较稳定透传的是：`platform`、`lt`、`type`、`keywords`、`headless`、`cookies`、`max_notes_count`、`max_comments_count_singlenotes`、`enable_cdp_mode`、`save_data_path`。
- 微博真正影响搜索结果分布、但目前还没有外提到 `source-config.json` 的关键参数是：`WEIBO_SEARCH_TYPE`、`ENABLE_WEIBO_FULL_TEXT`。
- 抖音真正影响搜索结果分布、但目前还没有外提到 `source-config.json` 的关键参数是：`search_channel`、`sort_type`、`publish_time`、`count`。
- 如果后续要提升“不同主题下自媒体结果的可控性”，优先建议把上面这些平台内部搜索参数外提到来源配置层。

## 目录结构

- `README.md`
  - 当前总说明文档
- `SKILL.md`
  - 面向 agent 的主技能说明
- `scripts/run_by_source.py`
  - 顶层调度脚本
- `reference/workflow-simple/`
  - `public_sites` 使用的原 L1 工作流
- `reference/workflow-complex/`
  - `self_media` 使用的原 L2 工作流
- `scripts/people_crawler.py`
  - `people` 使用的人民网专用脚本
- `scripts/paper_people_crawler.py`
  - `paper_people` 使用的人民日报专用脚本
- `output/`
  - 统一输出目录

## 输出约定

无论是 L1 还是 L2，输出目录都支持通过 `--output-root` 传入。

如果不传，默认输出到“当前执行路径”。

推荐统一传：

```text
--output-root output
```

L2 需要 cookie 登录的来源，默认统一放到：

```text
config/cookies/<source>.txt
```

例如：

```text
config/cookies/weibo.com.txt
```

统一入口也支持参数文件：

```text
--params-file config/run_by_source.params.example.json
```

规则是：

- 参数文件提供默认值
- 命令行同名参数优先覆盖参数文件

来源级路由、平台和 cookie 登录方式建议放在：

```text
config/source-config.example.json
```

现在顶层调度脚本会按“主题 -> 来源分类 -> 具体来源”组织目录：

```text
output/
  <topic>/
    people/
      people.com.cn/
    paper_people/
      paper.people.com.cn/
    public_sites/
      news.cn/
      cctv.com/
      chinanews.com.cn/
    self_media/
      weibo.com/
      zhihu.com/
```

更完整的输出结构如下：

```text
output/
  <topic>/
    people/
      people.com.cn/
        summary.json                              # 该来源的统计摘要，目前只统计 articleCount
        2026-04-01-<topic>-site-search-urls.txt   # 该来源的总览 URL 清单
        2026-04-01-<topic>.json                   # 该来源的总览 JSON
        <article_dir_1>/
          article.json                            # 单篇结构化结果
          article.md                              # 单篇 Markdown
          images.txt                              # 单篇图片链接
        <article_dir_2>/
          article.json
          article.md
          images.txt
    paper_people/
      paper.people.com.cn/
        summary.json
        2026-04-01-<topic>-site-search-urls.txt
        2026-04-01-<topic>.json
        <article_dir>/...
    public_sites/
      cctv.com/
        summary.json
        2026-04-01-<topic>-site-search-urls.txt
        2026-04-01-<topic>.json
        <article_dir>/...
      chinanews.com.cn/
        ...
    self_media/
      weibo.com/
        summary.json
        2026-04-01-<topic>-site-search-urls.txt
        2026-04-01-<topic>.json
        <article_dir>/...
    _state/
      public_sites/
        cctv.com/
          ALL_TIME-seen-urls.txt                  # L1 增量状态文件
      people/
        people.com.cn/
          ALL_TIME-seen-urls.txt
```

可以把它理解成三层：

- `output/<topic>/<category>/<source>/`
  - 某个主题下某一类来源中的某个具体来源目录
- `summary.json`、`*-site-search-urls.txt` 和 `*.json`
  - 该来源目录下的“总览文件”
  - `summary.json` 目前记录该主题下该来源的文章总数 `articleCount`
  - 后续增量抓取会先读取 `*-site-search-urls.txt` 和 `*.json` 做去重和追加
- `<article_dir>/article.json|article.md|images.txt`
  - 单篇文章落盘结果

说明：

- `category` 这一层由 `source-config.json` 中的 `category` 或默认路由规则决定。
- `source` 这一层就是具体来源标识，例如 `people.com.cn`、`cctv.com`、`weibo.com`。
- 各来源在增量模式下，不是只看单篇目录，而是会优先读取来源目录下已有的总览文件再继续补抓。

当前默认分类规则：

- `people`
  - `people.com.cn`
- `paper_people`
  - `paper.people.com.cn`
- `public_sites`
  - 默认所有使用原 L1 脚本抓取的公开资讯站
- `self_media`
  - 默认所有使用原 L2 脚本抓取的平台型来源

## `public_sites`、`self_media`、单独入口的策略区别

可以先按下面这个思路理解：

- `public_sites`
  - 面向公开资讯网站、传统新闻站、政务/媒体站点
  - 核心策略是“站内搜索页发现链接 -> 进入正文页抽取正文和图片”
  - 主要依赖通用 L1 脚本 [site_search_crawler.py](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/reference/workflow-simple/scripts/site_search_crawler.py)
  - 适合搜索结果页和正文页相对稳定、可以通过 HTML 或页面内嵌数据提取文章链接的来源
  - 去重主要基于来源目录下已有总览文件、`seen-urls` 状态文件、标题去重
  - 一般不依赖登录态，或者只需要较轻量的页面兼容

- `self_media`
  - 面向微博、小红书、抖音、知乎、贴吧、B 站这类平台型来源
  - 核心策略不是“通用网页搜索”，而是调用平台适配抓取逻辑
  - 主要依赖原 L2 工作流 [MediaCrawler/main.py](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/reference/workflow-complex/scripts/MediaCrawler/main.py)
  - 更强调平台登录态、cookie、平台搜索接口和平台内容结构适配
  - 默认会优先读取 `config/cookies/<source>.txt` 这类 cookie 配置
  - 适合平台页面强依赖登录、内容卡片结构复杂、普通站内搜索方式不稳定的来源

- 单独入口
  - 面向“通用 L1/L2 都不够稳”的特殊来源
  - 这类来源通常有专门搜索入口、专门分页规则、专门正文结构，或者需要按日期/版面遍历
  - 当前已经拆出来的单独入口包括：
  - `people.com.cn`
    - 固定走 `search.people.cn`
    - 有独立分页逻辑和人民网正文提取规则
  - `paper.people.com.cn`
    - 不走关键词搜索页，而是按日期遍历版面 -> 文章
  - `news.cn`
    - 使用独立的 `news_cn_crawler.py`
    - 搜索页不是普通 HTML 结果列表，而是走 `so.news.cn/getNews`
    - 需要专门的请求头、cookie 和正文页提取规则
  - 单独入口的判断标准通常是：
    - 原 L1 探测抓不到
    - 搜索页结构明显特殊
    - 需要 cookie / 反爬策略 / 日期版面逻辑
    - 正文页提取规则与通用站点差异很大

一个简化判断方式：

- 公开资讯站，站内搜索页能稳定拿到文章链接
  - 优先归 `public_sites`
- 平台型内容源，需要登录态、cookie、平台适配
  - 归 `self_media`
- 通用 L1 不稳定，或者来源本身有专门抓取路径
  - 拆成单独入口

后续新增来源时，建议按下面顺序处理：

1. 先做一次原 L1 脚本测试。
2. 如果原 L1 脚本可稳定抓取，归入 `public_sites`。
3. 如果来源有明显反爬、需要单独策略，就为它单独建脚本并单独建分类。
4. 如果来源本身属于原 L2 平台型来源，归入 `self_media`。

显式传目录的好处是：

- 结果集中，便于查看
- 主题下可以直接按来源分类浏览
- L1/L2 去重和后处理更统一
- 增量状态文件更容易管理

## 支持的来源

下面按“当前已接入”和“需要后续接入”区分说明。文档只把已经在代码里有路由或专门逻辑的来源标为“已接入”，避免文档与代码不一致。

### 当前已接入

| 类型 | 来源 | 标识 | 入口 | 说明 |
|---|---|---|---|---|
| 公开资讯网站 | 人民网 | `people.com.cn` | `people` | 独立专用脚本，固定走 `search.people.cn` 搜索页分页抓取 |
| 公开资讯网站 | 人民日报版面 | `paper.people.com.cn` | `paper_people` | 独立专用脚本，按日期抓 `paper.people.com.cn` 版面 |
| 公开资讯网站 | 新华网 | `news.cn` | `news_cn` | 独立专用脚本，走 `so.news.cn/getNews` 搜索接口并按新华网页面规则抓取 |
| 公开资讯网站 | 央视网 | `cctv.com` | `public_sites` | 通过 `search.cctv.com` 搜索页抓取 |
| 公开资讯网站 | 中国新闻网 | `chinanews.com.cn` | `public_sites` | 通过 `sou.chinanews.com` 搜索页抓取 |
| 自媒体内容源 | 搜狐网 | `sohu.com` | `public_sites` | 通过 `search.sohu.com` 搜索页抓取 |
| 自媒体内容源 | 微博 | `weibo.com` | `self_media` | 通过 MediaCrawler 平台适配抓取 |
| 自媒体内容源 | 抖音 | `douyin.com` / `douyin` | `self_media` | 通过 MediaCrawler 平台适配抓取 |
| 自媒体内容源 | 知乎 | `zhihu.com` / `zhihu` | `self_media` | 通过 MediaCrawler 平台适配抓取 |
| 自媒体内容源 | 小红书 | `xiaohongshu.com` / `xiaohongshu` | `self_media` | 通过 MediaCrawler 平台适配抓取 |
| 自媒体内容源 | 快手 | `kuaishou` | `self_media` | 通过 MediaCrawler 平台适配抓取 |
| 自媒体内容源 | B 站 | `bilibili.com` / `bilibili` | `self_media` | 通过 MediaCrawler 平台适配抓取 |
| 自媒体内容源 | 百度贴吧 | `tieba` | `self_media` | 通过 MediaCrawler 平台适配抓取 |

## 外站来源（中英文分组）

以下“外网信息源”当前只按你给出的站点接入，且明确排除了 `reuters.com`。

### 英文外站

建议配置文件：

- `config/source-config.external.en.json`

已加入域名：

- `brownfieldagnews.com`
- `agriculture.com`
- `timesofindia.indiatimes.com`

### 中文外媒

建议配置文件：

- `config/source-config.external.zh.json`

当前为空：

- 暂未接入中文外媒域名

### 合并配置

如果你想直接一次性使用全部外站来源，可使用：

- `config/source-config.external.json`

说明：

- 当前外站默认分类为 `external_sites`
- `config/source-config.external.zh.json` 仅保留为后续扩展占位
- `reuters.com` 与 `www.reuters.com` 仍保持排除，不放入支持列表

### 外站多主题批量抓取

当前这 3 个国外站点已经支持按 `config/topics.txt` 批量抓取，并且输出目录结构与其他信息源一致，仍然走统一的 `run_by_source.py` 落盘逻辑。

默认参数文件：

- `config/run_external_sites.params.json`

默认行为：

- 来源固定为 `brownfieldagnews.com,agriculture.com,timesofindia.indiatimes.com`
- 主题文件为 `config/topics.txt`
- 每个主题下，每个站点目标抓取 `200` 条
- 输出根目录默认仍是 `output`

运行示例：

```bash
python scripts/run_external_multi_topics.py --params-file config/run_external_sites.params.json
```

只看命令不实际执行：

```bash
python scripts/run_external_multi_topics.py --params-file config/run_external_sites.params.json --dry-run
```

临时覆盖默认参数：

```bash
python scripts/run_external_multi_topics.py --params-file config/run_external_sites.params.json --topics "小麦,玉米" --limit 200 --required-per-source 200
```

## 本地向量库

当前仓库已经支持基于现有 `output/<topic>/<category>/<source>/<article>/article.json` 结构构建本地向量库，用于：

- 快速相似检索
- 重复候选发现
- 后续接入更强的向量去重流程

实现位置：

- `scripts/local_vector_store.py`

默认存储目录：

- `output/_vector_store`

当前默认后端：

- 本地 `TF-IDF` 字符 n-gram 向量
- 元数据保存在 `sqlite`
- 向量索引和向量化器保存在本地文件

### 1. 构建向量库

从整个输出目录构建：

```bash
python scripts/local_vector_store.py build --input-root output --store-dir output/_vector_store
```

从单个主题目录构建：

```bash
python scripts/local_vector_store.py build --input-root output/玉米 --store-dir output/_vector_store_corn
```

### 2. 相似检索

```bash
python scripts/local_vector_store.py search --store-dir output/_vector_store --query "wheat fertilizer market" --top-k 10
```

可选过滤：

```bash
python scripts/local_vector_store.py search --store-dir output/_vector_store --query "winter wheat drought" --topic 小麦 --source www.agriculture.com --top-k 10
```

### 3. 重复候选报告

```bash
python scripts/local_vector_store.py dedup-report --store-dir output/_vector_store --threshold 0.92 --top-k 10
```

输出到文件：

```bash
python scripts/local_vector_store.py dedup-report --store-dir output/_vector_store --threshold 0.92 --top-k 10 --output output/vector-dedup-report.json
```

### 4. 查看库状态

```bash
python scripts/local_vector_store.py stats --store-dir output/_vector_store
```

### 需要后续接入

下面这些来源目前是“需要支持”，但还没有在当前代码里完成独立接入：

| 类型 | 来源 | 官网 | 现状 |
|---|---|---|---|
| 公开资讯网站 | 中国农网 | `https://www.farmer.com.cn/` | 尚未接入 |
| 自媒体内容源 | 今日头条 | `https://www.toutiao.com/` | 尚未接入 |
| 自媒体内容源 | 微信公众号 | `https://mp.weixin.qq.com/` | 尚未接入，且不适合泛抓取 |
| 专业/权威数据源 | 中国农业农村信息网 | `https://www.agri.cn/` | 尚未接入 |
| 专业/权威数据源 | 农业农村部 | `https://www.moa.gov.cn/` | 尚未接入 |
| 专业/权威数据源 | 国家统计局 | `https://www.stats.gov.cn/` | 尚未接入 |
| 专业/权威数据源 | 国家数据 | `https://data.stats.gov.cn/` | 尚未接入 |

## 每个来源的抓取原理和方式

### `people.com.cn`

默认路由：

- `people`

抓取方式：

- 使用独立的人民网搜索脚本
- 固定访问 `http://search.people.cn`
- 解析搜索页中的人民网文章链接
- 搜索结果按页遍历，每页 10 条
- 按量抓取时，会按目标数量换算需要遍历的页数
- 持续/无限抓取模式下，会尽量遍历所有存在的页码
- 抓取文章详情页
- 这是“人民网正文站”路径，不包含人民日报版面专用逻辑

适用场景：

- 政策新闻
- 地方报道
- 普通人民网新闻正文

正文抽取方式：

- 通用正文选择器
- 段落拼接
- 图片链接提取

### `paper.people.com.cn`

默认路由：

- `paper_people`

抓取方式：

- 使用独立的人民日报版面脚本
- 独立来源，不算 `people.com.cn` 本体
- 按日期访问人民日报版面：
  - `paper.people.com.cn/rmrb/pc/layout/.../node_01.html`
- 先取当天版面列表
- 再取版面中的文章列表
- 再抓取文章正文
- 如果给了 query，会先按标题做一次过滤

正文抽取方式：

- 标题优先取 `h3 + h1 + h2`
- 正文优先取 `#ozoom p`

适用场景：

- 人民日报版面内容
- 明确时间范围抓取
- 版面式全量扫描

### `news.cn`

默认路由：

- `news_cn`

抓取方式：

- 使用独立的新华网脚本 `scripts/news_cn_crawler.py`
- 先访问 `so.news.cn` 相关搜索入口并请求 `getNews`
- 不是按普通 HTML 搜索结果页提取，而是按新华网搜索返回结构取文章 URL
- 支持请求头对齐、cookie 文件和会话预热
- 再抓取新华网正文页

正文抽取方式：

- 优先按新华网页面结构提取正文
- 兼容 `div#detail` 等正文区域
- 提取发布时间、正文段落和图片链接

### `cctv.com`

默认路由：

- L1

抓取方式：

- 访问 `search.cctv.com`
- 解析搜索结果页
- 提取 `cctv.com` 同域文章链接
- 抓取正文页

特点：

- 编码更敏感
- 已在 L1 里做了 `gbk` 编码适配

### `chinanews.com.cn`

默认路由：

- L1

抓取方式：

- 访问 `sou.chinanews.com`
- 提取同域文章链接
- 进入正文页抽取标题、正文、时间、图片

### `sohu.com`

默认路由：

- L1

抓取方式：

- 访问 `search.sohu.com`
- 提取搜狐同域文章链接
- 再抓正文页

### `weibo.com`

默认路由：

- L2

抓取方式：

- 调用本地 `MediaCrawler`
- 平台标识为 `wb`
- 支持 `qrcode` 或 `cookie` 登录方式
- 按关键词搜索内容
- L2 跑完后会做 content 级去重

### `xiaohongshu`

默认路由：

- L2

抓取方式：

- 调用本地 `MediaCrawler`
- 平台标识为 `xhs`
- 按关键词搜索
- 依赖平台登录态

### `douyin`

默认路由：

- L2

抓取方式：

- 调用本地 `MediaCrawler`
- 平台标识为 `dy`
- 按关键词搜索

### `kuaishou`

默认路由：

- L2

抓取方式：

- 调用本地 `MediaCrawler`
- 平台标识为 `ks`

### `bilibili`

默认路由：

- L2

抓取方式：

- 调用本地 `MediaCrawler`
- 平台标识为 `bili`
- 在时间窗口模式下，会自动把日期写入 MediaCrawler 配置：
  - `START_DAY`
  - `END_DAY`
  - `BILI_SEARCH_MODE=all_in_time_range`

### `tieba`

默认路由：

- L2

抓取方式：

- 调用本地 `MediaCrawler`
- 平台标识为 `tieba`

### `zhihu`

默认路由：

- L2

抓取方式：

- 调用本地 `MediaCrawler`
- 平台标识为 `zhihu`

## 顶层脚本 `run_by_source.py` 是做什么的

它是整个技能的统一入口，主要负责：

- 按来源把任务路由到 `people`、`paper_people`、`public_sites` 或 `self_media`
- 一次接收多个来源，逐个执行
- 给不同来源脚本拼接实际命令
- 支持时间窗口切分
- 支持持续抓取
- 给 `public_sites` 维护增量 URL 状态文件
- 统一输出到根目录 `output/`

## 持续爬取怎么触发

持续爬取通过下面参数触发：

- `--continuous`

常用配套参数：

- `--continuous-idle-rounds`
- `--continuous-growth-min`
- `--continuous-sleep-sec`
- `--continuous-round-step`
- `--continuous-max-rounds`

### 持续爬取脚本示例

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python scripts/run_by_source.py --query ai --topic test-continuous --sources people.com.cn,weibo.com --window-start-date 2024-12-01 --window-end-date 2024-12-03 --window-size-days 1 --continuous --continuous-idle-rounds 2 --continuous-growth-min 1 --continuous-sleep-sec 3 --output-root output --continue-on-error"
```

Linux:

```bash
conda run -n test python scripts/run_by_source.py --query ai --topic test-continuous --sources people.com.cn,weibo.com --window-start-date 2024-12-01 --window-end-date 2024-12-03 --window-size-days 1 --continuous --continuous-idle-rounds 2 --continuous-growth-min 1 --continuous-sleep-sec 3 --output-root output --continue-on-error
```

## 小红书低风控累计抓取（Spider_XHS）

当前 `xiaohongshu.com` 已切换为优先走：

- `scripts/spider_xhs_adapter.py`
- `reference/workflow-complex/scripts/Spider_XHS`

不再优先使用原来的 `MediaCrawler xhs` 搜索链路。

### 适用场景

这套模式适合：

- 小红书账号风控压力较高
- 不适合高频翻页、批量抓评论
- 需要先把候选池做小，再依赖规则和语义筛选保留高相关内容

### 当前推荐策略

- 每轮只抓 `1` 页
- 页间 `sleep 5s`
- 不抓评论
- 跨页累计候选池，不覆盖前一页结果
- 每次新增内容先做精确去重，再做向量近似去重
- 对累计池统一执行：
  - `crop relevance`
  - `exclude keywords`
  - `self_media tags`
  - `semantic filter`
- 当“最终通过全部筛选后的条数”达到 `required_count` 时立即停止

### 关键配置

推荐直接使用：

- `config/source-config.xhs-low-risk.json`

这份配置当前的关键参数是：

- `required_count = 10`
- `l2_pages_per_attempt = 1`
- `l2_start_pages = 1`
- `l2_page_growth_step = 1`
- `l2_sleep_sec = 5`
- `l2_max_comments_count_singlenotes = 0`
- `self_media_require_crop_relevance = true`

### 风控缓解措施表

| 措施 | 配置/实现位置 | 当前值 | 风控作用 |
| --- | --- | --- | --- |
| 单轮只抓 1 页 | `l2_pages_per_attempt` | `1` | 避免一次性深翻页，降低短时间搜索密度 |
| 逐轮顺延页码 | `l2_start_pages` + `l2_page_growth_step` | `1` + `1` | 只在前一轮不够时继续翻下一页，避免无意义深抓 |
| 每页休眠 | `l2_sleep_sec` | `5` 秒 | 拉开翻页节奏，减少连续请求特征 |
| 不抓评论 | `l2_max_comments_count_singlenotes` | `0` | 直接停掉最容易触发风控的评论接口 |
| 达标即停 | `required_count` | `10` | 达到可用样本后立即停止，避免多余请求 |
| 跨页累计 | `scripts/spider_xhs_adapter.py` | 已启用 | 不覆盖前一页结果，减少重复重跑 |
| 精确去重 | `scripts/spider_xhs_adapter.py` | 已启用 | 通过 `note_id/url/text key` 避免重复候选进入后续链路 |
| 向量近似去重 | `scripts/spider_xhs_adapter.py` | 已启用 | 对新增候选做相似去重，减少重复语义内容 |
| 地物相关性过滤 | `self_media_require_crop_relevance` | `true` | 先压掉与农业地物无关的噪声，减少后续处理量 |
| 排除词过滤 | `self_media_exclude_keywords` | 已配置 | 提前过滤游戏、人名、非农业歧义内容 |
| 自媒体标签过滤 | `self_media_tags` | 已配置 | 用 `麦田/麦苗/田间/收割` 等词收紧候选池 |
| 语义筛选 | `semantic filter` | 已启用 | 只保留最终语义相关内容，避免为了凑数继续翻页 |

### 累计抓取逻辑

```mermaid
flowchart TD
    A["第 N 轮按页抓取<br/>start-page / max-pages"] --> B["把新页结果追加到累计候选池"]
    B --> C["精确去重<br/>note_id / url / text key"]
    C --> D["向量近似去重<br/>增量候选与累计池比对"]
    D --> E["crop relevance"]
    E --> F["exclude keywords"]
    F --> G["self_media tags"]
    G --> H["semantic filter"]
    H --> I{"最终保留条数 >= required_count ?"}
    I -->|是| J["停止抓取并落盘 article.json/article.md"]
    I -->|否| K["翻下一页继续累计"]
    K --> A
```

### 测试命令

```bash
C:\Users\diit\miniconda3\envs\test\python.exe scripts/run_by_source.py --query 小麦 --topic 小麦 --sources xiaohongshu.com --source-config config/source-config.xhs-low-risk.json --output-root output --disable-window-auto-backfill --max-attempts-per-source 4
```

### 已验证结果

在 `小麦` 主题下，使用最新可用 cookie 和上述低风控配置，已经稳定复现出：

- 第 `1` 页后保留约 `5-6` 条
- 第 `2` 页累计后保留可达到 `10-11` 条
- 达到 `required_count = 10` 后自动停止

这说明当前小红书推荐链路已经具备：

- 低风控节奏
- 跨页累计
- 增量去重
- 规则筛选
- 语义筛选
- 达标即停

说明：

- 对 L1：
  - 会按窗口反复重跑
  - 自动增加抓取深度
  - 利用 `seen-urls` 状态文件避免重复抓已成功 URL
- 对 L2：
  - 会按窗口逐轮执行
  - 执行后做 content 去重
- 连续多轮无增长后自动停止
- 手动 `Ctrl+C` 可以优雅退出

## 单个来源测试怎么跑

### 1. 只预览路由，不实际执行

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python scripts/run_by_source.py --query ai --topic test-router --sources people.com.cn,weibo.com,zhihu.com --output-root output --dry-run"
```

Linux:

```bash
conda run -n test python scripts/run_by_source.py --query ai --topic test-router --sources people.com.cn,weibo.com,zhihu.com --output-root output --dry-run
```

使用参数文件：

```bash
conda run -n test python scripts/run_by_source.py --params-file config/run_by_source.params.example.json --dry-run
```

### 2. 单独测试人民网

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python scripts/people_crawler.py --query 人工智能 --topic people-test --limit 10 --output-root output --output-subdir people/people.com.cn"
```

Linux:

```bash
conda run -n test python scripts/people_crawler.py --query 人工智能 --topic people-test --limit 10 --output-root output --output-subdir people/people.com.cn
```

### 3. 单独测试人民日报版面来源

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python scripts/paper_people_crawler.py --query 人工智能 --topic rmrb-test --start-date 2024-12-01 --end-date 2024-12-03 --limit 10 --output-root output --output-subdir paper_people/paper.people.com.cn"
```

Linux:

```bash
conda run -n test python scripts/paper_people_crawler.py --query 人工智能 --topic rmrb-test --start-date 2024-12-01 --end-date 2024-12-03 --limit 10 --output-root output --output-subdir paper_people/paper.people.com.cn
```

### 4. 单独测试其他 L1 来源

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python reference/workflow-simple/scripts/site_search_crawler.py --query ai --topic test-l1 --site cctv.com --per-site-limit 5 --limit 3 --web-fetch-limit 5 --max-fetch-rounds 3 --output-root output"
```

Linux:

```bash
conda run -n test python reference/workflow-simple/scripts/site_search_crawler.py --query ai --topic test-l1 --site cctv.com --per-site-limit 5 --limit 3 --web-fetch-limit 5 --max-fetch-rounds 3 --output-root output
```

### 4.1 新来源是否还能留在 `public_sites` 的 L1 测试

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python scripts/l1_source_probe.py --source example.com --query 人工智能 --limit 10 --min-articles 3 --print-command"
```

Linux:

```bash
conda run -n test python scripts/l1_source_probe.py --source example.com --query 人工智能 --limit 10 --min-articles 3 --print-command
```

说明：

- 这个脚本会调用原 `public_sites` 的 L1 脚本做一次探测。
- 如果文章数达到阈值，建议继续归入 `public_sites`。
- 如果文章数太少或执行失败，建议为该来源单独做入口脚本。
- 报告会写到 `output/_l1_probe_reports/<source>.json`。

### 5. 单独测试 L2 来源

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python scripts/run_by_source.py --query ai --topic test-l2 --sources weibo.com --output-root output --continue-on-error"
```

Linux:

```bash
conda run -n test python scripts/run_by_source.py --query ai --topic test-l2 --sources weibo.com --output-root output --continue-on-error
```

如果不想把自媒体 cookie 写死在 `source-config.json` 或 `config/cookies/<source>.txt`，也可以在测试时直接从外部传入，例如：

```bash
conda run -n test python scripts/run_by_source.py --query ai --topic test-l2 --sources weibo.com --output-root output --l2-cookie-env WEIBO_COOKIE
```

可用的外部参数有：

- `--l2-cookie`
  - 直接传 cookie 字符串
- `--l2-cookie-file`
  - 传 cookie 文件路径
- `--l2-cookie-env`
  - 传环境变量名，脚本会从该环境变量读取 cookie

优先级：

```text
命令行 / params-file 外部输入 > source-config 里的 l2_cookie* > config/cookies/<source>.txt
```

### 6. 单独测试混合调度

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python scripts/run_by_source.py --query ai --topic test-mixed --sources people.com.cn,weibo.com,zhihu.com --output-root output --continue-on-error"
```

Linux:

```bash
conda run -n test python scripts/run_by_source.py --query ai --topic test-mixed --sources people.com.cn,weibo.com,zhihu.com --output-root output --continue-on-error
```

## `run_by_source.py` 的常用参数

- `--query`
  - 搜索关键词
- `--params-file`
  - 运行参数 JSON 文件；命令行参数优先级更高
- `--topic`
  - 输出主题名
- `--sources`
  - 逗号分隔的来源列表
- `--output-root`
  - 输出根目录，建议始终传 `output`
- `--dry-run`
  - 只打印命令，不执行
- `--continue-on-error`
  - 单个来源失败后继续后面的来源
- `--window-start-date`
- `--window-end-date`
- `--window-size-days`
  - 用于时间窗口切分
- `--continuous`
  - 开启持续抓取
- `--crawl-all-pages`
  - 对支持分页的来源遍历全部页码；人民网在持续模式下会自动启用

## L1 的增量抓取原理

L1 不是单进程常驻爬取，而是：

1. 多轮执行 L1 抓取脚本
2. 每轮统计已抓内容数
3. 如果有增长则继续
4. 如果连续多轮无增长则停止

为了减少重复 fetch，L1 还支持：

- `--seen-urls-file`

顶层调度时，会自动为每个：

- `topic + source + window`

维护一个状态文件，例如：

```text
output/<topic>/_state/<source>/<window>-seen-urls.txt
```

## 使用注意事项

### 1. `people.com.cn` 和 `paper.people.com.cn` 现在是两个来源

- `people.com.cn`
  - 走独立 `people_crawler.py` 搜索脚本
  - 固定从 `http://search.people.cn` 按页抓取
- `paper.people.com.cn`
  - 走独立 `paper_people_crawler.py` 版面抓取
  - 需要 `--start-date` / `--end-date`，或通过顶层时间窗口运行

### 2. `--limit` 是上限，不是保底

例如：

- `--limit 10`

表示最多抓 10 篇，不代表一定能抓满 10 篇。  
如果候选池里只找到 1 篇符合条件的文章，最后就只会抓到 1 篇。

### 3. L1 与 L2 的能力模型不同

- L1 更适合普通网页、新闻站、版面页
- L2 更适合平台型站点和登录态场景

不要指望把任意新闻站强行塞给 L2 就能直接工作。

### 4. 中文终端编码

当前仓库主要在 Windows 环境使用。  
如果终端对中文显示不稳定，优先以文件内容和输出结果目录为准，不要只看终端显示。

### 5. L2 依赖本地 MediaCrawler

当前默认路径是：

```text
reference/workflow-complex/scripts/MediaCrawler
```

如果这个目录下没有你准备好的代码，L2 无法运行。

## 常见报错

### 1. `没有抓到有效文章。`

含义：

- 抓取流程跑通了
- 但候选 URL 为 0，或抓到的正文不足以被判定为有效文章

常见原因：

- query 太窄
- 时间范围太窄
- 搜索结果页结构变化
- 目标站点无相关结果

建议：

- 扩大时间范围
- 放宽 query
- 先用 `--dry-run` 看路由
- 单独跑该来源排查

### 2. `[discover] ... new=0`

含义：

- 当前发现阶段没有找到新的候选 URL

常见原因：

- 搜索页没结果
- 搜索页结构变了
- `seen-urls-file` 已过滤掉已抓 URL

### 3. `uses cookie login but no cookie config found`

含义：

- 当前 L2 来源要求 cookie 登录
- 但 `source-config` 里没有提供 cookie，且默认文件也不存在

解决：

- 给来源配置：
  - `l2_cookie`
  - 或 `l2_cookie_file`
  - 或 `l2_cookie_env`
- 或按统一规范放到：
  - `config/cookies/<source>.txt`
  - 例如 `config/cookies/weibo.com.txt`

### 4. `source=... missing L2 platform`

含义：

- 该来源被指定为 L2
- 但没有对应平台标识

解决：

- 在 `source-config` 里明确写：

```json
{
  "xxx.com": {
    "route": "l2",
    "platform": "wb|xhs|dy|ks|bili|tieba|zhihu"
  }
}
```

### 5. `output path does not exist, skip`

含义：

- L2 运行结束后，去重阶段没有找到输出目录

常见原因：

- L2 实际没产出内容
- `--save_data_path` 或 `--output-root` 指向不一致

### 6. 网络类报错 / 连接失败 / 超时

常见表现：

- 超时
- TLS 错误
- 连接被拒绝
- 搜索页打不开

建议：

- 先单独测试该来源
- 提高超时参数
- 避开过窄/过热的关键词
- 确认本机网络环境对目标站点可达

## source-config 示例

```json
{
  "weibo.com": { "route": "l2", "platform": "wb" },
  "zhihu.com": { "route": "l2", "platform": "zhihu" },
  "people.com.cn": {
    "route": "people",
    "category": "people",
    "timeout": 45,
    "delay_ms": 1200,
    "limit": 100
  },
  "paper.people.com.cn": {
    "route": "paper_people",
    "category": "paper_people"
  },
  "example-anti-bot.com": {
    "route": "l1",
    "category": "example_anti_bot"
  }
}
```

说明：

- `category` 用于控制 `output/<topic>/<category>/<source>/` 这一层来源分类目录。
- `route` 目前可用值包括 `people`、`l1`、`paper_people`、`l2`。
- L2 cookie 默认统一放在 `config/cookies/<source>.txt`。
- 如果不传 `--output-root`，输出默认写到当前执行路径。
- 不配置 `category` 时，脚本会按默认规则自动归类。

## 相关文档

- [SKILL.md](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/SKILL.md)
- [workflow-simple README](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/reference/workflow-simple/README.md)
- [workflow-simple SKILL.reference](/c:/Users/diit/.openclaw/workspace/skills/all-media-crawler/reference/workflow-simple/SKILL.reference.md)
