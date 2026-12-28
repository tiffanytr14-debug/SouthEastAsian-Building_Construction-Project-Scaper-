import streamlit as st
import pandas as pd
from sqlalchemy import create_engine

# ============================================================
# PAGE SETTINGS
# ============================================================
st.set_page_config(
    page_title="Vietnam Embassy Project Dashboard",
    page_icon="🏗️",
    layout="wide"
)

# ============================================================
# POSTGRESQL SETTINGS
# Keep this the same as your scraper file
# ============================================================
DB_USER = "scg_user"
DB_PASSWORD = "scg_password"
DB_HOST = "localhost"
DB_PORT = "5432"
DB_NAME = "scg_database"
TABLE_NAME = "embassy_projects"

DATABASE_URL = f"postgresql+psycopg2://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

# ============================================================
# LOAD DATA FROM POSTGRESQL
# ============================================================
@st.cache_data
def load_data():
    engine = create_engine(DATABASE_URL)
    query = f"SELECT * FROM {TABLE_NAME};"
    df = pd.read_sql(query, engine)
    return df

try:
    df = load_data()
except Exception as e:
    st.error("Could not connect to PostgreSQL or load the embassy_projects table.")
    st.write("Check that Docker/PostgreSQL is running, your scraper has already been run, and the table exists in DBeaver.")
    st.code(str(e))
    st.stop()

# ============================================================
# CLEAN DATA FOR DISPLAY
# ============================================================
for col in df.columns:
    df[col] = df[col].fillna("Not found")

if "relevance_score" in df.columns:
    df["relevance_score"] = pd.to_numeric(df["relevance_score"], errors="coerce").fillna(0)

# ============================================================
# TITLE
# ============================================================
st.title("🏗️ Vietnam Embassy Project Dashboard")
st.write(
    "This dashboard displays scraped Vietnam Embassy project opportunities from PostgreSQL. "
    "It helps review project location, type, investment value, progress, developer/contact information, and business relevance for building materials demand."
)

# ============================================================
# SIDEBAR FILTERS
# ============================================================
st.sidebar.header("Filters")

# Search box
search_text = st.sidebar.text_input("Search project name or keyword")

# Project type filter
if "project_type" in df.columns:
    project_types = sorted(df["project_type"].dropna().unique())
    selected_project_types = st.sidebar.multiselect(
        "Project Type",
        options=project_types,
        default=project_types
    )
else:
    selected_project_types = []

# Region filter
if "region" in df.columns:
    regions = sorted(df["region"].dropna().unique())
    selected_regions = st.sidebar.multiselect(
        "Region",
        options=regions,
        default=regions
    )
else:
    selected_regions = []

# Business relevance filter
if "business_relevance" in df.columns:
    relevance_levels = sorted(df["business_relevance"].dropna().unique())
    selected_relevance = st.sidebar.multiselect(
        "Business Relevance",
        options=relevance_levels,
        default=relevance_levels
    )
else:
    selected_relevance = []

# Minimum relevance score
if "relevance_score" in df.columns:
    min_score = st.sidebar.slider(
        "Minimum Relevance Score",
        min_value=0,
        max_value=100,
        value=0
    )
else:
    min_score = 0

# ============================================================
# APPLY FILTERS
# ============================================================
filtered_df = df.copy()

if search_text:
    search_text_lower = search_text.lower()
    filtered_df = filtered_df[
        filtered_df.apply(
            lambda row: search_text_lower in " ".join(row.astype(str)).lower(),
            axis=1
        )
    ]

if "project_type" in filtered_df.columns and selected_project_types:
    filtered_df = filtered_df[filtered_df["project_type"].isin(selected_project_types)]

if "region" in filtered_df.columns and selected_regions:
    filtered_df = filtered_df[filtered_df["region"].isin(selected_regions)]

if "business_relevance" in filtered_df.columns and selected_relevance:
    filtered_df = filtered_df[filtered_df["business_relevance"].isin(selected_relevance)]

if "relevance_score" in filtered_df.columns:
    filtered_df = filtered_df[filtered_df["relevance_score"] >= min_score]
    filtered_df = filtered_df.sort_values(by="relevance_score", ascending=False)

# ============================================================
# SUMMARY METRICS
# ============================================================
st.subheader("Summary")

col1, col2, col3, col4 = st.columns(4)

with col1:
    st.metric("Total Projects", len(filtered_df))

with col2:
    if "investment_value" in filtered_df.columns:
        investment_numeric = pd.to_numeric(filtered_df["investment_value"], errors="coerce")
        st.metric("Known Investment Rows", investment_numeric.notna().sum())
    else:
        st.metric("Known Investment Rows", "N/A")

with col3:
    if "business_relevance" in filtered_df.columns:
        high_count = filtered_df[filtered_df["business_relevance"].isin(["High", "Very High"])].shape[0]
        st.metric("High / Very High Relevance", high_count)
    else:
        st.metric("High / Very High Relevance", "N/A")

with col4:
    if "region" in filtered_df.columns:
        st.metric("Regions", filtered_df["region"].nunique())
    else:
        st.metric("Regions", "N/A")

# ============================================================
# CHARTS
# ============================================================
st.subheader("Project Overview")

chart_col1, chart_col2 = st.columns(2)

with chart_col1:
    if "project_type" in filtered_df.columns and not filtered_df.empty:
        st.write("Projects by Type")
        type_counts = filtered_df["project_type"].value_counts()
        st.bar_chart(type_counts)

with chart_col2:
    if "region" in filtered_df.columns and not filtered_df.empty:
        st.write("Projects by Region")
        region_counts = filtered_df["region"].value_counts()
        st.bar_chart(region_counts)

# ============================================================
# DATA TABLE
# ============================================================
st.subheader("Project Data")

preferred_columns = [
    "project_name",
    "project_type",
    "province_or_city",
    "region",
    "project_location",
    "investment_value",
    "currency",
    "project_progress",
    "developer_name",
    "matched_keywords",
    "relevance_score",
    "business_relevance"
]

existing_columns = [col for col in preferred_columns if col in filtered_df.columns]

st.dataframe(
    filtered_df[existing_columns],
    use_container_width=True,
    hide_index=True
)

# ============================================================
# DOWNLOAD FILTERED DATA
# ============================================================
csv = filtered_df.to_csv(index=False).encode("utf-8-sig")

st.download_button(
    label="Download Filtered CSV",
    data=csv,
    file_name="filtered_embassy_projects.csv",
    mime="text/csv"
)
