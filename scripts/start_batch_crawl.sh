#!/usr/bin/env bash
set -euo pipefail

TOPICS_FILE="config/topics.txt"
PARAMS_FILE="config/run_by_source.params.json"
SOURCES=""
OUTPUT_ROOT=""
SOURCE_CONFIG=""
SLEEP_SEC=1
DRY_RUN=0
USE_UV="${CRAWLER_USE_UV:-1}"
UV_PROJECT="${CRAWLER_UV_PROJECT:-}"
CONDA_ENV="${CRAWLER_CONDA_ENV:-}"
VENV_PATH="${CRAWLER_VENV:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
RUNNER_PATH="$SCRIPT_DIR/run_multi_topics.py"

usage() {
  cat <<'EOF'
Usage: scripts/start_batch_crawl.sh [options]

Options:
  --topics-file PATH
  --params-file PATH
  --sources CSV
  --output-root PATH
  --source-config PATH
  --sleep-sec N
  --uv-project PATH
  --no-uv
  --conda-env NAME
  --venv PATH
  --dry-run
  -h, --help
EOF
}

resolve_project_path() {
  local path_value="${1:-}"
  if [[ -z "$path_value" ]]; then
    printf '%s' ""
    return 0
  fi
  if [[ "$path_value" = /* ]]; then
    printf '%s' "$path_value"
  else
    printf '%s' "$PROJECT_ROOT/$path_value"
  fi
}

get_python_command() {
  if [[ -n "${CRAWLER_PYTHON:-}" ]]; then
    printf '%s\n' "$CRAWLER_PYTHON"
    return 0
  fi

  if [[ -x "$PROJECT_ROOT/.venv/bin/python" ]]; then
    printf '%s\n' "$PROJECT_ROOT/.venv/bin/python"
    return 0
  fi

  local nested_venv
  nested_venv="$(find "$PROJECT_ROOT" -path '*/.venv/bin/python' -type f 2>/dev/null | head -n 1 || true)"
  if [[ -n "$nested_venv" ]]; then
    printf '%s\n' "$nested_venv"
    return 0
  fi

  if command -v python3 >/dev/null 2>&1; then
    command -v python3
    return 0
  fi

  if command -v python >/dev/null 2>&1; then
    command -v python
    return 0
  fi

  echo "Python was not found. Set CRAWLER_PYTHON or install python3/python." >&2
  return 1
}

conda_env_exists() {
  local env_name="${1:-}"
  [[ -n "$env_name" ]] || return 1
  command -v conda >/dev/null 2>&1 || return 1
  conda run -n "$env_name" python -V >/dev/null 2>&1
}

resolve_uv_project() {
  local raw_path="${1:-}"
  local resolved_path
  [[ -n "$raw_path" ]] || return 1
  resolved_path="$(resolve_project_path "$raw_path")"
  [[ -f "$resolved_path/pyproject.toml" ]] || return 1
  printf '%s\n' "$resolved_path"
}

resolve_venv_python() {
  local raw_path="${1:-}"
  local resolved_path
  [[ -n "$raw_path" ]] || return 1
  resolved_path="$(resolve_project_path "$raw_path")"

  if [[ -x "$resolved_path/bin/python" ]]; then
    printf '%s\n' "$resolved_path/bin/python"
    return 0
  fi
  if [[ -x "$resolved_path/Scripts/python.exe" ]]; then
    printf '%s\n' "$resolved_path/Scripts/python.exe"
    return 0
  fi
  if [[ -x "$resolved_path" ]]; then
    printf '%s\n' "$resolved_path"
    return 0
  fi
  return 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --topics-file)
      TOPICS_FILE="${2:?missing value for --topics-file}"
      shift 2
      ;;
    --params-file)
      PARAMS_FILE="${2:?missing value for --params-file}"
      shift 2
      ;;
    --sources)
      SOURCES="${2:?missing value for --sources}"
      shift 2
      ;;
    --output-root)
      OUTPUT_ROOT="${2:?missing value for --output-root}"
      shift 2
      ;;
    --source-config)
      SOURCE_CONFIG="${2:?missing value for --source-config}"
      shift 2
      ;;
    --sleep-sec)
      SLEEP_SEC="${2:?missing value for --sleep-sec}"
      shift 2
      ;;
    --uv-project)
      UV_PROJECT="${2:?missing value for --uv-project}"
      shift 2
      ;;
    --no-uv)
      USE_UV=0
      shift
      ;;
    --conda-env)
      CONDA_ENV="${2:?missing value for --conda-env}"
      shift 2
      ;;
    --venv)
      VENV_PATH="${2:?missing value for --venv}"
      shift 2
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

RESOLVED_TOPICS_FILE="$(resolve_project_path "$TOPICS_FILE")"
RESOLVED_PARAMS_FILE="$(resolve_project_path "$PARAMS_FILE")"
RESOLVED_OUTPUT_ROOT="$(resolve_project_path "$OUTPUT_ROOT")"
RESOLVED_SOURCE_CONFIG="$(resolve_project_path "$SOURCE_CONFIG")"

[[ -f "$RUNNER_PATH" ]] || { echo "Runner script not found: $RUNNER_PATH" >&2; exit 1; }
[[ -f "$RESOLVED_TOPICS_FILE" ]] || { echo "Topics file not found: $RESOLVED_TOPICS_FILE" >&2; exit 1; }
[[ -f "$RESOLVED_PARAMS_FILE" ]] || { echo "Params file not found: $RESOLVED_PARAMS_FILE" >&2; exit 1; }

RUN_PREFIX=()
PYTHON_CMD=""
ENV_LABEL=""
UV_PROJECT_RESOLVED=""

if [[ "$USE_UV" != "0" ]]; then
  if [[ -n "$UV_PROJECT" ]]; then
    UV_PROJECT_RESOLVED="$(resolve_uv_project "$UV_PROJECT")" || {
      echo "uv project not found or missing pyproject.toml: $UV_PROJECT" >&2
      exit 1
    }
  elif [[ -f "$PROJECT_ROOT/pyproject.toml" ]]; then
    UV_PROJECT_RESOLVED="$PROJECT_ROOT"
  elif [[ -f "$PROJECT_ROOT/reference/workflow-complex/scripts/MediaCrawler/pyproject.toml" ]]; then
    UV_PROJECT_RESOLVED="$PROJECT_ROOT/reference/workflow-complex/scripts/MediaCrawler"
  fi
fi

if [[ -n "$UV_PROJECT_RESOLVED" ]]; then
  command -v uv >/dev/null 2>&1 || {
    echo "uv was not found. Install uv or use --no-uv." >&2
    exit 1
  }
  RUN_PREFIX=(uv run --project "$UV_PROJECT_RESOLVED")
  PYTHON_CMD="python"
  ENV_LABEL="uv:$UV_PROJECT_RESOLVED"
elif [[ -n "$CONDA_ENV" ]]; then
  conda_env_exists "$CONDA_ENV" || {
    echo "Conda env not available: $CONDA_ENV" >&2
    exit 1
  }
  RUN_PREFIX=(conda run -n "$CONDA_ENV")
  PYTHON_CMD="python"
  ENV_LABEL="conda:$CONDA_ENV"
elif [[ -n "$VENV_PATH" ]]; then
  PYTHON_CMD="$(resolve_venv_python "$VENV_PATH")" || {
    echo "Venv python not found from: $VENV_PATH" >&2
    exit 1
  }
  ENV_LABEL="venv:$PYTHON_CMD"
elif [[ -n "${VIRTUAL_ENV:-}" ]] && [[ -x "${VIRTUAL_ENV}/bin/python" ]]; then
  PYTHON_CMD="${VIRTUAL_ENV}/bin/python"
  ENV_LABEL="active-venv:$VIRTUAL_ENV"
elif [[ -n "${CONDA_DEFAULT_ENV:-}" ]] && conda_env_exists "$CONDA_DEFAULT_ENV"; then
  RUN_PREFIX=(conda run -n "$CONDA_DEFAULT_ENV")
  PYTHON_CMD="python"
  ENV_LABEL="active-conda:$CONDA_DEFAULT_ENV"
elif conda_env_exists "crawler"; then
  RUN_PREFIX=(conda run -n crawler)
  PYTHON_CMD="python"
  ENV_LABEL="conda:crawler"
elif conda_env_exists "test"; then
  RUN_PREFIX=(conda run -n test)
  PYTHON_CMD="python"
  ENV_LABEL="conda:test"
else
  PYTHON_CMD="$(get_python_command)"
  ENV_LABEL="python:$PYTHON_CMD"
fi

ARGS=(
  "$RUNNER_PATH"
  "--params-file" "$RESOLVED_PARAMS_FILE"
  "--topics-file" "$RESOLVED_TOPICS_FILE"
  "--sleep-sec" "$SLEEP_SEC"
)

if [[ -n "$SOURCES" ]]; then
  ARGS+=("--sources" "$SOURCES")
fi
if [[ -n "$RESOLVED_OUTPUT_ROOT" ]]; then
  ARGS+=("--output-root" "$RESOLVED_OUTPUT_ROOT")
fi
if [[ -n "$RESOLVED_SOURCE_CONFIG" ]]; then
  ARGS+=("--source-config" "$RESOLVED_SOURCE_CONFIG")
fi
if [[ "$DRY_RUN" -eq 1 ]]; then
  ARGS+=("--dry-run")
fi

echo "Project root : $PROJECT_ROOT"
echo "Environment  : $ENV_LABEL"
if [[ ${#RUN_PREFIX[@]} -gt 0 ]]; then
  echo "Python       : ${RUN_PREFIX[*]} $PYTHON_CMD"
else
  echo "Python       : $PYTHON_CMD"
fi
echo "Topics file  : $RESOLVED_TOPICS_FILE"
echo "Params file  : $RESOLVED_PARAMS_FILE"
if [[ -n "$RESOLVED_OUTPUT_ROOT" ]]; then
  echo "Output root  : $RESOLVED_OUTPUT_ROOT"
fi
if [[ -n "$RESOLVED_SOURCE_CONFIG" ]]; then
  echo "Source config: $RESOLVED_SOURCE_CONFIG"
fi
echo

if [[ ${#RUN_PREFIX[@]} -gt 0 ]]; then
  "${RUN_PREFIX[@]}" "$PYTHON_CMD" "${ARGS[@]}"
else
  "$PYTHON_CMD" "${ARGS[@]}"
fi
