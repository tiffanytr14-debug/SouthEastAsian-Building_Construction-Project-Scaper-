import argparse
import asyncio
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import nest_asyncio
import pandas as pd
import psycopg2
from playwright.async_api import async_playwright

nest_asyncio.apply()

BASE_URL = "https://www.bcicentral.com"
PAGE_URL = f"{BASE_URL}/vi/find-projects/"
FIELDS_URL = f"{BASE_URL}/bridge/fpn/fields/fields.json"
PROJECTS_URL = f"{BASE_URL}/bridge/fpn/query/projects.php"
DEFAULT_OUTPUT = Path(__file__).with_name("result.csv")
DEFAULT_MAX_PAGES = 5
DEFAULT_COUNTRY_NAME = "Vietnam"
DEFAULT_RETRIES = 3
DEFAULT_PAUSE_MS = 5000

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/136.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "vi,en-US;q=0.9,en;q=0.8",
}


def build_query_payload(page: int, user_lang: str, country_ids: list[int] | None = None) -> dict[str, Any]:
    return {
        "page": page,
        "user_lang": user_lang,
        "country": country_ids or "",
        "region": "",
        "cat": "",
        "stage_name": "",
        "value": "",
        "single_location": bool(country_ids and len(country_ids) == 1),
    }


def encode_form_payload(query: dict[str, Any]) -> str:
    form_data: list[tuple[str, str]] = []
    for key, value in query.items():
        field_name = f"data[{key}]"
        if isinstance(value, list):
            for item in value:
                form_data.append((f"{field_name}[]", str(item)))
        elif isinstance(value, bool):
            form_data.append((field_name, "true" if value else "false"))
        elif value == "":
            form_data.append((field_name, ""))
        else:
            form_data.append((field_name, str(value)))
    return urlencode(form_data)


def find_country_id(fields_data: dict[str, Any], country_name: str) -> int:
    countries = fields_data.get("COUNTRIES", {})
    target = country_name.strip().lower()
    for key, value in countries.items():
        if value.get("name", "").strip().lower() == target:
            return int(key)
    raise RuntimeError(f"Khong tim thay country '{country_name}' trong fields.json")


def normalize_project(item: dict[str, Any]) -> dict[str, Any]:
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

def save_to_postgres(df: pd.DataFrame) -> None:
    conn = psycopg2.connect(
        host="localhost",
        port=5432,
        database="postgres",
        user="postgres",
        password="postgres"
    )

    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS bci_projects (
            project_id TEXT PRIMARY KEY,
            project_refid TEXT,
            project_type TEXT,
            approximate_value TEXT,
            sector TEXT,
            stage TEXT,
            location TEXT,
            total_roles TEXT,
            scraped_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)

    for _, row in df.iterrows():
        cursor.execute("""
            INSERT INTO bci_projects (
                project_id,
                project_refid,
                project_type,
                approximate_value,
                sector,
                stage,
                location,
                total_roles
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (project_id)
            DO UPDATE SET
                project_refid = EXCLUDED.project_refid,
                project_type = EXCLUDED.project_type,
                approximate_value = EXCLUDED.approximate_value,
                sector = EXCLUDED.sector,
                stage = EXCLUDED.stage,
                location = EXCLUDED.location,
                total_roles = EXCLUDED.total_roles,
                scraped_at = CURRENT_TIMESTAMP;
        """, (
            row.get("project_id"),
            row.get("project_refid"),
            row.get("project_type"),
            row.get("approximate_value"),
            row.get("sector"),
            row.get("stage"),
            row.get("location"),
            str(row.get("total_roles")) if pd.notna(row.get("total_roles")) else None,
        ))

    conn.commit()
    cursor.close()
    conn.close()

    print(f"Da luu {len(df)} dong vao PostgreSQL table: bci_projects")


async def fetch_json_via_browser(page, url: str, method: str = "GET", body: str | None = None) -> Any:
    return await page.evaluate(
        """
        async ({url, method, body}) => {
            const response = await fetch(url, {
                method,
                headers: {
                    "Accept": "application/json, text/plain, */*",
                    "Content-Type": method === "POST"
                        ? "application/x-www-form-urlencoded; charset=UTF-8"
                        : "text/plain;charset=UTF-8",
                    "X-Requested-With": "XMLHttpRequest"
                },
                body: method === "POST" ? body : undefined,
                credentials: "include"
            });

            const text = await response.text();
            try {
                return JSON.parse(text);
            } catch (error) {
                return {
                    __parse_error__: String(error),
                    __status__: response.status,
                    __text__: text
                };
            }
        }
        """,
        {"url": url, "method": method, "body": body},
    )


async def crawl_projects_async(
    output_csv: Path,
    max_pages: int | None = DEFAULT_MAX_PAGES,
    user_lang: str = "Tiếng Việt",
    country_name: str = DEFAULT_COUNTRY_NAME,
    pause_ms: int = DEFAULT_PAUSE_MS,
    retries: int = DEFAULT_RETRIES,
) -> pd.DataFrame:
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(user_agent=DEFAULT_HEADERS["User-Agent"])
        page = await context.new_page()
        await page.set_extra_http_headers(DEFAULT_HEADERS)

        await page.goto(PAGE_URL, wait_until="domcontentloaded", timeout=60_000)
        await page.wait_for_timeout(2_500)

        fields_data = await fetch_json_via_browser(page, FIELDS_URL, method="GET")
        if isinstance(fields_data, dict) and fields_data.get("__parse_error__"):
            raise RuntimeError(f"Khong doc duoc fields.json: {fields_data}")
        country_id = find_country_id(fields_data, country_name)
        print(f"Ap dung filter country: {country_name} ({country_id})")

        results: list[dict[str, Any]] = []
        current_page = 1

        while True:
            if max_pages is not None and current_page > max_pages:
                break

            payload = build_query_payload(
                page=current_page,
                user_lang=user_lang,
                country_ids=[country_id],
            )
            encoded_body = encode_form_payload(payload)
            response_data = None
            for attempt in range(1, retries + 1):
                response_data = await fetch_json_via_browser(
                    page,
                    f"{PROJECTS_URL}?nocache={current_page}_{attempt}",
                    method="POST",
                    body=encoded_body,
                )

                if isinstance(response_data, dict) and not response_data.get("__parse_error__"):
                    break

                status_code = None
                snippet = ""
                if isinstance(response_data, dict):
                    status_code = response_data.get("__status__")
                    snippet = str(response_data.get("__text__", ""))[:120].replace("\n", " ")

                print(
                    f"Page {current_page} loi tam thoi"
                    f" (attempt {attempt}/{retries}, status={status_code}): {snippet}"
                )

                if attempt < retries:
                    await page.wait_for_timeout(pause_ms * attempt)

            if not isinstance(response_data, dict):
                raise RuntimeError(f"Phan hoi khong hop le o page {current_page}: {response_data}")

            if response_data.get("__parse_error__"):
                raise RuntimeError(
                    f"Khong parse duoc JSON o page {current_page}: {response_data.get('__text__', '')[:500]}"
                )

            status = str(response_data.get("status", "")).upper()
            if status and status != "OK":
                if response_data.get("status") == "Error: Not Authorized":
                    raise RuntimeError("Trang tra ve 'Not Authorized'. Co the site da thay doi co che chong crawl.")
                break

            page_items = response_data.get("data") or []
            if not page_items:
                break

            results.extend(normalize_project(item) for item in page_items)
            print(f"Da lay page {current_page}: {len(page_items)} du an")

            current_page += 1
            await page.wait_for_timeout(pause_ms)

        await context.close()
        await browser.close()

    if not results:
        raise RuntimeError("Khong lay duoc du lieu du an nao.")

    df = pd.DataFrame(results)
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_csv, index=False, encoding="utf-8-sig")
    return df


def crawl_projects(
    output_csv: str | Path = DEFAULT_OUTPUT,
    max_pages: int | None = DEFAULT_MAX_PAGES,
    user_lang: str = "Tiếng Việt",
    country_name: str = DEFAULT_COUNTRY_NAME,
    pause_ms: int = DEFAULT_PAUSE_MS,
    retries: int = DEFAULT_RETRIES,
) -> pd.DataFrame:
    loop = asyncio.get_event_loop()
    return loop.run_until_complete(
        crawl_projects_async(
            output_csv=Path(output_csv),
            max_pages=max_pages,
            user_lang=user_lang,
            country_name=country_name,
            pause_ms=pause_ms,
            retries=retries,
        )
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Crawl project data from bcicentral find-projects and save to CSV."
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT),
        help="Duong dan file CSV output. Mac dinh: result.csv",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=DEFAULT_MAX_PAGES,
        help="Gioi han so trang can crawl. Mac dinh: 5 trang.",
    )
    parser.add_argument(
        "--lang",
        default="Tiếng Việt",
        help="Gia tri user_lang gui len endpoint. Mac dinh: Tiếng Việt",
    )
    parser.add_argument(
        "--country",
        default=DEFAULT_COUNTRY_NAME,
        help="Ten country dung trong fields.json. Mac dinh: Vietnam",
    )
    parser.add_argument(
        "--pause-ms",
        type=int,
        default=DEFAULT_PAUSE_MS,
        help="So mili giay nghi giua cac request trang. Mac dinh: 5000",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=DEFAULT_RETRIES,
        help="So lan thu lai moi page khi site tra loi HTML/502. Mac dinh: 3",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    df = crawl_projects(
        output_csv=args.output,
        max_pages=args.max_pages,
        user_lang=args.lang,
        country_name=args.country,
        pause_ms=args.pause_ms,
        retries=args.retries,
    )

    print(f"Da luu {len(df)} dong vao CSV: {Path(args.output).resolve()}")

    save_to_postgres(df)
