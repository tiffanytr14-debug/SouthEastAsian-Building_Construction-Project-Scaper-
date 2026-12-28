import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin
import pandas as pd
import re
import time
from sqlalchemy import create_engine, text


# ============================================================
# 1. WEBSITE SETTINGS
# ============================================================

BASE_URL = "https://vietnamembassy-usa.org"
START_URL = "https://vietnamembassy-usa.org/Projects/ProjectsList1"

HEADERS = {
    "User-Agent": "Mozilla/5.0"
}

# ============================================================
# POSTGRESQL SETTINGS
# ============================================================

DB_USER = "scg_user"
DB_PASSWORD = "scg_password"
DB_HOST = "localhost"
DB_PORT = "5432"
DB_NAME = "scg_database"

DATABASE_URL = f"postgresql+psycopg2://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
TABLE_NAME = "embassy_projects"

# ============================================================
# 2. FINAL CSV COLUMNS
# ============================================================

FINAL_COLUMNS = [
    "project_name",
    "project_type",
    "province_or_city",
    "region",
    "project_location",
    "project_scale_or_size",
    "investment_value",
    "currency",
    "project_progress",
    "developer_name",
    "developer_phone",
    "developer_fax",
    "matched_keywords",
    "relevance_score",
    "business_relevance"
]


# ============================================================
# 3. KEYWORDS FOR BUILDING MATERIALS DEMAND
# ============================================================

KEYWORDS = [
    "cement",
    "concrete",
    "building materials",
    "construction materials",
    "steel",
    "aggregate",
    "sand",
    "stone",

    "construction",
    "infrastructure",
    "highway",
    "expressway",
    "road",
    "bridge",
    "route",
    "ring road",
    "railway",
    "metro",
    "monorail",
    "tram",
    "airport",
    "port",
    "fly-over",
    "flyover",

    "industrial park",
    "industrial zone",
    "economic zone",
    "non-tariff zone",
    "factory",
    "factories",
    "manufacturing",

    "real estate",
    "housing",
    "residential",
    "urban",
    "new urban area",
    "city",
    "apartment",

    "logistics",
    "transport",
    "import",
    "export",
    "import/export",
    "trade",
    "border gate",
    "warehouse",

    "public investment",
    "investment",
    "PPP",
    "BOT",
    "ODA",
    "FDI"
]


# ============================================================
# 4. BASIC HELPER FUNCTIONS
# ============================================================

def not_found_if_blank(value):
    """
    If a field is empty, return 'Not found'.
    This makes the final CSV easier to read.
    """
    if value is None:
        return "Not found"

    value = str(value).strip()

    if value == "":
        return "Not found"

    return value


def clean_text(text):
    """
    Clean messy website text.
    It removes extra spaces, tabs, and repeated line breaks.
    """
    if text is None:
        return ""

    return re.sub(r"\s+", " ", text).strip()


def get_soup(url):
    """
    Download one webpage and convert it into a BeautifulSoup object.
    If the page cannot be opened, return None instead of crashing.
    """
    try:
        response = requests.get(url, headers=HEADERS, timeout=15)
        response.raise_for_status()
        return BeautifulSoup(response.text, "html.parser")

    except requests.RequestException as error:
        print(f"Could not open: {url}")
        print(f"Reason: {error}")
        return None


def get_page_text(soup):
    """
    Extract readable text from the webpage.
    Remove script, style, nav, and footer because they are usually not useful.
    """
    if soup is None:
        return ""

    for tag in soup(["script", "style", "nav", "footer"]):
        tag.decompose()

    return clean_text(soup.get_text(" "))


def get_project_only_text(page_text):
    """
    Keep only the main project information section.

    This helps avoid matching keywords from website menus,
    sidebars, or footer text.
    """
    start_index = page_text.lower().find("project:")

    if start_index != -1:
        page_text = page_text[start_index:]

    # Keep contact section but cut off long footer text after it.
    contact_index = page_text.lower().find("contact:")

    if contact_index != -1:
        page_text = page_text[:contact_index + 500]

    return clean_text(page_text)


def extract_title(soup):
    """
    Extract the visible title from the page.
    If no heading is found, use the browser title as backup.
    """
    if soup is None:
        return ""

    for tag_name in ["h1", "h2", "h3"]:
        tag = soup.find(tag_name)

        if tag:
            title = clean_text(tag.get_text())

            if title:
                return title

    if soup.title:
        return clean_text(soup.title.get_text())

    return ""
def clean_contact_text(text):
    """
    Clean the contact/developer text and remove website footer/menu text.
    """

    if not text:
        return ""

    # Remove website footer/menu contamination
    stop_phrases = [
        "Home The Embassy",
        "Vietnam Visa",
        "Visa Exemption",
        "Consular Services",
        "News Vietnam",
        "Vietnam - US Relations",
        "Business CONTACT:",
        "CONSULAR HOTLINES",
        "Email (General"
    ]

    for phrase in stop_phrases:
        index = text.find(phrase)
        if index != -1:
            text = text[:index]

    return clean_text(text)


def split_developer_contact(contact_text):
    """
    Keep the developer/contact name and address together in one column.

    This version does NOT split developer name and address into separate columns.
    It only extracts phone and fax separately, while keeping the full cleaned
    contact text in developer_name.
    """

    contact_text = clean_contact_text(contact_text)

    developer_name = contact_text
    developer_phone = ""
    developer_fax = ""

    # Extract phone, but keep the original contact text in developer_name.
    phone_match = re.search(
        r"(?:Tel\.?|Phone)\s*:?\s*([+0-9\-\s().]+)",
        contact_text,
        flags=re.IGNORECASE
    )

    if phone_match:
        developer_phone = clean_text(phone_match.group(1))

    # Extract fax, but keep the original contact text in developer_name.
    fax_match = re.search(
        r"Fax\s*:?\s*([+0-9\-\s().]+)",
        contact_text,
        flags=re.IGNORECASE
    )

    if fax_match:
        developer_fax = clean_text(fax_match.group(1))

    return {
        "developer_name": developer_name,
        "developer_phone": developer_phone,
        "developer_fax": developer_fax
    }

# ============================================================
# 5. FIELD EXTRACTION FUNCTIONS
# ============================================================

def extract_field_after_label(page_text, label):
    """
    Extract text after a label and stop before the next label.

    This version can handle labels like:
    Total Investment (million USD): 1,867
    """

    possible_next_labels = [
        "Project",
        "Location",
        "Technical Specifications",
        "Total Investment",
        "Investment Model",
        "Contact",
        "Investor",
        "Developer",
        "Contractor",
        "Main Contractor",
        "General Contractor",
        "EPC Contractor",
        "Status",
        "Progress",
        "Project Progress",
        "Timeline",
        "Completion Date",
        "Implementation",
        "Expected Completion",
        "Start Date"
    ]

    next_labels = [
        item for item in possible_next_labels
        if item.lower() != label.lower()
    ]

    # Allow optional parentheses after labels.
    # Example: Total Investment (million USD):
    next_label_pattern = "|".join([
        rf"{re.escape(item)}(?:\s*\(.*?\))?"
        for item in next_labels
    ])

    current_label_pattern = rf"{re.escape(label)}(?:\s*\(.*?\))?"

    pattern = rf"{current_label_pattern}\s*:\s*(.*?)(?=\s*(?:{next_label_pattern})\s*:|$)"

    match = re.search(pattern, page_text, flags=re.IGNORECASE)

    if match:
        return clean_text(match.group(1))

    return ""


def extract_first_available_label(page_text, labels):
    """
    Try several possible labels and return the first value found.

    Example:
    For contractor, the website may say:
    Contractor:
    Main Contractor:
    General Contractor:
    EPC Contractor:
    """
    for label in labels:
        value = extract_field_after_label(page_text, label)

        if value:
            return value

    return ""


def extract_investment_value(page_text):
    """
    Extract investment value and currency using regex.

    Example:
    Total Investment (million USD): 1,867

    Output:
    investment_value = 1867
    currency = million USD
    """

    pattern = r"Total Investment\s*\((.*?)\)\s*:\s*([0-9,.]+)"

    match = re.search(pattern, page_text, flags=re.IGNORECASE)

    if match:
        currency = clean_text(match.group(1))
        value_text = match.group(2).replace(",", "")

        try:
            investment_value = float(value_text)
        except ValueError:
            investment_value = ""

        return investment_value, currency

    # Backup pattern:
    # Total Investment: 500 million USD
    backup_pattern = r"Total Investment\s*:\s*([0-9,.]+)\s*([A-Za-z\s$]+)?"

    match = re.search(backup_pattern, page_text, flags=re.IGNORECASE)

    if match:
        value_text = match.group(1).replace(",", "")

        try:
            investment_value = float(value_text)
        except ValueError:
            investment_value = ""

        currency = clean_text(match.group(2)) if match.group(2) else ""

        return investment_value, currency

    return "", ""


def extract_project_progress(page_text):
    """
    Extract project progress or status.

    Some pages may have explicit labels:
    Project Progress:
    Progress:
    Status:

    If no label exists, we infer progress from common phrases.
    """

    progress = extract_first_available_label(
        page_text,
        [
            "Project Progress",
            "Progress",
            "Status",
            "Implementation"
        ]
    )

    if progress:
        return progress

    text = page_text.lower()

    if any(phrase in text for phrase in ["under construction", "construction started", "being constructed"]):
        return "Under construction"

    if any(phrase in text for phrase in ["completed", "in operation", "operating"]):
        return "Completed / Operating"

    if any(phrase in text for phrase in ["approved", "approval granted"]):
        return "Approved / Planning"

    if any(phrase in text for phrase in ["planned", "proposed", "proposal"]):
        return "Planned / Proposed"

    if any(phrase in text for phrase in ["seeking investment", "calling for investment", "investment opportunity"]):
        return "Seeking investment"

    return ""


def extract_contractor_name(page_text):
    """
    Extract contractor name if available.

    Important:
    Most Embassy project pages do not include contractor information.
    So 'Not found' is expected for many rows.
    """

    contractor = extract_first_available_label(
        page_text,
        [
            "Contractor",
            "Main Contractor",
            "General Contractor",
            "EPC Contractor",
            "Construction Contractor",
            "Builder"
        ]
    )

    return contractor

def extract_developer_contact(page_text):
    """
    Extract developer/contact agency information.

    The Embassy pages often use 'Contact' instead of 'Developer'.
    So we first try Developer/Investor labels, then use Contact as backup.
    """

    contact_text = extract_first_available_label(
        page_text,
        [
            "Developer",
            "Project Developer",
            "Investor",
            "Project Owner",
            "Owner",
            "Agency",
            "Managing Agency",
            "Contact"
        ]
    )

    return split_developer_contact(contact_text)

def extract_timeline_or_completion_date(page_text):
    """
    Extract project timeline or completion date.

    First, try clear labels.
    If not found, carefully extract years from the project section only.
    """

    timeline = extract_first_available_label(
        page_text,
        [
            "Timeline",
            "Completion Date",
            "Expected Completion",
            "Start Date",
            "Implementation Period",
            "Construction Period"
        ]
    )

    if timeline:
        return timeline

    # Backup: extract years only from project_text, not full page text.
    years = re.findall(r"\b20\d{2}\b", page_text)

    if years:
        unique_years = list(dict.fromkeys(years))
        return "; ".join(unique_years)

    return ""

# ============================================================
# 6. LOCATION AND REGION CLASSIFICATION
# ============================================================

def extract_province_or_city(project_location):
    """
    Clean the location field to identify province/city.

    Example:
    'Ninh Binh and Thanh Hoa Provinces'
    becomes:
    'Ninh Binh; Thanh Hoa'
    """

    if not project_location:
        return ""

    cleaned = project_location

    cleaned = re.sub(
        r"\bProvince\b|\bProvinces\b|\bCity\b|\bCities\b|\bVietnam\b|\bViet Nam\b",
        "",
        cleaned,
        flags=re.IGNORECASE
    )

    cleaned = re.sub(r"\s+and\s+", "; ", cleaned, flags=re.IGNORECASE)

    return clean_text(cleaned)


def classify_region(province_or_city):
    """
    Classify province/city into a Vietnam region.
    This is rule-based, so it is helpful but not perfect.
    """

    if not province_or_city:
        return ""

    text = province_or_city.lower()

    north = [
        "hanoi", "ha noi", "hai phong", "quang ninh", "bac ninh",
        "bac giang", "vinh phuc", "lao cai", "lang son", "ninh binh",
        "thai nguyen", "nam dinh", "hai duong", "hung yen",
        "hoa binh", "son la", "dien bien", "lai chau", "yen bai",
        "tuyen quang", "ha giang", "cao bang", "bac kan", "phu tho"
    ]

    central = [
        "thanh hoa", "nghe an", "ha tinh", "quang binh", "quang tri",
        "hue", "thua thien hue", "da nang", "quang nam", "quang ngai",
        "binh dinh", "phu yen", "khanh hoa", "ninh thuan", "binh thuan"
    ]

    central_highlands = [
        "dak lak", "dak nong", "gia lai", "kon tum", "lam dong",
        "pleiku", "plei ku"
    ]

    south = [
        "ho chi minh", "hcm", "dong nai", "binh duong", "ba ria",
        "vung tau", "long an", "tien giang", "can tho", "hau giang",
        "dong thap", "an giang", "kien giang", "ca mau", "soc trang",
        "tra vinh", "vinh long", "ben tre", "tay ninh", "binh phuoc"
    ]

    matched_regions = []

    if any(place in text for place in north):
        matched_regions.append("Northern Vietnam")

    if any(place in text for place in central):
        matched_regions.append("Central Vietnam")

    if any(place in text for place in central_highlands):
        matched_regions.append("Central Highlands")

    if any(place in text for place in south):
        matched_regions.append("Southern Vietnam")

    if len(matched_regions) == 1:
        return matched_regions[0]

    if len(matched_regions) > 1:
        return "Multiple Regions"

    return "Unknown"


# ============================================================
# 7. PROJECT TYPE AND KEYWORD CLASSIFICATION
# ============================================================

def classify_project_type(project_name, page_text):
    """
    Classify project type based on keywords.
    """

    text = f"{project_name} {page_text}".lower()

    if any(word in text for word in ["highway", "expressway", "road", "route", "ring road", "bridge", "fly-over", "flyover"]):
        return "Road / Highway / Bridge"

    if any(word in text for word in ["railway", "metro", "monorail", "tram"]):
        return "Railway / Metro"

    if "airport" in text:
        return "Airport"

    if "port" in text:
        return "Port / Logistics"

    if any(word in text for word in ["industrial park", "industrial zone", "economic zone", "non-tariff zone"]):
        return "Industrial Park / Economic Zone"

    if any(word in text for word in ["factory", "factories", "manufacturing"]):
        return "Factory / Manufacturing"

    if any(word in text for word in ["real estate", "housing", "residential", "urban", "new urban area"]):
        return "Real Estate / Urban Development"

    if any(word in text for word in ["water supply", "waste treatment", "wastewater", "solid waste"]):
        return "Utilities / Environmental Infrastructure"

    if any(word in text for word in ["power", "thermal", "energy", "renewable"]):
        return "Power / Energy"

    return "Other Infrastructure / Investment"


def find_matched_keywords(page_text):
    """
    Find business-relevant keywords that appear in the project text.
    """

    text = page_text.lower()
    matched = []

    for keyword in KEYWORDS:
        if keyword.lower() in text:
            matched.append(keyword)

    return list(dict.fromkeys(matched))


# ============================================================
# 8. RELEVANCE SCORE
# ============================================================

def calculate_relevance_score(
    project_name,
    project_type,
    province_or_city,
    project_scale_or_size,
    investment_value,
    project_progress,
    developer_name,
    matched_keywords
):
    """
    Calculate a simple score from 0 to 100.

    The score is based on useful business fields:
    - project type
    - investment value
    - scale/specification details
    - location
    - progress
    - developer availability
    - matched business keywords
    """

    score = 0

    high_demand_types = [
        "Road / Highway / Bridge",
        "Railway / Metro",
        "Airport",
        "Port / Logistics",
        "Industrial Park / Economic Zone",
        "Factory / Manufacturing",
        "Real Estate / Urban Development",
        "Utilities / Environmental Infrastructure"
    ]

    medium_demand_types = [
        "Power / Energy",
        "Other Infrastructure / Investment"
    ]

    if project_type in high_demand_types:
        score += 30
    elif project_type in medium_demand_types:
        score += 18
    else:
        score += 10

    # Investment value score
    if isinstance(investment_value, (int, float)):
        if investment_value >= 1000:
            score += 25
        elif investment_value >= 500:
            score += 20
        elif investment_value >= 100:
            score += 15
        elif investment_value > 0:
            score += 10

    # Keyword score
    score += min(len(matched_keywords) * 3, 15)

    # Useful field completeness score
    if project_name:
        score += 4

    if province_or_city:
        score += 4

    if project_scale_or_size:
        score += 5

    if project_progress:
        score += 5

    if developer_name:
        score += 4

    return min(score, 100)


def classify_business_relevance(score):
    """
    Convert numeric relevance score into a business relevance category.
    """

    if score >= 85:
        return "Very High"

    if score >= 65:
        return "High"

    if score >= 40:
        return "Medium"

    return "Low"


# ============================================================
# 9. COLLECT PROJECT LINKS
# ============================================================

def get_project_links(start_url):
    """
    Collect all project detail links from the main project list page.
    A set is used to avoid duplicate URLs.
    """

    soup = get_soup(start_url)

    if soup is None:
        return []

    links = set()

    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"]
        full_url = urljoin(BASE_URL, href)

        if "/Projects/Project" in full_url:
            links.add(full_url)

    return sorted(links)


# ============================================================
# 10. SCRAPE ONE PROJECT PAGE
# ============================================================

def scrape_project_page(url):
    """
    Scrape one project page and return one row for the CSV.
    """

    soup = get_soup(url)

    if soup is None:
        return None

    full_page_text = get_page_text(soup)
    project_text = get_project_only_text(full_page_text)

    title = extract_title(soup)

    project_name = extract_field_after_label(project_text, "Project")

    if not project_name:
        project_name = title

    project_location = extract_field_after_label(project_text, "Location")
    province_or_city = extract_province_or_city(project_location)
    region = classify_region(province_or_city)

    project_scale_or_size = extract_field_after_label(project_text, "Technical Specifications")

    investment_value, currency = extract_investment_value(project_text)

    project_progress = extract_project_progress(project_text)

    developer_contact = extract_developer_contact(project_text)
    developer_name = developer_contact["developer_name"]
    developer_phone = developer_contact["developer_phone"]
    developer_fax = developer_contact["developer_fax"]

    project_type = classify_project_type(project_name, project_text)

    matched_keywords_list = find_matched_keywords(project_text)

    relevance_score = calculate_relevance_score(
        project_name=project_name,
        project_type=project_type,
        province_or_city=province_or_city,
        project_scale_or_size=project_scale_or_size,
        investment_value=investment_value,
        project_progress=project_progress,
        developer_name=developer_name,
        matched_keywords=matched_keywords_list
    )

    business_relevance = classify_business_relevance(relevance_score)

    row = {
    "project_name": not_found_if_blank(project_name),
    "project_type": not_found_if_blank(project_type),
    "province_or_city": not_found_if_blank(province_or_city),
    "region": not_found_if_blank(region),
    "project_location": not_found_if_blank(project_location),
    "project_scale_or_size": not_found_if_blank(project_scale_or_size),
    "investment_value": not_found_if_blank(investment_value),
    "currency": not_found_if_blank(currency),
    "project_progress": not_found_if_blank(project_progress),
    "developer_name": not_found_if_blank(developer_name),
    "developer_phone": not_found_if_blank(developer_phone),
    "developer_fax": not_found_if_blank(developer_fax),
    "matched_keywords": not_found_if_blank(", ".join(matched_keywords_list)),
    "relevance_score": relevance_score,
    "business_relevance": business_relevance
}

    return row


# ============================================================
# 11. SAVE TO POSTGRESQL
# ============================================================

def save_to_postgres(df):
    """
    Save the final dataframe into PostgreSQL.
    This creates/replaces the embassy_projects table.
    """

    if df.empty:
        print("No data to save to PostgreSQL.")
        return

    try:
        engine = create_engine(DATABASE_URL)

        df.to_sql(
            TABLE_NAME,
            engine,
            if_exists="replace",
            index=False
        )

        print(f"Saved {len(df)} rows to PostgreSQL table: {TABLE_NAME}")

    except Exception as error:
        print("Could not save to PostgreSQL.")
        print(f"Reason: {error}")


# ============================================================
# 12. MAIN WORKFLOW
# ============================================================

def main():
    """
    Main process:
    1. Get project links from the list page.
    2. Visit each project page.
    3. Extract project-level business fields.
    4. Avoid duplicate project entries.
    5. Save final CSV.
    6. Save final data to PostgreSQL.
    """

    print("Collecting project links...")

    project_links = get_project_links(START_URL)

    print(f"Found {len(project_links)} project links.")

    results = []
    seen_projects = set()

    for url in project_links:
        print(f"Scraping: {url}")

        row = scrape_project_page(url)

        if row is None:
            continue

        normalized_name = row["project_name"].lower().strip()

        if normalized_name in seen_projects:
            continue

        seen_projects.add(normalized_name)

        if row["matched_keywords"] != "Not found" or row["relevance_score"] >= 40:
            results.append(row)

        time.sleep(1)

    df = pd.DataFrame(results)

    df = df.reindex(columns=FINAL_COLUMNS)

    df = df.drop_duplicates(subset=["project_name"], keep="first")

    df = df.sort_values(by="relevance_score", ascending=False)

    output_file = "building_materials_project_tracker_developer_combined.csv"

    df.to_csv(output_file, index=False, encoding="utf-8-sig")

    save_to_postgres(df)

    print("---------------------------------------")
    print("Scraping complete!")
    print(f"Saved {len(df)} projects to CSV: {output_file}")
    print(f"Saved {len(df)} projects to PostgreSQL table: {TABLE_NAME}")
    print("---------------------------------------")


if __name__ == "__main__":
    main()
