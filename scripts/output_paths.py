"""Output path construction — single source of truth for all path patterns.

Centralises path-building functions previously scattered across
``output_overview.py`` and ``pipeline.py``.

Path patterns::

    {output_root}/
        _state/{topic}-{source}-{window_label}-seen-urls.txt     # L1 dedup state
        {topic}-topic-summary.json                                # topic-level summary
        {topic}-{source}/
            raw/{window_label}/                                   # L2 raw crawl output
            processed/{window_label}/                             # L2 after dedup/normalise
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional


def sanitize_path_part(name: str) -> str:
    """Replace filesystem-unsafe characters with underscores."""
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", (name or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned or "unknown"


# ── file / directory name helpers ─────────────────────────────────────────


def build_topic_source_dir_name(topic: str, source: str) -> str:
    """Directory name for a (topic, source) pair, e.g. ``玉米-people.com.cn``."""
    return f"{sanitize_path_part(topic)}-{sanitize_path_part(source)}"


def build_topic_summary_file_name(topic: str) -> str:
    """File name for the topic-level summary JSON, e.g. ``玉米-topic-summary.json``."""
    return f"{sanitize_path_part(topic)}-topic-summary.json"


# ── resolved path builders (produce ``Path`` objects) ─────────────────────


def resolve_output_dir(
    topic: str,
    output_root: str = "",
    output_subdir: str = "",
) -> Path:
    """Resolve the output directory for a topic.

    * ``output_subdir`` present → ``{root}/{topic}-{source}`` (source = last
      component of subdir)
    * otherwise → ``{root}/{topic}``
    """
    base = Path(output_root) if output_root else Path.cwd()
    if output_subdir:
        parts = [part for part in Path(output_subdir).parts if part not in ("", ".", "..")]
        source = parts[-1] if parts else output_subdir
        return base / build_topic_source_dir_name(topic, source)
    return base / sanitize_path_part(topic)


def build_classified_output_dir(output_root: Path, topic: str, category: str, source: str) -> Path:
    """Output root for a classified (topic, source) pair.

    ``category`` is accepted for interface consistency but does **not** appear
    in the path — the directory name is ``{topic}-{source}``.
    """
    return output_root / build_topic_source_dir_name(topic, source)


def build_topic_summary_path(output_root: Path, topic: str) -> Path:
    """Full path to the topic-level summary JSON."""
    return output_root / build_topic_summary_file_name(topic)


def build_l2_raw_dir(source_output_dir: Path, window_label: str) -> Path:
    """L2 raw crawl output directory for a single window."""
    return source_output_dir / "raw" / sanitize_path_part(window_label)


def build_l2_processed_dir(source_output_dir: Path, window_label: str) -> Path:
    """L2 processed (deduped/normalised) output directory for a single window."""
    return source_output_dir / "processed" / sanitize_path_part(window_label)


def build_l1_seen_urls_file(
    out_root: Path,
    topic: str,
    category: str,
    source: str,
    window_label: str,
) -> str:
    """Path to the L1 seen-URLs dedup state file (inside ``_state/``)."""
    state_dir = out_root / "_state"
    state_dir.mkdir(parents=True, exist_ok=True)
    file_name = (
        f"{build_topic_source_dir_name(topic, source)}-"
        f"{sanitize_path_part(window_label)}-seen-urls.txt"
    )
    return str((state_dir / file_name).resolve())
