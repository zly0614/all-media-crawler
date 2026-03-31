# Workflow Simple

`workflow-simple` 是本技能里的 L1 轻量工作流，主要用于基于站内搜索的新闻/文章抓取、正文抽取，以及抓取完成后的图片下载。

它对应的是 Python-only 路线，适合传统新闻站点、资讯站点，不依赖 Playwright/Chromium。若通过顶层路由脚本 `scripts/run_by_source.py` 执行，普通新闻站通常会走到这里。

无论是 L1 的 `workflow-simple`，还是 L2 的 `workflow-complex`，统一输出都应落到技能根目录的 `output/` 下。当前这套工作流的文档、示例和调度方式都按这个约定编写。

## 这个模块是做什么的

适合以下场景：

- 对传统新闻站、资讯站做站内搜索抓取
- 已经有一批文章 URL，想直接抓正文
- 需要增量抓取，避免重复请求同一批 URL
- 需要一个纯 Python 的轻量抓取方案

不适合的场景：

- 微博、小红书、抖音、B 站这类更偏平台型/社交型的数据源
- 这类来源一般应该交给 `workflow-complex` 的 L2 路线处理

## 主要文件说明

- `scripts/site_search_crawler.py`
  - L1 主抓取脚本
  - 支持两种模式：
    - `--query + --site`：站内搜索发现 URL 后再抓正文
    - `--urls-file`：直接读取 URL 列表逐条抓取
  - 负责提取标题、发布时间、正文、图片链接
  - 支持通过 `--seen-urls-file` 做增量 URL 记忆

- `scripts/download-images.py`
  - 图片下载脚本
  - 读取抓取结果里的图片 URL 清单，下载到本地输出目录

- `scripts/test-env.py`
  - 环境自检脚本
  - 用来确认 Python、依赖、编码环境是否基本正常

- `scripts/bootstrap-env.ps1`
  - Windows 环境初始化脚本
  - 用于准备 Conda/Python 抓取环境

- `scripts/bootstrap-env.sh`
  - Linux/macOS 环境初始化脚本

- `reference/SITE-SOURCES.json`
  - L1 站点配置表
  - 保存各站点的站内搜索 URL 模板与编码信息

- `../../scripts/run_by_source.py`
  - 技能顶层调度脚本
  - 负责按来源把任务路由到 L1 或 L2
  - 支持时间窗口、持续抓取、按来源覆盖参数

## L1 的工作流程

`site_search_crawler.py` 的核心流程如下：

1. 根据 `query + site` 生成站内搜索请求
2. 从站内搜索结果页发现候选文章 URL
3. 过滤为同域文章链接
4. 如果配置了 `--seen-urls-file`，先过滤已抓过的 URL
5. 逐条抓取文章页并提取正文结构化内容
6. 将结果写入输出目录

如果使用的是 `--urls-file` 模式，则会跳过“站内搜索发现 URL”这一步，直接抓取给定链接。

## 增量抓取机制

当前 L1 已支持“已抓 URL 记忆 + 增量候选过滤”。

参数：

- `--seen-urls-file <路径>`

作用：

- 启动时先读取已抓 URL 集合
- 无论是 `--urls-file` 输入，还是站内搜索新发现的 URL，都会先过滤掉已抓过的链接
- 只有真正抓取成功的 URL，才会写回到 `seen-urls` 状态文件

这个机制主要是为多轮重跑、持续抓取、时间窗口分段抓取服务的，可以明显减少重复 fetch 同一批 URL 的情况。

若通过 `../../scripts/run_by_source.py` 调度，通常会自动生成类似下面的状态文件：

```text
output/<topic>/_state/<source>/<window>-seen-urls.txt
```

## 输出目录结构

默认输出到技能根目录下的 `output/`。如果传了 `--output-root`，也建议仍然显式传根目录的 `output/`，这样可以保证 L1 和 L2 的结果都落在同一位置，便于统一查看、去重和后处理。

典型结构如下：

```text
output/<topic>/
output/<topic>/<YYYY-MM-DD>-<topic>.json
output/<topic>/<YYYY-MM-DD>-<topic>-site-search-urls.txt
output/<topic>/<article-title>/article.json
output/<topic>/<article-title>/article.md
output/<topic>/<article-title>/images.txt
output/<topic>/<article-title>/images/<article_id>/*
output/<topic>/_state/<source>/<window>-seen-urls.txt
```

说明：

- `<topic>` 目录用于归档同一主题下的抓取结果
- 每篇文章会有独立目录
- `article.json` 是结构化结果
- `article.md` 是便于人工查看的正文文件
- `images.txt` 是图片链接清单
- `_state/` 下保存增量抓取状态

## 环境准备

### Windows

如果你已经在自己的环境里准备好了 Python/Conda，可以直接运行脚本。  
如果需要初始化环境，可以执行：

```bash
wt -w 0 nt -d . cmd /k "powershell -ExecutionPolicy Bypass -File scripts/bootstrap-env.ps1 -EnvName test"
```

### Linux/macOS

```bash
bash scripts/bootstrap-env.sh test
```

### 环境自检

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python scripts/test-env.py"
```

Linux:

```bash
conda run -n test python scripts/test-env.py
```

## 常见用法

### 1. 按关键词抓单个站点

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python scripts/site_search_crawler.py --query ai --topic ai --site cctv.com --per-site-limit 20 --limit 50 --web-fetch-limit 20 --max-fetch-rounds 12 --candidate-multiplier 2 --output-root ../../output"
```

Linux:

```bash
conda run -n test python scripts/site_search_crawler.py --query ai --topic ai --site cctv.com --per-site-limit 20 --limit 50 --web-fetch-limit 20 --max-fetch-rounds 12 --candidate-multiplier 2 --output-root ../../output
```

### 2. 从 URL 文件直接抓取

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python scripts/site_search_crawler.py --urls-file reference/samples/people-yumi-urls-10.txt --topic corn --site people.com.cn --limit 10 --output-root ../../output"
```

Linux:

```bash
conda run -n test python scripts/site_search_crawler.py --urls-file reference/samples/people-yumi-urls-10.txt --topic corn --site people.com.cn --limit 10 --output-root ../../output
```

### 3. 使用 URL 记忆做增量抓取

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python scripts/site_search_crawler.py --query ai --topic ai --site people.com.cn --limit 30 --seen-urls-file ../../output/ai/_state/people.com.cn/ALL_TIME-seen-urls.txt --output-root ../../output"
```

Linux:

```bash
conda run -n test python scripts/site_search_crawler.py --query ai --topic ai --site people.com.cn --limit 30 --seen-urls-file ../../output/ai/_state/people.com.cn/ALL_TIME-seen-urls.txt --output-root ../../output
```

### 4. 通过顶层路由脚本批量抓多个来源

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python ../../scripts/run_by_source.py --query ai --topic ai --sources people.com.cn,cctv.com,chinanews.com.cn,news.cn,sohu.com,weibo.com,zhihu.com --output-root ../../output --continue-on-error"
```

Linux:

```bash
conda run -n test python ../../scripts/run_by_source.py --query ai --topic ai --sources people.com.cn,cctv.com,chinanews.com.cn,news.cn,sohu.com,weibo.com,zhihu.com --output-root ../../output --continue-on-error
```

### 5. 通过顶层路由脚本按时间窗口持续抓取

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python ../../scripts/run_by_source.py --query ai --topic ai --sources people.com.cn,cctv.com,chinanews.com.cn,news.cn,sohu.com --window-start-date 2024-01-01 --window-end-date 2026-03-30 --window-size-days 1 --continuous --continuous-idle-rounds 2 --continuous-growth-min 1 --output-root ../../output --continue-on-error"
```

Linux:

```bash
conda run -n test python ../../scripts/run_by_source.py --query ai --topic ai --sources people.com.cn,cctv.com,chinanews.com.cn,news.cn,sohu.com --window-start-date 2024-01-01 --window-end-date 2026-03-30 --window-size-days 1 --continuous --continuous-idle-rounds 2 --continuous-growth-min 1 --output-root ../../output --continue-on-error
```

## 关键参数说明

### `site_search_crawler.py`

- `--query`
  - 搜索关键词
  - 使用 `--urls-file` 时可不填

- `--topic`
  - 输出主题名
  - 默认与 `query` 相同

- `--site`
  - 站点域名
  - 默认建议一次只抓一个来源

- `--urls-file`
  - 直接输入 URL 文件
  - 每行一个 URL

- `--per-site-limit`
  - 每轮站内搜索的基础候选数

- `--limit`
  - 目标文章数量

- `--web-fetch-limit`
  - 单轮 discovery 的候选 URL 上限

- `--max-fetch-rounds`
  - 单次运行里单来源最大发现轮次

- `--max-stagnant-rounds`
  - 连续多少轮没有新 URL 就停止

- `--candidate-multiplier`
  - 当“候选 URL 数”与“成功正文数”差距较大时，用于放大候选发现规模

- `--seen-urls-file`
  - 已抓 URL 状态文件
  - 用于增量抓取

- `--output-root`
  - 输出根目录

### `run_by_source.py`

- `--sources`
  - 逗号分隔的来源列表

- `--window-start-date`
- `--window-end-date`
- `--window-size-days`
  - 按时间窗口切分抓取

- `--continuous`
  - 持续抓取，直到无增长或手动停止

- `--continuous-idle-rounds`
  - 连续多少轮无增长后停止

- `--continuous-round-step`
  - 持续抓取时，L1 每轮自动增加的抓取深度

- `--source-config`
  - 按来源覆盖路由与参数

- `--l2-project-path`
  - 指定本地 MediaCrawler 路径

## `source-config` 示例

```json
{
  "weibo.com": { "route": "l2", "platform": "wb" },
  "zhihu.com": { "route": "l2", "platform": "zhihu" },
  "people.com.cn": {
    "route": "l1",
    "timeout": 45,
    "delay_ms": 1200,
    "limit": 100
  }
}
```

## 什么时候用哪个入口

- 直接用 `scripts/site_search_crawler.py`
  - 调单站点
  - 调试抓取逻辑
  - 已经有 URL 列表
  - 想直接控制 `seen-urls` 状态文件

- 用 `../../scripts/run_by_source.py`
  - 同时调多个来源
  - 需要 L1/L2 混合路由
  - 需要时间窗口切分
  - 需要持续抓取
  - 需要按来源单独配置参数
  - 需要把 L1/L2 输出统一收敛到技能根目录的 `output/`

- 用 `scripts/download-images.py`
  - 正文抓完后批量下载图片

## 常见问题

- 抓不到文章
  - 可以提高 `--per-site-limit`、`--web-fetch-limit`、`--max-fetch-rounds`
  - 也要检查目标站点的站内搜索页是否改版

- 总是在重复抓同一批 URL
  - 优先使用 `--seen-urls-file`
  - 多轮抓取时建议通过 `run_by_source.py` 调度

- 终端里中文显示不正常
  - 当前仓库主要在 Windows 环境下使用
  - 文档和新增注释尽量避免编码混乱
  - 不建议用错误编码批量改写已有中文文件

- 某些站点更像平台型来源
  - 建议在 `source-config` 里强制改走 L2

## 相关参考

- `reference/REFERENCE.md`
- `reference/USAGE-EXAMPLES.md`
- `reference/PYTHON-WORKFLOW.md`
- `reference/SITE-SOURCES.json`
