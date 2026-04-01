# All Media Crawler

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

当前默认分类规则：

- `people`
  - `people.com.cn`
- `paper_people`
  - `paper.people.com.cn`
- `public_sites`
  - 默认所有使用原 L1 脚本抓取的公开资讯站
- `self_media`
  - 默认所有使用原 L2 脚本抓取的平台型来源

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
| 公开资讯网站 | 新华网 | `news.cn` | `public_sites` | 通过 `so.news.cn` 搜索页抓取 |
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

- L1

抓取方式：

- 访问 `so.news.cn`
- 从搜索结果页提取同域文章链接
- 抓取正文页

正文抽取方式：

- 通用正文选择器
- 段落拼接
- 图片链接提取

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
