"""Validate only explicitly reviewed articles; never approve the market/report bundle."""
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
import re
import argparse
import copy
import json

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ("source_read", "facts_verified", "chronology", "fact_analysis_separation", "limitations")


def validate_display_config(news, config):
    """Validate optional reader-facing metadata without changing audit evidence."""
    errors = []
    items = config.get("items") if isinstance(config, dict) else None
    if not isinstance(items, dict):
        return ["news display items must be an object"]
    expected = {article.get("id") for article in news.get("articles", []) if isinstance(article, dict)}
    if set(items) != expected:
        errors.append("news display ids must match current verified articles")
    for article_id, item in items.items():
        prefix = f"news-display[{article_id}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix}: object required")
            continue
        if item.get("primary_page") not in {"world", "japan"}:
            errors.append(f"{prefix}: primary_page must be world or japan")
        priority = item.get("priority")
        if not isinstance(priority, int) or isinstance(priority, bool) or not 0 <= priority <= 100:
            errors.append(f"{prefix}: priority must be an integer from 0 to 100")
        points = item.get("attention_points", [])
        if not isinstance(points, list) or len(points) > 3:
            errors.append(f"{prefix}: attention_points must be a list of at most three items")
            continue
        for point in points:
            if (
                not isinstance(point, str)
                or not point.strip()
                or len(point) > 240
                or "�" in point
                or any(token in point.lower() for token in ("[object object]", "undefined", "null", "nan"))
                or any(ord(char) < 32 and char not in "\n\t" for char in point)
            ):
                errors.append(f"{prefix}: unreadable attention point")
    return errors


def validate(news):
    errors = []
    if not isinstance(news, dict):
        return ["news must be an object"]
    try:
        day = datetime.strptime(news["report_date"], "%Y-%m-%d").date()
        updated = datetime.fromisoformat(news["updated_at"])
        retrospective = news.get("edition") == "retrospective"
        if updated.utcoffset() is None:
            errors.append("updated_at must have timezone")
        elif retrospective:
            if updated.date() < day or news.get("collected_at") != news["updated_at"] or news.get("original_as_of_status") != "not_reconstructed":
                errors.append("retrospective edition requires actual collection timestamp and no reconstructed as-of claim")
        elif updated.date() != day:
            errors.append("updated_at must match report_date for live editions")
    except (KeyError, ValueError, TypeError):
        return ["invalid report_date or updated_at"]
    if news.get("edition", "live") not in {"live", "retrospective"}:
        errors.append("unknown news edition")
    if news.get("publication_mode") != "verified_news":
        errors.append("publication_mode must be verified_news")
    if news.get("coverage_status") != "partial":
        errors.append("this feed must disclose partial coverage")
    if not isinstance(news.get("coverage_note"), str) or not news["coverage_note"].strip():
        errors.append("coverage_note required")
    articles = news.get("articles")
    if not isinstance(articles, list) or not articles:
        return errors + ["at least one verified article required"]
    ids = set()
    for i, article in enumerate(articles):
        prefix = f"articles[{i}]"
        if not isinstance(article, dict):
            errors.append(f"{prefix}: object required")
            continue
        for key in ("id", "title", "fact", "analysis", "limitations", "publisher"):
            if not isinstance(article.get(key), str) or not article[key].strip():
                errors.append(f"{prefix}: {key} required")
        if isinstance(article.get("id"), str) and article["id"] in ids:
            errors.append(f"{prefix}: duplicate id")
        if isinstance(article.get("id"), str):
            ids.add(article["id"])
        if article.get("verification_status") != "PASS":
            errors.append(f"{prefix}: article verification must PASS")
        if article.get("source_type") != "primary":
            errors.append(f"{prefix}: primary source required")
        for key in ("source_url", "verification_url"):
            url = urlparse(str(article.get(key, "")))
            if url.scheme != "https" or not url.hostname or url.username:
                errors.append(f"{prefix}: safe HTTPS {key} required")
        try:
            published = datetime.strptime(article["published_date"], "%Y-%m-%d").date()
            checked = datetime.fromisoformat(article["verified_at"])
            if published > day or checked.utcoffset() is None or checked > updated or checked.date() < published:
                errors.append(f"{prefix}: invalid chronology")
        except (KeyError, TypeError, ValueError):
            errors.append(f"{prefix}: dates required")
        evidence = article.get("verification", {})
        for check in CHECKS:
            entry = evidence.get(check, {}) if isinstance(evidence, dict) else {}
            if not isinstance(entry, dict) or entry.get("status") != "PASS" or not isinstance(entry.get("evidence"), str) or not entry["evidence"].strip():
                errors.append(f"{prefix}: evidence required for {check}")
        if article.get("market_reaction_status") != "unverified" or article.get("market_reaction") != "未確認":
            errors.append(f"{prefix}: this fact-only feed must not assert market reaction")
    return errors


def partition_verified_articles(news):
    """Return safe articles without letting one bad item block unrelated facts.

    Feed-level chronology and disclosure errors still block the entire unit.
    Rejected article details are returned for an explicit exclusion audit.
    """
    articles = news.get("articles", []) if isinstance(news, dict) else []
    if not isinstance(articles, list):
        return [], [], ["articles must be a list"]
    accepted, rejected, feed_errors = [], [], set()
    seen = set()
    for article in articles:
        candidate = dict(news)
        candidate["articles"] = [article]
        try:
            errors = validate(candidate)
        except (ValueError, TypeError, AttributeError):
            errors = ["articles[0]: malformed metadata"]
        if isinstance(article, dict) and isinstance(article.get("id"), str) and article["id"] in seen:
            errors.append("articles[0]: duplicate id")
        item_errors = [error for error in errors if error.startswith("articles[0]")]
        feed_errors.update(error for error in errors if not error.startswith("articles[0]"))
        if item_errors:
            rejected.append({
                "id": article.get("id") if isinstance(article, dict) else None,
                "reasons": item_errors,
            })
        else:
            accepted.append(article)
            seen.add(article["id"])
    return accepted, rejected, sorted(feed_errors)


def sanitized_feed(news):
    accepted, rejected, feed_errors = partition_verified_articles(news)
    if feed_errors:
        return None, feed_errors
    if not accepted:
        return None, ["at least one verified article required after exclusions"]
    result = copy.deepcopy(news)
    result["articles"] = accepted
    if rejected:
        result["excluded_articles"] = rejected
        result["coverage_note"] = (
            str(result.get("coverage_note", "")).rstrip("。")
            + f"。検証不合格{len(rejected)}件を除外し、確認済み{len(accepted)}件のみ掲載。"
        )
    return result, []


def display_for_feed(feed, source, root, current):
    """Keep editorial labels only for the exact articles they describe."""
    candidate = source / "news-display.json"
    saved = root / "data/news-display.json"
    path = candidate if candidate.is_file() else saved
    try:
        config = json.loads(path.read_text()).get("items", {})
    except (OSError, ValueError, AttributeError):
        config = {}
    items = {}
    for article in feed["articles"]:
        key = article["id"]
        meta = config.get(key) if isinstance(config, dict) else None
        if path == saved and article not in current["articles"]:
            meta = None
        if validate_display_config({"articles": [article]}, {"items": {key: meta}}):
            domestic = article["publisher"] in {"日本銀行", "総務省統計局", "日本取引所グループ", "東京証券取引所"} or re.search(
                r"[（(]\d{3}[0-9A-Z][）)]", article["title"])
            meta = {"primary_page": "japan" if domestic else "world", "priority": 50}
        items[key] = meta
    return {"updated_at": feed["updated_at"], "items": items}


def validate_collection(root):
    """Validate indexed news archives without asserting complete daily research."""
    errors = []
    index_path = root / "data/news-history.json"
    if not index_path.exists():
        return errors
    try:
        index = json.loads(index_path.read_text())
        dates = index["dates"]
        if not isinstance(dates, list) or dates != sorted(set(dates)):
            return ["news history dates must be unique and sorted"]
        for day in dates:
            datetime.strptime(day, "%Y-%m-%d")
            feed = json.loads((root / "data/history" / day / "news.json").read_text())
            if feed.get("report_date") != day:
                errors.append(f"{day}: archive/report date mismatch")
            errors.extend(f"{day}: {message}" for message in validate(feed))
    except (OSError, KeyError, ValueError, TypeError) as error:
        errors.append(f"invalid news history: {error}")
    return errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    news = json.loads((args.root / "data/news.json").read_text())
    display = json.loads((args.root / "data/news-display.json").read_text())
    errors = validate(news) + validate_display_config(news, display) + validate_collection(args.root)
    for error in errors:
        print("ERROR:", error)
    print("Verified news:", "FAIL" if errors else "PASS", "(market/report gate unchanged)")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
