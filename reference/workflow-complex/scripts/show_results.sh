#!/usr/bin/env bash
set -euo pipefail

SKILL_ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
OUTPUT_DIR="${OUTPUT_ROOT:-$SKILL_ROOT/output}"
OUTPUT_DIR="${OUTPUT_DIR/#\~/$HOME}"

if [ ! -d "$OUTPUT_DIR" ]; then
  echo "未找到统一结果目录: $OUTPUT_DIR"
  echo "请先运行爬取任务。"
  exit 1
fi

echo "统一结果文件（output/topic/date/source）:"
find "$OUTPUT_DIR" -maxdepth 5 -type f | sort | sed -n '1,300p'
