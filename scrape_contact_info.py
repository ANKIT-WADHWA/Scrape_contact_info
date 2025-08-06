import re, csv, logging
from pathlib import Path
import pandas as pd
from bs4 import BeautifulSoup
from urllib.parse import urljoin
from playwright.sync_api import sync_playwright, TimeoutError

# ========== SETTINGS ==========
INPUT_CSV = r"C:\Users\DELL\Desktop\website_phone_email_scraper\verified_brand_results_2025-07-21_16-55 - verified_brand_results_2025-07-21_16-55.csv (1).csv"
OUTPUT_CSV = "output_contacts6.csv"
HEADLESS = True
TIMEOUT = 20000
MAX_RETRIES = 2
EXTRA_PAGE_LIMIT = 3
MAX_PHONES = 3
MAX_EMAILS = 5

# ========== LOGGING ==========
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")

# ========== REGEX PATTERNS ==========
EMAIL_REGEX = r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+'
PHONE_REGEX = r'(?i)(?:whatsapp[\s:\-]*)?(?:\+91|\(\+91\)|0)?[\s\-]?[6-9]\d{3}[\s\-]?\d{5}'

# ========== CONTACT EXTRACTION ==========

def get_visible_text_from_html(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "meta", "link", "noscript"]):
        tag.decompose()

    visible_text = soup.get_text(separator=" ", strip=True)
    footer_text = soup.footer.get_text(separator=" ", strip=True) if soup.footer else ""
    return visible_text + " " + footer_text

def extract_contacts_from_text(text):
    raw_emails = re.findall(EMAIL_REGEX, text)
    raw_phones = re.findall(PHONE_REGEX, text)

    # Normalize and clean phone numbers
    cleaned_phones = []
    whatsapp_numbers = []

    for match in raw_phones:
        number = re.sub(r"[^\d]", "", match)
        if len(number) >= 10:
            cleaned_phones.append(number)

    cleaned_phones = list(set(cleaned_phones))

    # Detect WhatsApp tags
    for phone in cleaned_phones:
        pattern = fr"(whatsapp[^0-9a-zA-Z]*[\s\-:]*)?(\+91|\(\+91\)|0)?[\s\-]*{phone[:5]}[\s\-]*{phone[5:]}"
        if re.search(pattern, text, re.IGNORECASE):
            whatsapp_numbers.append(f"{phone} (WhatsApp)")

    all_phones = list(set(cleaned_phones + whatsapp_numbers))

    # Normalize emails
    emails = list(set([e.lower().strip() for e in raw_emails]))

    return all_phones[:MAX_PHONES], emails[:MAX_EMAILS]

def find_contact_page_links(soup, base_url):
    contact_links = set()
    keywords = [
        "contact", "contact-us", "get-in-touch", "reach-us",
        "support", "help", "customer-service", "feedback", "enquiry",
        "enquiries", "touch", "connect"
    ]

    for tag in soup.find_all("a", href=True):
        href = tag['href'].lower()
        text = tag.get_text(strip=True).lower()
        if any(kw in href or kw in text for kw in keywords):
            full_url = urljoin(base_url, href.strip())
            contact_links.add(full_url)

    return list(contact_links)

def scrape_website_contacts(page, url):
    all_emails = set()
    all_phones = set()
    retries = 0
    visited = set()

    def process_page(target_url):
        try:
            page.goto(target_url, timeout=TIMEOUT)
            page.wait_for_timeout(2000)
            html = page.content()
            text = get_visible_text_from_html(html)
            emails, phones = extract_contacts_from_text(text)
            return emails, phones, BeautifulSoup(html, "html.parser")
        except Exception:
            return [], [], None

    while retries < MAX_RETRIES:
        try:
            page.goto(url, timeout=TIMEOUT)
            html_main = page.content()
            soup_main = BeautifulSoup(html_main, "html.parser")

            contact_links = find_contact_page_links(soup_main, url)
            for link in contact_links:
                if "contact" in link and link not in visited:
                    visited.add(link)
                    emails, phones, _ = process_page(link)
                    all_emails.update(emails)
                    all_phones.update(phones)
                    break

            page.goto(url, timeout=TIMEOUT)
            page.wait_for_timeout(2000)
            html = page.content()
            text = get_visible_text_from_html(html)
            soup = BeautifulSoup(html, "html.parser")
            emails, phones = extract_contacts_from_text(text)
            all_emails.update(emails)
            all_phones.update(phones)

            extra_links = find_contact_page_links(soup, url)
            for link in extra_links:
                if link in visited:
                    continue
                visited.add(link)
                e2, p2, _ = process_page(link)
                all_emails.update(e2)
                all_phones.update(p2)
                if len(visited) >= EXTRA_PAGE_LIMIT:
                    break

            return list(sorted(all_emails))[:MAX_EMAILS], list(sorted(all_phones))[:MAX_PHONES]

        except Exception as e:
            retries += 1
            logging.warning(f"⚠️ Retry {retries}/{MAX_RETRIES} failed for {url}: {e}")
            if retries >= MAX_RETRIES:
                return [], []

# ========== CLEANING ==========

def clean_csv_field(text):
    if isinstance(text, str):
        return text.replace(",", " ").strip()
    return text

# ========== MAIN ==========

def main():
    df = pd.read_csv(INPUT_CSV)
    results = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=HEADLESS)
        page = browser.new_page()

        for i, row in df.iterrows():
            website = str(row.get("Website", "")).strip()
            brand = row.get("Brand", "")
            if not website or not website.startswith("http"):
                logging.info(f"⏩ Skipping invalid site for {brand}")
                emails, phones = [], []
            else:
                logging.info(f"🔍 Scraping: {brand} → {website}")
                emails, phones = scrape_website_contacts(page, website)

            results.append({
                "Category": clean_csv_field(row.get("Category", "")),
                "Subcategory": clean_csv_field(row.get("Subcategory", "")),
                "Brand": clean_csv_field(brand),
                "Count": row.get("Count", ""),
                "Website": website,
                "Instagram": clean_csv_field(row.get("Instagram", "")),
                "LinkedIn": clean_csv_field(row.get("LinkedIn", "")),
                "Phones": ", ".join(phones),
                "Emails": ", ".join(emails)
            })

        browser.close()

    out_df = pd.DataFrame(results)
    out_df.to_csv(OUTPUT_CSV, index=False)
    logging.info(f"✅ Done. Results saved to: {OUTPUT_CSV}")

if __name__ == "__main__":
    main()
