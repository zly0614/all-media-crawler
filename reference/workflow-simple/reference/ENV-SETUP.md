# 环境前置（Agent 执行前）

目标：确保在“无现成 Python 环境”时，也能先完成可执行环境初始化。

## 一键初始化（Windows PowerShell）

```powershell
powershell -ExecutionPolicy Bypass -File scripts/bootstrap-env.ps1 -EnvName test
```

默认会执行：

1. 检测 `conda/python`
2. 必要时创建 Conda 环境（默认 `test`）
3. 安装依赖：`requests`、`beautifulsoup4`（可选 `cloudscraper`）
4. 运行 `scripts/test-env.py` 验证环境

## 初始化后运行

```powershell
conda run -n test python scripts/site_search_crawler.py --query 玉米 --topic 玉米 --site people.com.cn --limit 10
```

## 失败兜底

若机器无 `conda` 且无 `python`：

1. 安装 Miniconda（推荐）
2. 重新执行初始化脚本
