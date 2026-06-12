"""Pipeline orchestration utilities — shared helpers for the crawler router."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from scripts.output_paths import (
    build_topic_source_dir_name,
    build_topic_summary_file_name,
    build_topic_summary_path,
    sanitize_path_part,
)

ROOT_DIR = Path(__file__).resolve().parents[1]


def default_output_root() -> Path:
    return Path.cwd()


def default_source_cookie_file(source: str) -> Path:
    skill_root = Path(__file__).resolve().parents[1]
    return skill_root / "config" / "cookies" / f"{sanitize_path_part(source)}.txt"


def load_source_config(path: str) -> dict[str, Any]:
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"source-config file does not exist: {path}")
    data = json.loads(p.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def load_params_file(path: str) -> dict[str, Any]:
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"params file does not exist: {path}")
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("params file must be a JSON object")
    return data


def collect_cli_dests(parser: argparse.ArgumentParser, argv: list[str]) -> set[str]:
    cli_dests: set[str] = set()
    option_map: dict[str, str] = {}
    for action in parser._actions:
        for opt in action.option_strings:
            option_map[opt] = action.dest

    for token in argv:
        if not token.startswith("--"):
            continue
        option = token.split("=", 1)[0]
        dest = option_map.get(option)
        if dest:
            cli_dests.add(dest)
    return cli_dests


def apply_params_file(args: argparse.Namespace, params: dict[str, Any], cli_dests: set[str]) -> argparse.Namespace:
    for key, value in params.items():
        if not hasattr(args, key):
            continue
        if key in cli_dests or key == "params_file":
            continue
        setattr(args, key, value)
    return args


def refresh_l2_processed_dir(raw_dir: Path, processed_dir: Path) -> None:
    if processed_dir.exists():
        shutil.rmtree(processed_dir, ignore_errors=True)
    processed_dir.parent.mkdir(parents=True, exist_ok=True)
    if raw_dir.exists():
        shutil.copytree(raw_dir, processed_dir)
    else:
        processed_dir.mkdir(parents=True, exist_ok=True)


def write_topic_summary(
    output_root: Path,
    topic: str,
    source_results: list[dict[str, Any]],
    success_count: int,
    failed_count: int,
) -> Path:
    output_root.mkdir(parents=True, exist_ok=True)
    summary_path = build_topic_summary_path(output_root, topic)
    summary = {
        "topic": topic,
        "topicPath": str(output_root.resolve()),
        "updatedAt": datetime.now().isoformat(timespec="seconds"),
        "sourceCount": len(source_results),
        "succeeded": int(success_count),
        "failed": int(failed_count),
        "sources": source_results,
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary_path


def set_cli_arg(cmd: list[str], flag: str, value: str) -> list[str]:
    updated = list(cmd)
    for i, token in enumerate(updated):
        if token == flag:
            if i + 1 < len(updated):
                updated[i + 1] = value
            else:
                updated.append(value)
            return updated
    updated.extend([flag, value])
    return updated


def set_cli_flag(cmd: list[str], flag: str, enabled: bool) -> list[str]:
    updated = [token for token in cmd if token != flag]
    if enabled:
        updated.append(flag)
    return updated


def parse_iso_date(raw: str) -> date:
    return datetime.strptime(raw, "%Y-%m-%d").date()


def build_time_windows(
    start_raw: str,
    end_raw: str,
    window_days: int,
    recent_first: bool = False,
) -> list[tuple[date | None, date | None]]:
    if not start_raw or not end_raw:
        return [(None, None)]

    start_day = parse_iso_date(start_raw)
    end_day = parse_iso_date(end_raw)
    if start_day > end_day:
        raise ValueError(f"window-start-date ({start_raw}) must be <= window-end-date ({end_raw})")

    step = max(1, window_days)
    windows: list[tuple[date | None, date | None]] = []
    cur = start_day
    while cur <= end_day:
        cur_end = min(end_day, cur + timedelta(days=step - 1))
        windows.append((cur, cur_end))
        cur = cur_end + timedelta(days=1)
    if recent_first:
        windows.reverse()
    return windows


def render_window_label(start_day: date | None, end_day: date | None) -> str:
    if start_day is None or end_day is None:
        return "ALL_TIME"
    if start_day == end_day:
        return start_day.isoformat()
    return f"{start_day.isoformat()}_to_{end_day.isoformat()}"


def augment_query_by_window(query: str, start_day: date | None, end_day: date | None) -> str:
    if start_day is None or end_day is None:
        return query
    if start_day == end_day:
        return f"{query} {start_day.isoformat()}"
    return f"{query} {start_day.isoformat()} {end_day.isoformat()}"


def run_and_echo(cmd: list[str], cwd: str | None, interactive: bool = False) -> tuple[int, str]:
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    if interactive:
        res = subprocess.run(cmd, cwd=cwd, env=env)
        return res.returncode, ""
    res = subprocess.run(
        cmd,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.stdout:
        print(res.stdout.rstrip())
    if res.stderr:
        print(res.stderr.rstrip(), file=sys.stderr)
    return res.returncode, f"{res.stdout}\n{res.stderr}"


def parse_l1_success_count(output: str) -> int:
    patterns = [
        r"Crawled successfully:\s*(\d+)\s*/\s*(\d+)",
        r"(\d+)\s*/\s*(\d+)",
    ]
    for pat in patterns:
        m = re.search(pat, output, flags=re.IGNORECASE)
        if m:
            return int(m.group(1))
    return 0


def is_l2_empty_window_output(output: str) -> bool:
    text = (output or "").strip()
    if not text:
        return False
    markers = (
        "这里还没有内容",
        "cards': []",
        '"cards": []',
        "no content",
        "empty cards",
    )
    lowered = text.lower()
    return any(marker in text for marker in markers) or any(marker in lowered for marker in ("no content", "empty cards"))


def load_json_records(path: Path) -> list[dict[str, Any]]:
    if not path.exists() or not path.is_file():
        return []
    suffix = path.suffix.lower()
    records: list[dict[str, Any]] = []
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return records

    if suffix == ".jsonl":
        for line in raw.splitlines():
            item = line.strip()
            if not item:
                continue
            try:
                payload = json.loads(item)
            except Exception:
                continue
            if isinstance(payload, dict):
                records.append(payload)
        return records

    if suffix == ".json":
        try:
            payload = json.loads(raw)
        except Exception:
            return records
        if isinstance(payload, dict):
            records.append(payload)
        elif isinstance(payload, list):
            records.extend(item for item in payload if isinstance(item, dict))
    return records


def write_json_records(path: Path, records: list[dict[str, Any]]) -> None:
    suffix = path.suffix.lower()
    safe_records = [item for item in records if isinstance(item, dict)]
    if suffix == ".jsonl":
        lines = [json.dumps(item, ensure_ascii=False) for item in safe_records]
        content = "\n".join(lines)
        if content:
            content += "\n"
        path.write_text(content, encoding="utf-8")
        return

    if suffix == ".json":
        if len(safe_records) == 1:
            payload: Any = safe_records[0]
        else:
            payload = safe_records
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return

    path.write_text(json.dumps(safe_records, ensure_ascii=False, indent=2), encoding="utf-8")
