#!/usr/bin/env bash
set -euo pipefail

ENV_NAME="${1:-test}"
if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  echo "Usage: bash scripts/bootstrap-env.sh [env_name]"
  exit 0
fi

has_cmd() {
  command -v "$1" >/dev/null 2>&1
}

echo "[1/4] 检测 Python/Conda..."

HAS_CONDA=0
if has_cmd conda; then
  HAS_CONDA=1
fi

PYTHON_EXE=""
if [[ $HAS_CONDA -eq 1 ]]; then
  if conda run -n "$ENV_NAME" python -V >/dev/null 2>&1; then
    PYTHON_EXE="conda run -n $ENV_NAME python"
  fi
fi

if [[ -z "$PYTHON_EXE" ]]; then
  if has_cmd python3; then
    PYTHON_EXE="python3"
  elif has_cmd python; then
    PYTHON_EXE="python"
  fi
fi

if [[ -z "$PYTHON_EXE" && $HAS_CONDA -eq 1 ]]; then
  echo "[2/4] 创建 Conda 环境: $ENV_NAME"
  conda create -n "$ENV_NAME" python=3.11 -y
  PYTHON_EXE="conda run -n $ENV_NAME python"
fi

if [[ -z "$PYTHON_EXE" ]]; then
  echo "未检测到 Python。请先安装 Miniconda 或 Python 3.10+。"
  exit 1
fi

echo "Python: $PYTHON_EXE"
echo "[3/4] 安装依赖..."

# shellcheck disable=SC2086
$PYTHON_EXE -m pip install --upgrade pip
# shellcheck disable=SC2086
$PYTHON_EXE -m pip install requests beautifulsoup4 aiohttp aiofiles tqdm
# 可选增强反爬，不强制失败
# shellcheck disable=SC2086
$PYTHON_EXE -m pip install cloudscraper || true

echo "[4/4] 运行环境验证..."
# shellcheck disable=SC2086
$PYTHON_EXE scripts/test-env.py

echo
echo "环境初始化完成。"
echo "示例："
if [[ $HAS_CONDA -eq 1 ]]; then
  echo "  conda run -n $ENV_NAME python scripts/site_search_crawler.py --query 玉米 --topic 玉米 --site people.com.cn --limit 10 --output-root ../../output"
  echo "  conda run -n $ENV_NAME python ../../scripts/run_by_source.py --query 玉米 --topic 玉米 --sources people.com.cn,cctv.com,chinanews.com.cn --output-root ../../output --continue-on-error"
else
  if has_cmd python3; then
    PY="python3"
  else
    PY="python"
  fi
  echo "  $PY scripts/site_search_crawler.py --query 玉米 --topic 玉米 --site people.com.cn --limit 10 --output-root ../../output"
  echo "  $PY ../../scripts/run_by_source.py --query 玉米 --topic 玉米 --sources people.com.cn,cctv.com,chinanews.com.cn --output-root ../../output --continue-on-error"
fi
