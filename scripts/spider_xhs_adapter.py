import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel


ROOT_DIR = Path(__file__).resolve().parents[1]
SPIDER_XHS_DIR = ROOT_DIR / "reference" / "workflow-complex" / "scripts" / "Spider_XHS"
SPIDER_XHS_NODE_MODULES = SPIDER_XHS_DIR / "node_modules"

existing_node_path = os.environ.get("NODE_PATH", "").strip()
node_path_items = [str(SPIDER_XHS_NODE_MODULES.resolve())]
if existing_node_path:
    node_path_items.append(existing_node_path)
os.environ["NODE_PATH"] = os.pathsep.join(node_path_items)
os.chdir(SPIDER_XHS_DIR)

if str(SPIDER_XHS_DIR) not in sys.path:
    sys.path.insert(0, str(SPIDER_XHS_DIR))

from apis.xhs_pc_apis import XHS_Apis  # type: ignore  # noqa: E402
import apis.xhs_pc_apis as xhs_pc_apis  # type: ignore  # noqa: E402
import xhs_utils.http_util as xhs_http_util  # type: ignore  # noqa: E402
from xhs_utils.data_util import handle_comment_info, handle_note_info  # type: ignore  # noqa: E402


AUTH_INVALID_EXIT_CODE = 9
AUTH_INVALID_MARKER = "[Spider_XHS][AUTH] COOKIE_INVALID"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Adapter that uses Spider_XHS for XHS L2 crawling")
    parser.add_argument("--keywords", default="", help="comma-separated search keywords")
    parser.add_argument("--max_notes_count", type=int, default=20)
    parser.add_argument("--start-page", type=int, default=1)
    parser.add_argument("--max-pages", type=int, default=1)
    parser.add_argument("--max_comments_count_singlenotes", type=int, default=20)
    parser.add_argument("--save_data_path", required=True)
    parser.add_argument("--cookies", required=True)
    parser.add_argument("--note-urls-file", default="", help="optional jsonl/txt file that contains note urls for comment-only crawling")
    parser.add_argument("--comments-only", action="store_true", help="skip search/detail and fetch comments only from --note-urls-file")
    parser.add_argument("--sleep-sec", type=float, default=0.0)
    parser.add_argument("--request-timeout", type=float, default=0.0)
    parser.add_argument("--sort-type-choice", type=int, default=0)
    parser.add_argument("--note-type", type=int, default=0)
    parser.add_argument("--note-time", type=int, default=0)
    parser.add_argument("--note-range", type=int, default=0)
    parser.add_argument("--pos-distance", type=int, default=0)
    return parser.parse_args()


def split_keywords(raw: str) -> List[str]:
    return [item.strip() for item in str(raw or "").split(",") if item.strip()]


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def configure_request_timeout(timeout_sec: float) -> None:
    value = float(timeout_sec or 0)
    if value <= 0:
        return
    xhs_http_util.REQUEST_TIMEOUT = value
    xhs_pc_apis.REQUEST_TIMEOUT = value


def write_jsonl(path: Path, records: Sequence[Dict]) -> None:
    lines = [json.dumps(item, ensure_ascii=False) for item in records if isinstance(item, dict)]
    content = "\n".join(lines)
    if content:
        content += "\n"
    path.write_text(content, encoding="utf-8")


def load_jsonl(path: Path) -> List[Dict]:
    if not path.exists():
        return []
    records: List[Dict] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            item = line.strip()
            if not item:
                continue
            payload = json.loads(item)
            if isinstance(payload, dict):
                records.append(payload)
    except Exception:
        return []
    return records


def load_note_urls(path: Path) -> List[str]:
    if not path.exists():
        return []
    urls: List[str] = []
    seen: set[str] = set()
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            raw = line.strip()
            if not raw:
                continue
            candidate = ""
            if raw.startswith("{"):
                try:
                    payload = json.loads(raw)
                except Exception:
                    payload = None
                if isinstance(payload, dict):
                    candidate = str(payload.get("note_url", "")).strip() or str(payload.get("url", "")).strip()
                if not candidate:
                    match = re.search(r'"(?:note_url|url)"\s*:\s*"([^"]+)"', raw)
                    if match:
                        candidate = str(match.group(1)).strip()
            else:
                candidate = raw
            if candidate and candidate not in seen:
                seen.add(candidate)
                urls.append(candidate)
    except Exception:
        return []
    return urls


def build_note_url(item: Dict) -> str:
    note_id = str(item.get("id", "")).strip()
    xsec_token = str(item.get("xsec_token", "")).strip()
    if note_id and xsec_token:
        return f"https://www.xiaohongshu.com/explore/{note_id}?xsec_token={xsec_token}"
    return ""


def extract_note_id_from_url(note_url: str) -> str:
    raw = str(note_url or "").strip()
    if not raw:
        return ""
    match = re.search(r"/explore/([^/?#]+)", raw)
    return str(match.group(1)).strip() if match else ""


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def record_text(rec: Dict) -> str:
    parts = [
        str(rec.get("title", "")).strip(),
        str(rec.get("desc", "")).strip(),
        str(rec.get("content", "")).strip(),
        str(rec.get("note_url", "")).strip(),
    ]
    return "\n".join(part for part in parts if part).strip()


def record_key(rec: Dict) -> str:
    for key in ("note_id", "id", "note_url", "url"):
        value = str(rec.get(key, "")).strip()
        if value:
            return value
    return normalize_text(record_text(rec))[:120]


def dedup_records_with_vector(records: Sequence[Dict], threshold: float = 0.92) -> List[Dict]:
    exact_seen: set[str] = set()
    retained: List[Dict] = []
    texts: List[str] = []

    for rec in records:
        if not isinstance(rec, dict):
            continue
        key = record_key(rec)
        if key and key in exact_seen:
            continue
        text = record_text(rec)
        normalized = normalize_text(text)
        if not normalized:
            continue
        if texts:
            corpus = texts + [normalized]
            vectorizer = TfidfVectorizer(
                analyzer="char_wb",
                ngram_range=(2, 4),
                lowercase=True,
                strip_accents="unicode",
                max_features=20000,
                norm="l2",
            )
            matrix = vectorizer.fit_transform(corpus)
            score = float(linear_kernel(matrix[-1], matrix[:-1]).max())
            if score >= threshold:
                continue
        if key:
            exact_seen.add(key)
        texts.append(normalized)
        retained.append(rec)
    return retained


def merge_comment_records(existing: Sequence[Dict], new_records: Sequence[Dict]) -> List[Dict]:
    merged: List[Dict] = []
    seen: set[str] = set()
    for rec in list(existing) + list(new_records):
        if not isinstance(rec, dict):
            continue
        key = (
            str(rec.get("comment_id", "")).strip()
            or str(rec.get("id", "")).strip()
            or f"{str(rec.get('note_id', '')).strip()}|{normalize_text(str(rec.get('content', '')).strip())}"
        )
        if not key or key in seen:
            continue
        seen.add(key)
        merged.append(rec)
    return merged


def collect_search_urls(
    api: XHS_Apis,
    keywords: Sequence[str],
    max_notes_count: int,
    start_page: int,
    max_pages: int,
    cookies: str,
    sleep_sec: float,
    sort_type_choice: int,
    note_type: int,
    note_time: int,
    note_range: int,
    pos_distance: int,
) -> List[Tuple[str, str]]:
    seen: set[str] = set()
    collected: List[Tuple[str, str]] = []
    target = max(1, int(max_notes_count))
    first_page = max(1, int(start_page))
    page_budget = max(1, int(max_pages))
    for keyword in keywords:
        exhausted = False
        for page in range(first_page, first_page + page_budget):
            remaining = target - len(collected)
            if remaining <= 0:
                break
            success, msg, res_json = api.search_note(
                keyword,
                cookies,
                page=page,
                sort_type_choice=sort_type_choice,
                note_type=note_type,
                note_time=note_time,
                note_range=note_range,
                pos_distance=pos_distance,
            )
            if not success:
                print(f"[Spider_XHS] search failed for keyword={keyword} page={page}: {msg}", file=sys.stderr)
                exhausted = True
                break
            data = (res_json or {}).get("data") or {}
            notes = data.get("items") or []
            for item in notes:
                if not isinstance(item, dict) or str(item.get("model_type", "")).strip() != "note":
                    continue
                url = build_note_url(item)
                if not url or url in seen:
                    continue
                seen.add(url)
                collected.append((keyword, url))
                if len(collected) >= target:
                    break
            has_more = bool(data.get("has_more", False))
            if sleep_sec > 0:
                time.sleep(sleep_sec)
            if len(collected) >= target or not has_more:
                exhausted = not has_more
                break
        if len(collected) >= target or exhausted:
            if len(collected) >= target:
                break
    return collected


def fetch_note_detail(api: XHS_Apis, note_url: str, cookies: str) -> Dict:
    success, msg, note_info = api.get_note_info(note_url, cookies)
    if not success:
        raise RuntimeError(str(msg))
    data = ((note_info or {}).get("data") or {}).get("items") or []
    if not data:
        raise RuntimeError("note detail response missing items")
    detail = dict(data[0])
    detail.setdefault("url", note_url)
    normalized = handle_note_info(detail)
    normalized["url"] = note_url
    normalized["note_url"] = note_url
    normalized["crawl_time"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    return normalized


def fetch_note_comments(api: XHS_Apis, note_url: str, cookies: str, limit: int) -> List[Dict]:
    if int(limit) <= 0:
        return []
    try:
        success, msg, comments = api.get_note_all_comment(note_url, cookies)
    except Exception as exc:
        print(f"[Spider_XHS] comment fetch failed for note={note_url}: {exc}", file=sys.stderr)
        return []
    if not success:
        print(f"[Spider_XHS] comment fetch failed for note={note_url}: {msg}", file=sys.stderr)
        return []
    normalized: List[Dict] = []
    note_id = extract_note_id_from_url(note_url)
    for item in comments[: max(0, int(limit))]:
        if not isinstance(item, dict):
            continue
        if note_id and "note_id" not in item:
            item["note_id"] = note_id
        if note_url and "note_url" not in item:
            item["note_url"] = note_url
        try:
            rec = handle_comment_info(item)
        except Exception:
            continue
        rec["crawl_time"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        normalized.append(rec)
    return normalized


def check_cookie_valid(api: XHS_Apis, cookies: str) -> Tuple[bool, str]:
    checks = [
        ("selfinfo_v2", api.get_user_self_info2),
        ("selfinfo_v1", api.get_user_self_info),
    ]
    errors: List[str] = []
    for name, func in checks:
        try:
            success, msg, res_json = func(cookies)
        except Exception as exc:
            errors.append(f"{name}: {exc}")
            continue
        if success:
            data = (res_json or {}).get("data")
            if isinstance(data, dict) and data:
                return True, ""
            errors.append(f"{name}: empty data")
            continue
        rendered = str(msg or "").strip() or "unknown error"
        errors.append(f"{name}: {rendered}")
    reason = " | ".join(errors) if errors else "login state check failed"
    return False, reason


def main() -> int:
    args = parse_args()
    if not SPIDER_XHS_DIR.exists():
        print(f"Spider_XHS repo not found: {SPIDER_XHS_DIR}", file=sys.stderr)
        return 2
    keywords = split_keywords(args.keywords)
    if not keywords and not args.comments_only:
        print("No keywords provided", file=sys.stderr)
        return 2

    save_dir = Path(args.save_data_path).resolve()
    ensure_dir(save_dir)
    configure_request_timeout(args.request_timeout)
    content_path = save_dir / "search_contents.jsonl"
    comments_path = save_dir / "search_comments.jsonl"
    existing_contents = load_jsonl(content_path)
    existing_comments = load_jsonl(comments_path)
    existing_urls = {
        str(rec.get("note_url", "")).strip() or str(rec.get("url", "")).strip()
        for rec in existing_contents
        if isinstance(rec, dict)
    }

    api = XHS_Apis()
    cookie_ok, cookie_reason = check_cookie_valid(api, args.cookies)
    if not cookie_ok:
        print(
            f"{AUTH_INVALID_MARKER}: {cookie_reason}. "
            "Please login to Xiaohongshu manually and provide a fresh cookie.",
            file=sys.stderr,
        )
        return AUTH_INVALID_EXIT_CODE

    note_pairs: List[Tuple[str, str]] = []
    if args.comments_only:
        note_urls_file = Path(str(args.note_urls_file or "")).expanduser()
        if not str(note_urls_file):
            print("--comments-only requires --note-urls-file", file=sys.stderr)
            return 2
        note_urls = load_note_urls(note_urls_file)
        note_pairs = [("comment_only", note_url) for note_url in note_urls if note_url]
    else:
        note_pairs = collect_search_urls(
            api=api,
            keywords=keywords,
            max_notes_count=args.max_notes_count,
            start_page=args.start_page,
            max_pages=args.max_pages,
            cookies=args.cookies,
            sleep_sec=args.sleep_sec,
            sort_type_choice=args.sort_type_choice,
            note_type=args.note_type,
            note_time=args.note_time,
            note_range=args.note_range,
            pos_distance=args.pos_distance,
        )
        note_pairs = [(keyword, note_url) for keyword, note_url in note_pairs if note_url not in existing_urls]

    content_records: List[Dict] = list(existing_contents)
    comment_records: List[Dict] = list(existing_comments)
    total = len(note_pairs)
    for idx, (keyword, note_url) in enumerate(note_pairs, start=1):
        if not args.comments_only:
            try:
                content = fetch_note_detail(api, note_url, args.cookies)
                content["source_keyword"] = keyword
                content_records.append(content)
            except Exception as exc:
                print(f"[Spider_XHS] detail failed ({idx}/{total}): {note_url} -> {exc}", file=sys.stderr)
                continue
        comments = fetch_note_comments(api, note_url, args.cookies, args.max_comments_count_singlenotes)
        comment_records.extend(comments)
        if args.sleep_sec > 0:
            time.sleep(args.sleep_sec)

    content_records = dedup_records_with_vector(content_records, threshold=0.92)
    retained_note_ids = {
        str(rec.get("note_id", "")).strip() or str(rec.get("id", "")).strip()
        for rec in content_records
        if isinstance(rec, dict)
    }
    comment_records = merge_comment_records(existing_comments, comment_records)
    comment_records = [
        rec for rec in comment_records
        if isinstance(rec, dict)
        and ((str(rec.get("note_id", "")).strip() in retained_note_ids) if retained_note_ids else True)
    ]

    write_jsonl(save_dir / "search_contents.jsonl", content_records)
    write_jsonl(save_dir / "search_comments.jsonl", comment_records)
    if args.comments_only:
        print(f"[Spider_XHS] Comment crawl finished: notes={len(note_pairs)}, comments={len(comment_records)}")
    else:
        print(f"[Spider_XHS] Crawled successfully: {len(content_records)} / {max(1, int(args.max_notes_count))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
