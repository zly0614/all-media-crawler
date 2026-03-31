---
name: workflow-simple
description: 面向 agent 的 L1 Python 轻量抓取工作流说明，用于站内搜索抓取、URL 直抓、增量 URL 记忆与图片下载。
---

# Workflow Simple

这个文档是写给 agent 的，用来说明 `reference/workflow-simple` 这套 L1 工作流该在什么场景下使用、从哪里进入、怎么调用。

统一约定：L1 与 L2 的输出都应落到技能根目录的 `output/`，不要把两个 workflow 的结果分散到各自子目录外的其他位置。

## 用途

这套工作流适合：

- 传统新闻站、资讯站的站内搜索抓取
- 已有 URL 列表时的正文直抓
- 需要增量抓取、避免重复请求已抓 URL
- 不想依赖浏览器自动化时的纯 Python 抓取

它是顶层调度脚本 `scripts/run_by_source.py` 中的 L1 路线。

## 主要入口

- `scripts/site_search_crawler.py`
  - L1 主抓取脚本
  - 支持 `--query` 和 `--urls-file`
  - 支持 `--seen-urls-file` 做增量抓取

- `scripts/download-images.py`
  - 下载正文结果中的图片资源

- `scripts/test-env.py`
  - 检查 Python 环境是否可用

- `../../scripts/run_by_source.py`
  - 顶层统一入口
  - 需要多来源、时间窗口、持续抓取时优先用它

## 什么时候该用它

优先选择这套工作流的情况：

- 来源是普通新闻站/资讯站
- 不需要 Playwright
- 用户要的是 L1 行为、L1 调试、L1 输出
- 用户明确要轻量 Python 方案

不应优先选它的情况：

- 来源本质上是微博、小红书、抖音、B 站这类平台型站点
- 这些一般应交给 L2，除非用户明确要求强制走 L1

## 推荐调用方式

### 单来源测试

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python scripts/site_search_crawler.py --query ai --topic ai --site cctv.com --limit 10 --output-root ../../output"
```

Linux:

```bash
conda run -n test python scripts/site_search_crawler.py --query ai --topic ai --site cctv.com --limit 10 --output-root ../../output
```

### URL 文件直抓

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python scripts/site_search_crawler.py --urls-file reference/samples/people-yumi-urls-10.txt --topic corn --site people.com.cn --limit 10 --output-root ../../output"
```

Linux:

```bash
conda run -n test python scripts/site_search_crawler.py --urls-file reference/samples/people-yumi-urls-10.txt --topic corn --site people.com.cn --limit 10 --output-root ../../output
```

### 带 URL 记忆的增量抓取

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python scripts/site_search_crawler.py --query ai --topic ai --site people.com.cn --limit 30 --seen-urls-file ../../output/ai/_state/people.com.cn/ALL_TIME-seen-urls.txt --output-root ../../output"
```

Linux:

```bash
conda run -n test python scripts/site_search_crawler.py --query ai --topic ai --site people.com.cn --limit 30 --seen-urls-file ../../output/ai/_state/people.com.cn/ALL_TIME-seen-urls.txt --output-root ../../output
```

### 走顶层调度脚本

Windows:

```bash
wt -w 0 nt -d . cmd /k "conda run -n test python ../../scripts/run_by_source.py --query ai --topic ai --sources people.com.cn,cctv.com,chinanews.com.cn,news.cn,sohu.com --window-start-date 2024-01-01 --window-end-date 2026-03-30 --window-size-days 1 --continuous --output-root ../../output"
```

Linux:

```bash
conda run -n test python ../../scripts/run_by_source.py --query ai --topic ai --sources people.com.cn,cctv.com,chinanews.com.cn,news.cn,sohu.com --window-start-date 2024-01-01 --window-end-date 2026-03-30 --window-size-days 1 --continuous --output-root ../../output
```

## agent 需要知道的行为

- `site_search_crawler.py` 只抓同域文章链接
- `--seen-urls-file` 会在抓取前过滤已成功抓过的 URL
- `run_by_source.py` 可以按 `topic + source + window` 自动生成 seen-url 状态文件
- L1 的“持续抓取”本质上是多轮重跑 + 去重计数 + 增长判停，不是单个常驻进程

## 输出预期

常见输出结构：

```text
output/<topic>/<YYYY-MM-DD>-<topic>.json
output/<topic>/<article-title>/article.json
output/<topic>/<article-title>/article.md
output/<topic>/<article-title>/images.txt
output/<topic>/_state/<source>/<window>-seen-urls.txt
```

agent 在涉及混合路由时，应默认把 `--output-root` 设为技能根目录的 `output/`，以保证 L1 与 L2 的结果落在同一根目录下。

## 注意事项

- 当前仓库主要运行在 Windows 环境
- 不要随意改写已有中文注释，避免编码问题
- 新增注释和文档若担心编码，可优先使用 ASCII
- 如果任务涉及全技能行为，需要同时检查 L1 与 `reference/workflow-complex` 的 L2
