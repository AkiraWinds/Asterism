"""CLI entry point for a Radar refresh run, meant to be invoked by an
external scheduler (cron/launchd) — this repo has no in-process scheduler
by design, matching scripts/wiki_compile.py. See
docs/superpowers/specs/2026-08-02-radar-content-discovery-design.md.

Usage: python scripts/radar_refresh.py [--catch-up HOUR]

--catch-up HOUR turns the script into an idempotent "once a day" job for a
scheduler that calls it often (the launchd template calls it hourly): it
refreshes only once local time is past HOUR, and only the sources that haven't
had a successful refresh today, so a run lost to a sleeping laptop or a dropped
connection is made up an hour later without re-reading (and re-paying for) the
sources that already succeeded.
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import get_data_root  # noqa: E402
from app.providers.factory import build_provider  # noqa: E402
from app.radar.pipeline import refresh_radar  # noqa: E402
from app.radar_store.store import init_db, list_feed_sources, radar_db_path  # noqa: E402
from app.repositories.config_repository import (  # noqa: E402
    ConfigError,
    load_config,
    load_embeddings_api_key,
    load_embeddings_model,
)


def sources_not_refreshed_today(data_root: Path) -> set[str]:
    """Ids of enabled sources without a successful refresh today. A source's
    last_fetched_at only advances once its items are safely handed to ranking
    (see refresh_radar), so it doubles as "last success"."""
    db_path = radar_db_path(data_root)
    init_db(db_path)
    today = datetime.now().astimezone().date()
    return {
        s["id"]
        for s in list_feed_sources(db_path)
        if s["enabled"]
        and not (
            s["last_fetch_status"] == "ok"
            and s["last_fetched_at"]
            and datetime.fromisoformat(s["last_fetched_at"]).astimezone().date() == today
        )
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catch-up", type=int, choices=range(24), metavar="HOUR", help="refresh only after HOUR local time, and only sources without a successful refresh today")
    args = parser.parse_args(argv)

    data_root = get_data_root()
    source_ids = None
    if args.catch_up is not None:
        if datetime.now().hour < args.catch_up:
            return 0
        source_ids = sources_not_refreshed_today(data_root)
        if not source_ids:
            return 0
    try:
        config = load_config(data_root)
        embeddings_api_key = load_embeddings_api_key(data_root)
        embeddings_model = load_embeddings_model(data_root)
    except ConfigError as exc:
        print(json.dumps({"error": str(exc)}))
        return 1

    provider = build_provider(config, data_root)
    summary = refresh_radar(data_root, provider, embeddings_api_key, embeddings_model=embeddings_model, source_ids=source_ids)
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
