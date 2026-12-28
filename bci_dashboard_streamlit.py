"""Streamlit dashboard for BCI Central projects saved in PostgreSQL.

Run with:
  streamlit run bci_dashboard_streamlit.py
"""

from __future__ import annotations

import re

import pandas as pd
import plotly.express as px
import psycopg2
import streamlit as st

DB_HOST = "localhost"
DB_PORT = 5432
DB_NAME = "scg_database"
DB_USER = "scg_user"
DB_PASSWORD = "scg_password"
TABLE_NAME = "bci_projects"

st.set_page_config(
    page_title="SCG CBMV BCI Project Dashboard",
    page_icon="📊",
    layout="wide",
)


@st.cache_data(ttl=300)
def load_data() -> pd.DataFrame:
    conn = psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
    )

    query = f"""
        SELECT
            project_id,
            project_refid,
            project_type,
            approximate_value,
            sector,
            stage,
            location,
            total_roles,
            source,
            scraped_at,
            updated_at
        FROM {TABLE_NAME}
        ORDER BY updated_at DESC, project_id;
    """

    df = pd.read_sql_query(query, conn)
    conn.close()
    return df


def clean_text(value: object) -> str:
    if pd.isna(value) or str(value).strip() == "":
        return "n/a"
    return str(value).strip()


def extract_country(location: object) -> str:
    text = clean_text(location)
    if text == "n/a":
        return "n/a"
    parts = [p.strip() for p in text.split(",") if p.strip()]
    return parts[-1] if parts else text


def extract_numeric_value(value: object) -> float | None:
    """Try to convert BCI approximate value text into a rough number for sorting only."""
    text = clean_text(value).lower().replace(",", "")
    if text == "n/a":
        return None

    numbers = re.findall(r"\d+(?:\.\d+)?", text)
    if not numbers:
        return None

    number = float(numbers[0])
    if "billion" in text or "bn" in text:
        number *= 1_000_000_000
    elif "million" in text or "m" in text:
        number *= 1_000_000
    elif "thousand" in text or "k" in text:
        number *= 1_000

    return number


def prepare_data(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df

    for col in ["project_refid", "project_type", "approximate_value", "sector", "stage", "location", "source"]:
        df[col] = df[col].apply(clean_text)

    df["country"] = df["location"].apply(extract_country)
    df["approx_value_number"] = df["approximate_value"].apply(extract_numeric_value)
    df["total_roles"] = pd.to_numeric(df["total_roles"], errors="coerce").fillna(0).astype(int)
    return df


def make_count_chart(df: pd.DataFrame, column: str, title: str):
    chart_df = (
        df[column]
        .fillna("n/a")
        .replace("", "n/a")
        .value_counts()
        .reset_index()
    )
    chart_df.columns = [column, "count"]
    chart_df = chart_df.head(15)

    fig = px.bar(
        chart_df,
        x="count",
        y=column,
        orientation="h",
        title=title,
        text="count",
    )
    fig.update_layout(yaxis={"categoryorder": "total ascending"}, height=450)
    return fig


st.title("SCG CBMV BCI Project Dashboard")
st.caption("BCI Central project listings saved directly from the scraper into PostgreSQL.")

try:
    raw_df = load_data()
except Exception as exc:
    st.error("Could not connect to PostgreSQL or read the BCI table.")
    st.code(str(exc))
    st.stop()

if raw_df.empty:
    st.warning("No BCI project data found yet. Run the PostgreSQL scraper first.")
    st.code("python bci_scraper_postgresql.py --country Vietnam --max-pages 5")
    st.stop()

raw_df = prepare_data(raw_df)

with st.sidebar:
    st.header("Filters")

    country_options = sorted(raw_df["country"].dropna().unique().tolist())
    selected_countries = st.multiselect("Country", country_options, default=country_options)

    sector_options = sorted(raw_df["sector"].dropna().unique().tolist())
    selected_sectors = st.multiselect("Sector", sector_options, default=sector_options)

    stage_options = sorted(raw_df["stage"].dropna().unique().tolist())
    selected_stages = st.multiselect("Stage", stage_options, default=stage_options)

    project_type_options = sorted(raw_df["project_type"].dropna().unique().tolist())
    selected_project_types = st.multiselect("Project Type", project_type_options, default=project_type_options)

    search_text = st.text_input("Search location / reference / type")

filtered_df = raw_df[
    raw_df["country"].isin(selected_countries)
    & raw_df["sector"].isin(selected_sectors)
    & raw_df["stage"].isin(selected_stages)
    & raw_df["project_type"].isin(selected_project_types)
].copy()

if search_text.strip():
    keyword = search_text.strip().lower()
    filtered_df = filtered_df[
        filtered_df["location"].str.lower().str.contains(keyword, na=False)
        | filtered_df["project_refid"].str.lower().str.contains(keyword, na=False)
        | filtered_df["project_type"].str.lower().str.contains(keyword, na=False)
        | filtered_df["sector"].str.lower().str.contains(keyword, na=False)
        | filtered_df["stage"].str.lower().str.contains(keyword, na=False)
    ]

metric1, metric2, metric3, metric4 = st.columns(4)
metric1.metric("Total Projects", f"{len(filtered_df):,}")
metric2.metric("Countries", f"{filtered_df['country'].nunique():,}")
metric3.metric("Sectors", f"{filtered_df['sector'].nunique():,}")
metric4.metric("Total Roles", f"{filtered_df['total_roles'].sum():,}")

st.divider()

left_col, right_col = st.columns(2)
with left_col:
    st.plotly_chart(make_count_chart(filtered_df, "sector", "Projects by Sector"), use_container_width=True)
with right_col:
    st.plotly_chart(make_count_chart(filtered_df, "stage", "Projects by Stage"), use_container_width=True)

left_col, right_col = st.columns(2)
with left_col:
    st.plotly_chart(make_count_chart(filtered_df, "project_type", "Projects by Project Type"), use_container_width=True)
with right_col:
    st.plotly_chart(make_count_chart(filtered_df, "country", "Projects by Country"), use_container_width=True)

st.subheader("Project Table")
st.dataframe(
    filtered_df[
        [
            "project_id",
            "project_refid",
            "project_type",
            "approximate_value",
            "sector",
            "stage",
            "location",
            "total_roles",
            "updated_at",
        ]
    ],
    use_container_width=True,
    hide_index=True,
)

csv_data = filtered_df.to_csv(index=False).encode("utf-8-sig")
st.download_button(
    label="Download filtered data as CSV",
    data=csv_data,
    file_name="bci_projects_filtered.csv",
    mime="text/csv",
)
