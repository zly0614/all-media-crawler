---
name: all-media-crawler
description: 分类媒体爬虫路由技能。人民网、人民日报各走专用脚本，公开资讯站走原 L1，自媒体走原 L2。
---

# All Media Crawler（统一技能 + 分级路由）

## 目标

将原先两个技能目录整合为一个技能入口，在同一个 skill 内保留四类来源脚本：

- people（人民网专用）-> `scripts/people_crawler.py`
- public_sites（原 L1）-> `reference/workflow-simple/`
- paper_people（人民日报专用）-> `scripts/paper_people_crawler.py`
- self_media（原 L2）-> `reference/workflow-complex/`

## 分级规则

### L1：简单任务（默认优先）

使用 `reference/workflow-simple/`，适用于：

- 公开新闻网站、站内搜索结果页、普通文章页
- 已有 URL 列表的全文抓取
- 目标站点无需登录、反爬强度低、页面结构相对稳定

示例：

- 人民网、央视网、中国新闻网等站点文章抓取
- 根据关键词先做站内发现，再抓正文
- 自动跳过视频/直播链接与标题，只保留图文正文
- 单轮 `web_fetch` 受上限控制，目标数量过高会自动分轮补抓直到达到目标或无新结果
- 去重只在同来源内生效，不跨来源去重

### L2：复杂任务（命中即升级）

使用 `reference/workflow-complex/`，适用于：

- 小红书（xhs）、微博（wb）、抖音（dy）、快手（ks）、B站（bili）、贴吧、知乎
- 需要登录态（二维码/账号态）、评论/二级评论、创作者主页
- 动态渲染强、平台反爬明显、需要 Playwright/浏览器驱动

说明：`people.com.cn` 默认直接走 `people`，`paper.people.com.cn` 默认直接走 `paper_people`，小红书和微博等平台默认走 `self_media`，普通公开资讯站默认走 `public_sites`。

## 执行流程（主入口）

1. 使用 `scripts/run_by_source.py` 作为统一入口
2. 同一主题按来源拆批执行（N 个来源 = N 次调用）
3. 每个来源自动路由到 `people`、`public_sites`、`paper_people` 或 `self_media`（可混跑）
4. 达标判定使用“去重后 content 数量”
5. 特殊来源通过 `--source-config` 做单独覆盖

主入口也支持参数文件：

- `--params-file config/run_by_source.params.example.json`
- 参数文件提供默认值
- 命令行同名参数优先覆盖参数文件

去重规则补充：

- 主键去重：id/url 等主键相同视为重复
- 标题去重：同来源内标题重合度 > 90% 视为重复

## 分批策略（按来源）

- 默认按来源分批：一次仅抓一个来源
- 同一主题 + 多来源（如 7 个）= 按来源顺序执行 7 次
- 每个来源可自动路由到 `people`、`public_sites`、`paper_people` 或 `self_media`（可混跑）
- 特殊来源可单独调参（超时、限量、间隔等）

## 快速命令模板

### 主入口（推荐）

```powershell
conda run -n test python scripts/run_by_source.py --query 人工智能 --topic 人工智能 --sources people.com.cn,cctv.com,chinanews.com.cn,news.cn,sohu.com,weibo.com,zhihu.com --output-root output --continue-on-error
```

### 路由预览（不执行）

```powershell
conda run -n test python scripts/run_by_source.py --query 人工智能 --topic 人工智能 --sources people.com.cn,cctv.com,chinanews.com.cn,news.cn,sohu.com,weibo.com,zhihu.com --output-root output --dry-run
```

说明：`people.com.cn` 会自动路由到 `people`，`paper.people.com.cn` 会自动路由到 `paper_people`，`weibo.com`、`zhihu.com` 会自动路由到 `self_media`，其它新闻站点默认走 `public_sites`。
`self_media` 路由在每次完成后会自动执行“仅 content 去重”，不处理 comments/creators。

### 单来源直跑（可选）

L1 单来源：

```powershell
# Windows 初始化
powershell -ExecutionPolicy Bypass -File reference/workflow-simple/scripts/bootstrap-env.ps1 -EnvName test

# Linux/macOS 初始化
bash reference/workflow-simple/scripts/bootstrap-env.sh test

# 抓取
conda run -n test python reference/workflow-simple/scripts/site_search_crawler.py --query 人工智能 --topic 人工智能 --site cctv.com --per-site-limit 20 --limit 50 --web-fetch-limit 20 --max-fetch-rounds 12 --candidate-multiplier 2 --output-root output
```

L2 单来源：

```bash
cd reference/workflow-complex
bash scripts/setup.sh
uv run main.py --platform xhs --lt qrcode --type search --keywords "护肤" --headless false --save_data_path "../../output/护肤"
```

## 选择建议

- 不确定时先走 L1，命中平台型需求（如小红书、微博）直接走 L2。
- 追求速度和低成本优先 L1；追求平台覆盖和复杂能力优先 L2。

## 统一输出规范

统一写入 skill 根目录 `output/`，目录结构如下：

```text
output/
  <topic>/
    <category>/
      <source>/
        <YYYY-MM-DD>-<topic>.json
        <YYYY-MM-DD>-<topic>-site-search-urls.txt
        <title>/                   # 每篇内容一个标题目录
          article.json
          article.md
          images.txt
          images/
            <article_id>/*
```

说明：

- 第一层按主题划分
- 第二层按来源分类划分
- 第三层按具体来源划分
- 默认分类：
  - `people`：`people.com.cn`
  - `paper_people`：`paper.people.com.cn`
  - `public_sites`：默认所有可由原 L1 脚本抓取的公开资讯站
  - `self_media`：默认所有走原 L2 脚本的平台型来源
- 如需单独成类，可在 `source-config` 中给来源配置 `category`

## 来源覆盖配置

`--source-config` 支持按来源覆盖路由与参数，例如：

```json
{
  "weibo.com": { "route": "l2", "platform": "wb" },
  "zhihu.com": { "route": "l2", "platform": "zhihu" },
  "people.com.cn": { "route": "people", "timeout": 45, "delay_ms": 1200, "limit": 30 }
}
```

## L2 Cookie 要求

L2 平台（如 `weibo.com`、`xhs`、`douyin`、`zhihu` 等）建议优先使用 cookie 登录，避免二维码过期。

`source-config` 中可用字段：

- `l2_lt`: `cookie` 或 `qrcode`
- `l2_cookie`: 直接写 cookie 字符串
- `l2_cookie_file`: cookie 文件路径（文件内容为 cookie 字符串）
- `l2_cookie_env`: cookie 环境变量名（脚本读取该变量值）

默认固定方案：

- 优先把 L2 cookie 放到 `config/cookies/<source>.txt`
- 例如：`config/cookies/weibo.com.txt`
- 如果 `source-config` 未显式配置 cookie，脚本会自动尝试这个默认文件

示例：

```json
{
  "weibo.com": {
    "route": "l2",
    "platform": "wb",
    "l2_lt": "cookie",
    "l2_cookie_file": "config/cookies/weibo.com.txt"
  }
}
```

登录无效处理规则：

1. 若 L2 登录失败或 cookie 失效，必须提示用户补充/更新 cookie 配置
2. 用户直接给 agent 提供 cookie 后，agent 负责写入 `source-config` 对应来源字段
3. 配置更新后，agent 重新执行该来源批次

## 目录约定（Agent 友好）

- 本目录只有一个可加载入口：`SKILL.md`
- 两条 workflow 统一放在 `reference/` 下，不作为独立 skill 加载：
- `reference/workflow-simple/`（原 `media-crawler/`）
- `reference/workflow-complex/`（原 `mediacrawler-skill/`）
- 子目录中的 `SKILL.reference.md` 仅作参考文档

## 2026-03-30 Update

### New capability

`run_by_source.py` now supports time-window orchestration for both L1 and L2.

- L1: windowed full crawl with continuous growth detection.
- L2: runs against local `reference/workflow-complex/scripts/MediaCrawler` by default.
- L2 + `bili`: auto-write `START_DAY`, `END_DAY`, and `BILI_SEARCH_MODE=all_in_time_range` per window.

### Usage (Windows)

```powershell
python scripts/run_by_source.py `
  --query 人工智能 `
  --topic 人工智能 `
  --sources people.com.cn,cctv.com,chinanews.com.cn,news.cn,sohu.com,weibo.com,zhihu.com `
  --window-start-date 2024-01-01 `
  --window-end-date 2026-03-30 `
  --window-size-days 1 `
  --continuous `
  --continuous-idle-rounds 2 `
  --continuous-growth-min 1 `
  --continuous-sleep-sec 5 `
  --continue-on-error
```
