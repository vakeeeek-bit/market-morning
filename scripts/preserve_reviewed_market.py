"""Keep same-day, timestamp-matched editorial snapshots during automated retries."""

import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")


def parse_timestamp(raw):
    if not isinstance(raw, str):
        return None
    try:
        value = datetime.fromisoformat(raw.removesuffix(" JST"))
        return value.replace(tzinfo=JST) if value.tzinfo is None else value.astimezone(JST)
    except ValueError:
        return None


def preserve_component(evidence, snapshot, component, today):
    if evidence.get("report_date") != today.isoformat():
        return False
    reviewed = evidence.get("publication_decision", {}).get("components", {}).get(component, {})
    reviewed_at = parse_timestamp(reviewed.get("updated_at"))
    published_at = parse_timestamp(snapshot.get("updated_at"))
    return (
        reviewed.get("status") in {"PASS", "QUALIFIED"}
        and reviewed_at is not None
        and reviewed_at.date() == today
        and published_at == reviewed_at
    )


def read(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1] / "data"
    evidence = read(root / "research-evidence.json")
    today = datetime.now(JST).date()
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        for name, component, filename in (
            ("world", "market", "market.json"),
            ("japan", "japan_stocks", "japan-market.json"),
        ):
            preserve = preserve_component(evidence, read(root / filename), component, today)
            print(f"{name}={str(preserve).lower()}", file=output)
