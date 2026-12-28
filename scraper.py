"""Scrape project listings from bcicentral.com find-projects into a CSV.

The public find-projects page calls two unauthenticated endpoints:
  - GET  /bridge/fpn/fields/fields.json
  - POST /bridge/fpn/query/projects.php?nocache=<random>

Each search response returns ~10 projects per page. We paginate until the
endpoint returns an empty `data` array (or status != OK).
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import requests

BASE_URL = "https://www.bcicentral.com"
REFERER_URL = f"{BASE_URL}/vi/find-projects/"
FIELDS_URL = f"{BASE_URL}/bridge/fpn/fields/fields.json"
PROJECTS_URL = f"{BASE_URL}/bridge/fpn/query/projects.php"

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/136.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9,vi;q=0.8",
    "Referer": REFERER_URL,
    "X-Requested-With": "XMLHttpRequest",
    "Origin": BASE_URL,
}

CSV_COLUMNS = [
    "project_id",
    "project_refid",
    "project_type",
    "approximate_value",
    "sector",
    "stage",
    "location",
    "total_roles",
]


@dataclass
class ScrapeConfig:
    output: Path
    max_pages: int | None
    user_lang: str
    country: str | None
    pause: float
    retries: int
    timeout: float
    start_page: int
    append: bool


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(DEFAULT_HEADERS)
    return s


def get_fields(session: requests.Session, timeout: float) -> dict[str, Any]:
    r = session.get(FIELDS_URL, timeout=timeout)
    r.raise_for_status()
    return r.json()


def resolve_country_ids(fields: dict[str, Any], country: str | None) -> list[int]:
    if not country:
        return []
    target = country.strip().lower()
    matches = [
        int(cid)
        for cid, info in fields.get("COUNTRIES", {}).items()
        if info.get("name", "").strip().lower() == target
    ]
    if not matches:
        names = sorted(v.get("name", "") for v in fields.get("COUNTRIES", {}).values())
        raise SystemExit(
            f"Country '{country}' not found. Available: {', '.join(names)}"
        )
    return matches


def encode_payload(query: dict[str, Any]) -> str:
    pairs: list[tuple[str, str]] = []
    for key, value in query.items():
        field = f"data[{key}]"
        if isinstance(value, list):
            for v in value:
                pairs.append((f"{field}[]", str(v)))
        elif isinstance(value, bool):
            pairs.append((field, "true" if value else "false"))
        else:
            pairs.append((field, "" if value is None else str(value)))
    return urlencode(pairs)


def fetch_page(
    session: requests.Session,
    page: int,
    user_lang: str,
    country_ids: list[int],
    retries: int,
    timeout: float,
) -> list[dict[str, Any]]:
    query: dict[str, Any] = {
        "page": page,
        "user_lang": user_lang,
        "country": country_ids if country_ids else "",
        "region": "",
        "cat": "",
        "stage_name": "",
        "value": "",
        "single_location": len(country_ids) == 1,
    }
    body = encode_payload(query)

    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        nocache = random.randint(10_000_000, 10**18)
        url = f"{PROJECTS_URL}?nocache={nocache}"
        try:
            r = session.post(
                url,
                data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"},
                timeout=timeout,
            )
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            payload = r.json()
            status = str(payload.get("status", "")).upper()
            if status and status != "OK":
                raise RuntimeError(f"server status={payload.get('status')!r}")
            return payload.get("data") or []
        except (requests.RequestException, json.JSONDecodeError, RuntimeError) as exc:
            last_err = exc
            if attempt < retries:
                backoff = min(30.0, 2 ** attempt + random.random())
                print(
                    f"  page {page} attempt {attempt}/{retries} failed ({exc}); "
                    f"retrying in {backoff:.1f}s",
                    file=sys.stderr,
                )
                time.sleep(backoff)
    raise RuntimeError(f"page {page} failed after {retries} attempts: {last_err}")


def normalize(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "project_id": item.get("PROJECTID"),
        "project_refid": item.get("PROJECTREFID"),
        "project_type": item.get("PROJECT_TYPE"),
        "approximate_value": item.get("VALUE_FORMATTED"),
        "sector": item.get("CATEGORIES"),
        "stage": item.get("PROJECTSTAGE"),
        "location": item.get("SIMPLE_LOCATION"),
        "total_roles": item.get("TOTAL_ROLES"),
    }


def scrape(cfg: ScrapeConfig) -> int:
    session = make_session()
    # Warm cookies by hitting the find-projects page first.
    try:
        session.get(REFERER_URL, timeout=cfg.timeout)
    except requests.RequestException as exc:
        print(f"Warning: warm-up request failed: {exc}", file=sys.stderr)

    fields = get_fields(session, cfg.timeout)
    country_ids = resolve_country_ids(fields, cfg.country)
    if country_ids:
        print(f"Filtering by country '{cfg.country}' (ids={country_ids})")
    else:
        print("No country filter — scraping all available projects")

    cfg.output.parent.mkdir(parents=True, exist_ok=True)

    seen_ids: set[Any] = set()
    total_written = 0
    page = cfg.start_page

    mode = "a" if cfg.append and cfg.output.exists() else "w"
    write_header = mode == "w"
    if mode == "a":
        with cfg.output.open("r", encoding="utf-8-sig", newline="") as existing:
            reader = csv.DictReader(existing)
            for row in reader:
                pid = row.get("project_id")
                if pid:
                    seen_ids.add(pid)
        print(f"Append mode: {len(seen_ids)} existing project_ids loaded for dedup.")

    with cfg.output.open(mode, newline="", encoding="utf-8-sig") as fp:
        writer = csv.DictWriter(fp, fieldnames=CSV_COLUMNS)
        if write_header:
            writer.writeheader()

        while True:
            if cfg.max_pages is not None and page > cfg.max_pages:
                print(f"Hit --max-pages={cfg.max_pages}; stopping.")
                break

            items = fetch_page(
                session,
                page=page,
                user_lang=cfg.user_lang,
                country_ids=country_ids,
                retries=cfg.retries,
                timeout=cfg.timeout,
            )

            if not items:
                print(f"Page {page} returned 0 items — finished.")
                break

            new_rows = 0
            for raw in items:
                row = normalize(raw)
                pid = str(row["project_id"]) if row["project_id"] is not None else None
                if pid is None or pid in seen_ids:
                    continue
                seen_ids.add(pid)
                writer.writerow(row)
                new_rows += 1

            total_written += new_rows
            print(f"Page {page}: fetched {len(items)}, new {new_rows}, total {total_written}")
            fp.flush()

            if new_rows == 0:
                # Server is recycling the same items — likely past the real end.
                print(f"Page {page} had no new projects — assuming end of data.")
                break

            page += 1
            time.sleep(cfg.pause)

    print(f"Done. Wrote {total_written} rows to {cfg.output}")
    return total_written


def parse_args(argv: list[str] | None = None) -> ScrapeConfig:
    parser = argparse.ArgumentParser(
        description="Scrape bcicentral.com find-projects into a CSV.",
    )
    parser.add_argument(
        "-o", "--output",
        default="projects.csv",
        help="Output CSV path (default: projects.csv next to this script).",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=None,
        help="Stop after this many pages. Omit to scrape until empty.",
    )
    parser.add_argument(
        "--country",
        default=None,
        help="Filter by country name as listed in fields.json "
             "(e.g. 'Vietnam', 'Thailand', 'Australia'). Omit for all.",
    )
    parser.add_argument(
        "--lang",
        default="English",
        help="user_lang parameter to send (default: English).",
    )
    parser.add_argument(
        "--pause",
        type=float,
        default=1.5,
        help="Seconds to sleep between page requests (default: 1.5).",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=4,
        help="Per-page retry count on failure (default: 4).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="HTTP timeout in seconds (default: 30).",
    )
    parser.add_argument(
        "--start-page",
        type=int,
        default=1,
        help="Page number to start from (default: 1). Use with --append to resume.",
    )
    parser.add_argument(
        "--append",
        action="store_true",
        help="Append to existing CSV instead of overwriting; seeds dedup from existing rows.",
    )
    ns = parser.parse_args(argv)

    output_path = Path(ns.output)
    if not output_path.is_absolute():
        output_path = Path(__file__).resolve().parent / output_path

    return ScrapeConfig(
        output=output_path,
        max_pages=ns.max_pages,
        user_lang=ns.lang,
        country=ns.country,
        pause=ns.pause,
        retries=ns.retries,
        timeout=ns.timeout,
        start_page=ns.start_page,
        append=ns.append,
    )


if __name__ == "__main__":
    cfg = parse_args()
    try:
        scrape(cfg)
    except KeyboardInterrupt:
        print("\nInterrupted — partial CSV preserved.", file=sys.stderr)
        sys.exit(130)
