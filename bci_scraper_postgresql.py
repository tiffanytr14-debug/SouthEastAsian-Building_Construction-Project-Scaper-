"""Scrape BCI Central project listings directly into PostgreSQL.

This version DOES NOT create a CSV file.
It creates/uses a PostgreSQL table and upserts rows by project_id.

Default database settings match your local Docker setup:
  database: scg_database
  username: scg_user
  password: scg_password
  host: localhost
  port: 5432

Example:
  python bci_scraper_postgresql.py --country Vietnam --max-pages 5
  python bci_scraper_postgresql.py --country Vietnam
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import psycopg2
import psycopg2.extras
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

TABLE_NAME = "bci_projects"


@dataclass
class ScrapeConfig:
    max_pages: int | None
    user_lang: str
    country: str | None
    pause: float
    retries: int
    timeout: float
    start_page: int
    db_host: str
    db_port: int
    db_name: str
    db_user: str
    db_password: str
    table_name: str


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    return session


def get_fields(session: requests.Session, timeout: float) -> dict[str, Any]:
    response = session.get(FIELDS_URL, timeout=timeout)
    response.raise_for_status()
    return response.json()


def resolve_country_ids(fields: dict[str, Any], country: str | None) -> list[int]:
    if not country:
        return []

    target = country.strip().lower()
    matches = [
        int(country_id)
        for country_id, info in fields.get("COUNTRIES", {}).items()
        if info.get("name", "").strip().lower() == target
    ]

    if not matches:
        names = sorted(v.get("name", "") for v in fields.get("COUNTRIES", {}).values())
        raise SystemExit(
            f"Country '{country}' not found. Available countries include: {', '.join(names)}"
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
            response = session.post(
                url,
                data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"},
                timeout=timeout,
            )
            if response.status_code != 200:
                raise RuntimeError(f"HTTP {response.status_code}")

            payload = response.json()
            status = str(payload.get("status", "")).upper()
            if status and status != "OK":
                raise RuntimeError(f"server status={payload.get('status')!r}")

            return payload.get("data") or []

        except (requests.RequestException, json.JSONDecodeError, RuntimeError) as exc:
            last_err = exc
            if attempt < retries:
                backoff = min(30.0, 2**attempt + random.random())
                print(
                    f"Page {page} attempt {attempt}/{retries} failed ({exc}); "
                    f"retrying in {backoff:.1f}s",
                    file=sys.stderr,
                )
                time.sleep(backoff)

    raise RuntimeError(f"Page {page} failed after {retries} attempts: {last_err}")


def normalize(item: dict[str, Any]) -> dict[str, Any]:
    """Convert BCI API fields into clean database columns."""
    return {
        "project_id": str(item.get("PROJECTID") or "").strip() or None,
        "project_refid": item.get("PROJECTREFID") or "n/a",
        "project_type": item.get("PROJECT_TYPE") or "n/a",
        "approximate_value": item.get("VALUE_FORMATTED") or "n/a",
        "sector": item.get("CATEGORIES") or "n/a",
        "stage": item.get("PROJECTSTAGE") or "n/a",
        "location": item.get("SIMPLE_LOCATION") or "n/a",
        "total_roles": safe_int(item.get("TOTAL_ROLES")),
    }


def safe_int(value: Any) -> int | None:
    try:
        if value is None or value == "":
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def connect_db(cfg: ScrapeConfig):
    return psycopg2.connect(
        host=cfg.db_host,
        port=cfg.db_port,
        dbname=cfg.db_name,
        user=cfg.db_user,
        password=cfg.db_password,
    )


def create_table(conn, table_name: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {table_name} (
                project_id TEXT PRIMARY KEY,
                project_refid TEXT,
                project_type TEXT,
                approximate_value TEXT,
                sector TEXT,
                stage TEXT,
                location TEXT,
                total_roles INTEGER,
                source TEXT DEFAULT 'BCI Central',
                scraped_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
    conn.commit()


def upsert_rows(conn, table_name: str, rows: list[dict[str, Any]]) -> int:
    valid_rows = [row for row in rows if row.get("project_id")]
    if not valid_rows:
        return 0

    sql = f"""
        INSERT INTO {table_name} (
            project_id,
            project_refid,
            project_type,
            approximate_value,
            sector,
            stage,
            location,
            total_roles
        ) VALUES %s
        ON CONFLICT (project_id) DO UPDATE SET
            project_refid = EXCLUDED.project_refid,
            project_type = EXCLUDED.project_type,
            approximate_value = EXCLUDED.approximate_value,
            sector = EXCLUDED.sector,
            stage = EXCLUDED.stage,
            location = EXCLUDED.location,
            total_roles = EXCLUDED.total_roles,
            updated_at = CURRENT_TIMESTAMP;
    """

    values = [
        (
            row["project_id"],
            row["project_refid"],
            row["project_type"],
            row["approximate_value"],
            row["sector"],
            row["stage"],
            row["location"],
            row["total_roles"],
        )
        for row in valid_rows
    ]

    with conn.cursor() as cur:
        psycopg2.extras.execute_values(cur, sql, values)
    conn.commit()
    return len(valid_rows)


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
        print(f"Filtering by country '{cfg.country}' with ids={country_ids}")
    else:
        print("No country filter — scraping all available projects")

    conn = connect_db(cfg)
    create_table(conn, cfg.table_name)

    total_saved = 0
    page = cfg.start_page

    try:
        while True:
            if cfg.max_pages is not None and page > cfg.max_pages:
                print(f"Hit --max-pages={cfg.max_pages}; stopping.")
                break

            items = fetch_page(
                session=session,
                page=page,
                user_lang=cfg.user_lang,
                country_ids=country_ids,
                retries=cfg.retries,
                timeout=cfg.timeout,
            )

            if not items:
                print(f"Page {page} returned 0 items — finished.")
                break

            rows = [normalize(item) for item in items]
            saved = upsert_rows(conn, cfg.table_name, rows)
            total_saved += saved

            print(f"Page {page}: fetched {len(items)}, saved/upserted {saved}, total {total_saved}")

            # If the website starts recycling the same page forever, max_pages protects you.
            # For a full scrape, the normal stop condition is an empty data array.
            page += 1
            time.sleep(cfg.pause)

    finally:
        conn.close()

    print(f"Done. Saved/upserted {total_saved} rows into PostgreSQL table '{cfg.table_name}'.")
    return total_saved


def parse_args(argv: list[str] | None = None) -> ScrapeConfig:
    parser = argparse.ArgumentParser(
        description="Scrape BCI Central find-projects directly into PostgreSQL. No CSV is created."
    )

    parser.add_argument("--max-pages", type=int, default=None, help="Stop after this many pages.")
    parser.add_argument("--country", default=None, help="Country filter, e.g. Vietnam. Omit for all countries.")
    parser.add_argument("--lang", default="English", help="BCI user_lang parameter. Default: English.")
    parser.add_argument("--pause", type=float, default=1.5, help="Seconds between page requests. Default: 1.5.")
    parser.add_argument("--retries", type=int, default=4, help="Retry count per page. Default: 4.")
    parser.add_argument("--timeout", type=float, default=30.0, help="HTTP timeout in seconds. Default: 30.")
    parser.add_argument("--start-page", type=int, default=1, help="Page number to start from. Default: 1.")

    parser.add_argument("--db-host", default="localhost", help="PostgreSQL host. Default: localhost.")
    parser.add_argument("--db-port", type=int, default=5432, help="PostgreSQL port. Default: 5432.")
    parser.add_argument("--db-name", default="scg_database", help="Database name. Default: scg_database.")
    parser.add_argument("--db-user", default="scg_user", help="Database user. Default: scg_user.")
    parser.add_argument("--db-password", default="scg_password", help="Database password. Default: scg_password.")
    parser.add_argument("--table-name", default=TABLE_NAME, help=f"Table name. Default: {TABLE_NAME}.")

    ns = parser.parse_args(argv)

    return ScrapeConfig(
        max_pages=ns.max_pages,
        user_lang=ns.lang,
        country=ns.country,
        pause=ns.pause,
        retries=ns.retries,
        timeout=ns.timeout,
        start_page=ns.start_page,
        db_host=ns.db_host,
        db_port=ns.db_port,
        db_name=ns.db_name,
        db_user=ns.db_user,
        db_password=ns.db_password,
        table_name=ns.table_name,
    )


if __name__ == "__main__":
    config = parse_args()
    try:
        scrape(config)
    except KeyboardInterrupt:
        print("\nInterrupted — rows already committed to PostgreSQL are preserved.", file=sys.stderr)
        sys.exit(130)
