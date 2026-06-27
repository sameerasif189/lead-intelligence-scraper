# clutch_scraper_sql_integrated.py
# Clutch Scraper with SQL Server Integration - SIMPLIFIED LINKEDIN EXTRACTION

import asyncio
import pandas as pd
import os
import sys
import hashlib
import re
import signal
import atexit
from datetime import datetime
from playwright.async_api import async_playwright, TimeoutError

# Import SQL Server integration
from sql_integration import SQLServerIntegration, save_to_database

# Configuration
ENRICHMENT_OUTPUT_FILE = None
EMAIL_REGEX = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
PHONE_REGEX = r"(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}|\b\d{10}\b|\+\d{1,3}[-.\s]?\d{1,14}"

COMPANY_TRACK_FILE = None
REVIEW_OUTPUT_FILE = None
SKIP_UPDATES = False

# SQL Server Configuration
SQL_CLIENT = None
SQL_ENABLED = False
SQL_SERVER = "WIN-JQ3VML9Q5F7\\SQLEXPRESS"
SQL_DATABASE = "DataBankProjectDB"

# Counters
SCRAPING_COUNTER = 0
MERGE_INTERVAL = 1
DB_SYNC_INTERVAL = 5

# ---------- FILENAME SANITIZATION ----------
def sanitize_filename(name: str, prefix: str, ext: str) -> str:
    """Make safe Windows-compatible filename with limited length."""
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    safe = safe[:40]
    return f"{prefix}_{safe}{ext}"

def get_slug_from_url(url):
    slug = url.strip("/").split("/")[-1].lower()
    slug = slug.replace("-", "_")
    slug = slug.split("?")[0]
    return slug

def generate_id(profile_url):
    return hashlib.md5(profile_url.encode()).hexdigest()[:10]

# ---------- SQL FOREIGN KEY FIXES ----------
def fix_sql_foreign_key_issues():
    """Fix common SQL foreign key issues"""
    global SQL_CLIENT, SQL_ENABLED
    
    if not SQL_ENABLED or not SQL_CLIENT:
        return False
    
    try:
        print("🛠️ Checking and fixing SQL foreign key issues...")
        
        orphaned_reviews = SQL_CLIENT.execute_query("""
            SELECT DISTINCT [Reviewer Company] 
            FROM Reviews 
            WHERE [Reviewer Company] NOT IN (SELECT Name FROM Organizations)
            AND [Reviewer Company] != 'N/A'
        """)
        
        if orphaned_reviews:
            print(f"🔍 Found {len(orphaned_reviews)} companies in reviews that need organization entries")
            for company in orphaned_reviews:
                company_name = company['Reviewer Company']
                print(f"   ➕ Creating organization for: {company_name}")
                SQL_CLIENT.insert_organization({
                    'Name': company_name,
                    'Website': 'N/A',
                    'Email': 'N/A',
                    'Phone': 'N/A',
                    'LinkedIn': 'N/A',
                    'Source': 'Clutch'
                })
        
        orphaned_contacts = SQL_CLIENT.execute_query("""
            SELECT DISTINCT cp.Name, cp.Position, r.[Reviewer Company]
            FROM ContactPersons cp
            LEFT JOIN Organizations o ON cp.OrganizationID = o.OrganizationID
            WHERE o.OrganizationID IS NULL
            AND EXISTS (
                SELECT 1 FROM Reviews r 
                WHERE r.[Reviewer Name] = cp.Name 
                AND r.[Reviewer Position] = cp.Position
            )
        """)
        
        if orphaned_contacts:
            print(f"🔍 Found {len(orphaned_contacts)} contact persons without organization links")
            for contact in orphaned_contacts:
                company_name = contact['Reviewer Company']
                org_id = SQL_CLIENT.find_organization_by_name(company_name)
                if org_id:
                    print(f"   🔗 Linking {contact['Name']} to organization {company_name}")
                    SQL_CLIENT.execute_query(
                        "UPDATE ContactPersons SET OrganizationID = ? WHERE Name = ? AND Position = ?",
                        (org_id, contact['Name'], contact['Position'])
                    )
        
        print("✅ SQL foreign key issues fixed")
        return True
        
    except Exception as e:
        print(f"❌ Error fixing SQL foreign key issues: {e}")
        return False

def ensure_organization_exists(company_name):
    """Ensure an organization exists in the database before adding related data"""
    global SQL_CLIENT, SQL_ENABLED
    
    if not SQL_ENABLED or not SQL_CLIENT or not company_name or company_name == "N/A":
        return None
    
    org_id = SQL_CLIENT.find_organization_by_name(company_name)
    if not org_id:
        print(f"   ➕ Creating missing organization: {company_name}")
        org_id = SQL_CLIENT.insert_organization({
            'Name': company_name,
            'Website': 'N/A',
            'Email': 'N/A',
            'Phone': 'N/A',
            'LinkedIn': 'N/A',
            'Source': 'Clutch'
        })
    
    return org_id

# ---------- DATABASE SYNC FUNCTIONS ----------
def sync_to_database():
    """Sync current Excel files to SQL Server database"""
    global SQL_CLIENT, SQL_ENABLED, REVIEW_OUTPUT_FILE, ENRICHMENT_OUTPUT_FILE
    
    if not SQL_ENABLED or not SQL_CLIENT:
        return False
    
    try:
        print("\n🔄 Syncing data to SQL Server database...")
        
        fix_sql_foreign_key_issues()
        
        success = save_to_database(
            SQL_CLIENT, 
            review_file=REVIEW_OUTPUT_FILE,
            enrichment_file=ENRICHMENT_OUTPUT_FILE
        )
        
        if success:
            print("✅ Database sync completed successfully!")
        else:
            print("⚠️ Database sync encountered issues")
        
        return success
    except Exception as e:
        print(f"❌ Database sync failed: {e}")
        return False

def check_and_sync_periodic():
    """Check if it's time for a periodic database sync and perform it"""
    global SCRAPING_COUNTER, DB_SYNC_INTERVAL, SQL_ENABLED
    
    if not SQL_ENABLED:
        return
    
    if SCRAPING_COUNTER % DB_SYNC_INTERVAL == 0 and SCRAPING_COUNTER > 0:
        print(f"\n🔄 Periodic database sync triggered after {SCRAPING_COUNTER} operations")
        success = sync_to_database()
        if success:
            print("✅ Periodic database sync completed!")
        else:
            print("⚠️ Periodic database sync failed")
        print("⏸️ Pausing for 3 seconds before continuing...")
        import time
        time.sleep(3)
        print("🚀 Resuming scraping operations...\n")

# ---------- MERGE ENRICHMENT ----------
def merge_enrichment(REVIEW_OUTPUT_FILE, ENRICHMENT_OUTPUT_FILE):
    try:
        if not os.path.exists(REVIEW_OUTPUT_FILE):
            print("⚠️ No review file found to merge.")
            return False
        if not os.path.exists(ENRICHMENT_OUTPUT_FILE):
            print("⚠️ No enrichment file found to merge.")
            return False

        print("\n🔄 Merging enrichment data into review file...")
        reviews = pd.read_excel(REVIEW_OUTPUT_FILE)
        enriched = pd.read_excel(ENRICHMENT_OUTPUT_FILE)

        print(f"📊 Reviews: {len(reviews)} records")
        print(f"📊 Enrichment: {len(enriched)} records")

        enrichment_cols = ["Company Website", "Company Email", "Company Phone", 
                          "Company LinkedIn", "Reviewer LinkedIn"]
        merge_keys = ["Reviewer Company", "Reviewer Name"]

        for col in enrichment_cols:
            if col not in reviews.columns:
                reviews[col] = "N/A"

        merged = pd.merge(
            reviews, enriched[merge_keys + enrichment_cols],
            on=merge_keys, how="left", suffixes=("", "_enriched")
        )

        for col in enrichment_cols:
            if f"{col}_enriched" in merged.columns:
                mask = (merged[col].isna()) | (merged[col] == "N/A") | (merged[col] == "")
                merged.loc[mask, col] = merged.loc[mask, f"{col}_enriched"]
                merged.drop(columns=[f"{col}_enriched"], inplace=True)

        merged.to_excel(REVIEW_OUTPUT_FILE, index=False)
        
        enriched_count = 0
        for col in enrichment_cols:
            enriched_count += len(merged[merged[col] != "N/A"])
        
        print(f"✅ Successfully merged enrichment data!")
        print(f"📈 Total enriched fields: {enriched_count}")
        return True

    except Exception as e:
        print(f"❌ Failed to merge enrichment: {e}")
        return False

def check_and_merge_periodic():
    """Check if it's time for a periodic merge and perform it"""
    global SCRAPING_COUNTER, MERGE_INTERVAL, REVIEW_OUTPUT_FILE, ENRICHMENT_OUTPUT_FILE
    global SQL_ENABLED
    
    if SCRAPING_COUNTER % MERGE_INTERVAL == 0 and SCRAPING_COUNTER > 0:
        print(f"\n🔄 Periodic merge triggered after {SCRAPING_COUNTER} scraping operations")
        merge_enrichment(REVIEW_OUTPUT_FILE, ENRICHMENT_OUTPUT_FILE)
        
        if SQL_ENABLED:
            print("🔄 Syncing enrichment data to database...")
            sync_to_database()
        
        print("⏸️ Pausing for 2 seconds before continuing...")
        import time
        time.sleep(2)
        print("🚀 Resuming scraping operations...\n")

def find_resume_page(base_url):
    """Find the last page that was being processed"""
    global COMPANY_TRACK_FILE
    
    if not os.path.exists(COMPANY_TRACK_FILE):
        print("📝 No existing progress file found. Starting from page 0.")
        return 0
    
    try:
        progress_df = pd.read_excel(COMPANY_TRACK_FILE)
        if progress_df.empty:
            return 0
            
        incomplete = progress_df[progress_df["Review Done"] == 0]
        if incomplete.empty:
            print("✅ All companies in progress file are complete!")
            return -1
        
        print(f"📊 Progress summary:")
        print(f"   - Total companies tracked: {len(progress_df)}")
        print(f"   - Completed: {len(progress_df[progress_df['Review Done'] == 1])}")
        print(f"   - Remaining: {len(incomplete)}")
        
        return 0
        
    except Exception as e:
        print(f"⚠️ Error reading progress file: {e}")
        return 0

# ---------- CAPTCHA CHECK ----------
async def detect_captcha(page):
    return (
        await page.locator("text=Checking if the site connection is secure").count() > 0 or
        await page.locator("iframe[src*='captcha']").count() > 0 or
        await page.locator("text=Please verify you are a human").count() > 0
    )

# ---------- SIMPLIFIED DUCKDUCKGO SEARCH ----------
async def search_duckduckgo_first_result(playwright, query, max_retries=3):
    """Search DuckDuckGo and return the first result link"""
    for attempt in range(max_retries):
        browser = None
        try:
            print(f"🔎 DuckDuckGo search: {query}")
            browser = await playwright.chromium.launch(headless=False)
            context = await browser.new_context()
            page = await context.new_page()

            url = f"https://duckduckgo.com/?q={query.replace(' ', '+')}"
            await page.goto(url, timeout=100000)

            await page.wait_for_selector("a[data-testid='result-title-a']", timeout=10000)
            
            # FIXED: Get all result links and process them
            result_links = page.locator("a[data-testid='result-title-a']")
            link_count = await result_links.count()
            
            if link_count == 0:
                print("⚠️ No search results found")
                return "N/A"
            
            # Get the first result
            first_link = result_links.first
            href = await first_link.get_attribute("href")
            
            if href:
                print(f"✅ Found first result: {href}")
                return href
            else:
                print(f"⚠️ No href found in first result")
                return "N/A"
                
        except Exception as e:
            print(f"❌ DuckDuckGo attempt {attempt + 1} failed: {e}")
            await asyncio.sleep(2)
        finally:
            try:
                if browser: 
                    await browser.close()
            except Exception as e:
                print(f"⚠️ Error closing browser: {e}")

    return "N/A"

async def extract_info_from_website(playwright, url):
    try:
        browser = await playwright.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()
        await page.goto(url, timeout=100000)
        
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await asyncio.sleep(3)
        
        content = await page.content()
        emails = re.findall(EMAIL_REGEX, content)
        
        phones = re.findall(PHONE_REGEX, content)
        valid_phones = []
        for phone in phones:
            phone_clean = re.sub(r'[-.\s]', '', phone)
            if (len(phone_clean) >= 10 and 
                not re.search(r'19\d{2}|20\d{2}', phone_clean) and
                not re.search(r'\d{1,2}[/-]\d{1,2}[/-]\d{2,4}', phone)):
                valid_phones.append(phone)
        
        await browser.close()
        return emails[0] if emails else "N/A", valid_phones[0] if valid_phones else "N/A"
    except Exception as e:
        print(f"⚠️ Extraction failed: {e}")
        return "N/A", "N/A"

# ---------- ENRICHMENT LOOP ----------
async def enrichment_loop(poll_interval=60):
    global REVIEW_OUTPUT_FILE, ENRICHMENT_OUTPUT_FILE, SCRAPING_COUNTER
    global SQL_CLIENT, SQL_ENABLED

    print("🟢 Enrichment loop started.")
    
    if not os.path.exists(REVIEW_OUTPUT_FILE):
        empty_df = pd.DataFrame(columns=[
            "ID", "Company Name", "Profile URL", "Page", "Project Title", 
            "Services", "Project Size", "Project Length", "Summary", "Rating",
            "Reviewer Name", "Reviewer Position", "Reviewer Company", "Verified",
            "Industry", "Location", "City", "Country", "Client Size", "Review Date",
            "Company Website", "Company Email", "Company Phone", "Company LinkedIn", "Reviewer LinkedIn"
        ])
        empty_df.to_excel(REVIEW_OUTPUT_FILE, index=False)
        print(f"📁 Created initial review file: {REVIEW_OUTPUT_FILE}")

    while True:
        try:
            df = pd.read_excel(REVIEW_OUTPUT_FILE)
            
            if os.path.exists(ENRICHMENT_OUTPUT_FILE):
                enriched_df = pd.read_excel(ENRICHMENT_OUTPUT_FILE)
                print(f"📂 Loaded existing enrichment file with {len(enriched_df)} records")
            else:
                enriched_df = pd.DataFrame(columns=[
                    "Reviewer Company", "Reviewer Name", "Reviewer Position",
                    "Company Website", "Company Email", "Company Phone", 
                    "Company LinkedIn", "Reviewer LinkedIn", "Date Enriched"
                ])
                print("📝 Created new enrichment file")

            updated = False
            async with async_playwright() as p:
                seen = set()
                for idx, row in df.iterrows():
                    company = str(row.get("Reviewer Company", "")).strip()
                    name = str(row.get("Reviewer Name", "")).strip()
                    position = str(row.get("Reviewer Position", "")).strip()

                    if not company or company == "N/A":
                        continue

                    unique_key = f"{company}_{name}_{position}"
                    if unique_key in seen:
                        continue

                    existing_record = enriched_df[
                        (enriched_df["Reviewer Company"] == company) & 
                        (enriched_df["Reviewer Name"] == name) &
                        (enriched_df["Reviewer Position"] == position)
                    ]
                    
                    if not existing_record.empty:
                        print(f"⏩ Skipping {company} - {name} (already enriched)")
                        seen.add(unique_key)
                        continue

                    print(f"\n🔍 Enriching: {company} - {name} - {position}")
                    seen.add(unique_key)

                    # SIMPLIFIED: Just search for company website
                    website_url = await search_duckduckgo_first_result(p, f'{company} official website')
                    email, phone = await extract_info_from_website(p, website_url) if website_url != "N/A" else ("N/A", "N/A")
                    
                    # SIMPLIFIED: Just search "company linkedin profile" - first result
                    linkedin_company = await search_duckduckgo_first_result(p, f'{company} linkedin profile')
                    
                    # SIMPLIFIED: Just search "name linkedin profile" - first result
                    linkedin_reviewer = await search_duckduckgo_first_result(p, f'{name} linkedin profile') if name and name != "N/A" else "N/A"

                    new_record = {
                        "Reviewer Company": company,
                        "Reviewer Name": name,
                        "Reviewer Position": position,
                        "Company Website": website_url,
                        "Company Email": email,
                        "Company Phone": phone,
                        "Company LinkedIn": linkedin_company,
                        "Reviewer LinkedIn": linkedin_reviewer,
                        "Date Enriched": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    }
                    
                    enriched_df = pd.concat([enriched_df, pd.DataFrame([new_record])], ignore_index=True)
                    enriched_df.to_excel(ENRICHMENT_OUTPUT_FILE, index=False)
                    print(f"✅ Enriched and saved: {company} - {name}")
                    print(f"   🌐 Website: {website_url}")
                    print(f"   📧 Email: {email}")
                    print(f"   📞 Phone: {phone}")
                    print(f"   💼 Company LinkedIn: {linkedin_company}")
                    print(f"   👤 Reviewer LinkedIn: {linkedin_reviewer}")
                    updated = True

                    if SQL_CLIENT and SQL_ENABLED:
                        print("   🔄 Syncing enrichment to database...")
                        org_id = ensure_organization_exists(company)
                        if org_id:
                            SQL_CLIENT.update_organization_from_enrichment(org_id, new_record)
                            print(f"   ✅ Database updated for reviewer company: {company}")
                            
                            if name and name != "N/A":
                                contact_data = {
                                    'Reviewer Name': name,
                                    'Reviewer Position': position,
                                    'Reviewer LinkedIn': linkedin_reviewer,
                                    'Reviewer Company': company
                                }
                                if SQL_CLIENT.insert_contact_person(org_id, contact_data, "Clutch"):
                                    print(f"   ✅ Contact LinkedIn updated: {name}")
                        else:
                            print(f"   ⚠️ Could not create/find organization: {company}")

                    SCRAPING_COUNTER += 1
                    check_and_merge_periodic()
                    check_and_sync_periodic()

            if not updated:
                print("⏸ No new companies to enrich.")
        except Exception as e:
            print(f"💥 Enrichment error: {e}")
            import traceback
            traceback.print_exc()
        await asyncio.sleep(poll_interval)

# ---------- SCRAPING FUNCTIONS ----------
async def scrape_companies_on_page(page, page_number, base_url):
    global COMPANY_TRACK_FILE

    url = f"{base_url}?page={page_number}" if page_number > 0 else base_url
    print(f"\n🌐 Visiting: {url}")

    max_retries = 3
    retries = 0
    while retries <= max_retries:
        try:
            response = await page.goto(url, timeout=60000)
            if not response or response.status != 200:
                raise Exception(f"Bad response: {response.status if response else 'None'}")
            break
        except Exception as e:
            retries += 1
            print(f"⚠️ Failed to load page {page_number} (attempt {retries}): {e}")
            if retries > max_retries:
                print("❌ Giving up on this page.")
                return [], []
            await asyncio.sleep(3)

    await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    await asyncio.sleep(1)

    companies = page.locator(".provider")
    count = await companies.count()
    urls = []

    for i in range(count):
        company = companies.nth(i)
        try:
            name_el = company.locator(".provider__title-link")
            if not await name_el.is_visible(timeout=1000):
                continue
            name = (await name_el.inner_text()).strip()
            href = await name_el.get_attribute("href")
            if not href or href.startswith("/redirect") or href.startswith("https://r.clutch.co/redirect"):
                continue
            profile_url = href if href.startswith("http") else f"https://clutch.co{href}"
            company_id = generate_id(profile_url)
            try:
                review_el = company.locator(".sg-rating__reviews")
                review_text = await review_el.inner_text(timeout=1000)
                review_count = int(review_text.strip().split()[0])
            except TimeoutError:
                review_count = 0
            urls.append((company_id, name, profile_url, review_count))
        except Exception as e:
            print(f"❌ Error parsing company: {e}")
            continue

    df = pd.DataFrame(urls, columns=["ID", "Company Name", "Profile URL", "Review Count"])
    df["Reviews Fetched"] = 0
    df["Review Done"] = 0
    df["Date Created"] = ""
    df["Date Updated"] = ""

    if os.path.exists(COMPANY_TRACK_FILE):
        old_df = pd.read_excel(COMPANY_TRACK_FILE)
        df = pd.concat([old_df, df], ignore_index=True)
        df.drop_duplicates(subset="ID", keep="first", inplace=True)

    df.to_excel(COMPANY_TRACK_FILE, index=False)
    return df["Company Name"].tolist(), df["Profile URL"].tolist()

async def scrape_reviews(company_id, company_name, profile_url):
    global REVIEW_OUTPUT_FILE, COMPANY_TRACK_FILE, SCRAPING_COUNTER

    all_reviews = []
    page_number = 0
    reviews_found = False
    consecutive_failures = 0
    MAX_CONSECUTIVE_FAILURES = 2

    async with async_playwright() as p:
        while True:
            url = profile_url if page_number == 0 else f"{profile_url}?page={page_number}"
            print(f"\n🌐 Scraping reviews page {page_number}: {url}")

            browser = await p.chromium.launch(headless=False)
            context = await browser.new_context()
            page = await context.new_page()

            try:
                try:
                    response = await page.goto(url, wait_until="domcontentloaded", timeout=50000)
                    if not response or response.status != 200:
                        print(f"❌ Bad response: {response.status if response else 'None'}")
                        consecutive_failures += 1
                        await browser.close()
                        
                        if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                            print(f"❌ Stopping after {consecutive_failures} consecutive page load failures")
                            break
                        else:
                            print(f"⚠️ Retrying next page... (failure {consecutive_failures}/{MAX_CONSECUTIVE_FAILURES})")
                            page_number += 1
                            continue
                    
                    consecutive_failures = 0
                    
                    await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    await asyncio.sleep(1)
                    
                    print("⏳ Waiting for reviews to load...")
                    await page.wait_for_selector(".profile-review", timeout=15000)
                    await page.wait_for_load_state('networkidle', timeout=20000)
                    
                    await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    await asyncio.sleep(1)
                    
                except TimeoutError as e:
                    print(f"⏰ Timeout waiting for reviews on page {page_number}")
                    consecutive_failures += 1
                    await browser.close()
                    
                    if page_number > 0:
                        print(f"📄 Likely reached the last page (page {page_number} has no reviews)")
                        break
                    else:
                        print(f"❌ First page timeout - this is an error")
                        break
                    
                except Exception as e:
                    print(f"❌ Failed to load page {page_number}: {e}")
                    consecutive_failures += 1
                    await browser.close()
                    
                    if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                        print(f"❌ Stopping after {consecutive_failures} consecutive failures")
                        break
                    else:
                        page_number += 1
                        continue

                reviews = page.locator(".profile-review")
                review_count = await reviews.count()
                
                if review_count == 0:
                    print(f"🚫 No reviews found on page {page_number} - reached the end")
                    await browser.close()
                    break

                print(f"📝 Found {review_count} reviews on page {page_number}")
                reviews_found = True
                consecutive_failures = 0

                for i in range(review_count):
                    try:
                        print(f"  📖 Processing review {i+1}/{review_count}...")
                        review = reviews.nth(i)
                        
                        try:
                            title_el = review.locator("h3").first
                            title = await title_el.text_content(timeout=5000) if await title_el.count() > 0 else "N/A"
                            title = title.strip() if title else "N/A"
                        except:
                            title = "N/A"
                            
                        try:
                            services_container = review.locator(".data--item:has(.icon_portfolio) .data--item__list")
                            services_elements = services_container.locator(".profile-review__data-item")
                            services_raw = []
                            for j in range(await services_elements.count()):
                                service_text = await services_elements.nth(j).text_content(timeout=3000)
                                if service_text and service_text.strip():
                                    services_raw.append(service_text.strip())
                            services_str = ", ".join(services_raw) if services_raw else "N/A"
                        except:
                            services_str = "N/A"

                        try:
                            project_size_el = review.locator('.data--item:has(.icon_tag)')
                            project_size = await project_size_el.text_content(timeout=3000) if await project_size_el.count() > 0 else "N/A"
                            project_size = project_size.strip().replace('Project size', '').strip() if project_size else "N/A"
                        except:
                            project_size = "N/A"

                        try:
                            project_length_el = review.locator('.data--item:has(.icon_calendar)')
                            project_length = await project_length_el.text_content(timeout=3000) if await project_length_el.count() > 0 else "N/A"
                            project_length = project_length.strip().replace('Project length', '').strip() if project_length else "N/A"
                        except:
                            project_length = "N/A"

                        summary = "N/A"
                        try:
                            quote_el = review.locator(".profile-review__quote")
                            if await quote_el.count() > 0:
                                summary = await quote_el.text_content(timeout=3000) or "N/A"
                                summary = summary.strip() if summary else "N/A"
                        except:
                            summary = "N/A"

                        try:
                            rating_el = review.locator(".sg-rating__number").first
                            rating = await rating_el.text_content(timeout=3000) if await rating_el.count() > 0 else "N/A"
                            rating = rating.strip() if rating else "N/A"
                        except:
                            rating = "N/A"

                        try:
                            reviewer_name_el = review.locator(".reviewer_card--name")
                            reviewer_name = await reviewer_name_el.text_content(timeout=3000) if await reviewer_name_el.count() > 0 else "N/A"
                            reviewer_name = reviewer_name.strip() if reviewer_name else "N/A"
                        except:
                            reviewer_name = "N/A"

                        try:
                            reviewer_position_el = review.locator(".reviewer_position")
                            reviewer_position = await reviewer_position_el.text_content(timeout=3000) if await reviewer_position_el.count() > 0 else "N/A"
                            reviewer_position = reviewer_position.strip() if reviewer_position else "N/A"
                        except:
                            reviewer_position = "N/A"

                        reviewer_company = "N/A"
                        if reviewer_position != "N/A" and "," in reviewer_position:
                            reviewer_company = reviewer_position.rsplit(",", 1)[-1].strip()

                        try:
                            verified_el = review.locator(".profile-review__reviewer-verification-badge-title").first
                            verified_status = await verified_el.text_content(timeout=3000) if await verified_el.count() > 0 else "Unverified"
                            verified_status = verified_status.strip() if verified_status else "Unverified"
                        except:
                            verified_status = "Unverified"

                        industry = "N/A"
                        location = "N/A"
                        client_size = "N/A"
                        try:
                            industry_el = review.locator('.reviewer_list--item:has(.icon_industry) .reviewer_list__details-title')
                            industry = await industry_el.text_content(timeout=3000) if await industry_el.count() > 0 else "N/A"
                            industry = industry.strip() if industry else "N/A"
                            
                            location_el = review.locator('.reviewer_list--item:has(.icon_pin) .reviewer_list__details-title')
                            location = await location_el.text_content(timeout=3000) if await location_el.count() > 0 else "N/A"
                            location = location.strip() if location else "N/A"
                            
                            client_size_el = review.locator('.reviewer_list--item:has(.icon_person__heavy) .reviewer_list__details-title')
                            client_size = await client_size_el.text_content(timeout=3000) if await client_size_el.count() > 0 else "N/A"
                            client_size = client_size.strip() if client_size else "N/A"
                        except:
                            pass

                        city, country = ("N/A", "N/A")
                        if location != "N/A" and "," in location:
                            parts = location.rsplit(",", 1)
                            city = parts[0].strip()
                            country = parts[1].strip()

                        review_date = "N/A"
                        try:
                            date_el = review.locator(".profile-review__date")
                            review_date = await date_el.text_content(timeout=3000) if await date_el.count() > 0 else "N/A"
                            review_date = review_date.strip() if review_date else "N/A"
                        except:
                            review_date = "N/A"

                        all_reviews.append({
                            "ID": company_id,
                            "Company Name": company_name,
                            "Profile URL": profile_url,
                            "Page": page_number,
                            "Project Title": title,
                            "Services": services_str,
                            "Project Size": project_size,
                            "Project Length": project_length,
                            "Summary": summary,
                            "Rating": rating,
                            "Reviewer Name": reviewer_name,
                            "Reviewer Position": reviewer_position,
                            "Reviewer Company": reviewer_company,
                            "Verified": verified_status,
                            "Industry": industry,
                            "Location": location,
                            "City": city,
                            "Country": country,
                            "Client Size": client_size,
                            "Review Date": review_date,
                            "Company Website": "N/A",
                            "Company Email": "N/A",
                            "Company Phone": "N/A",
                            "Company LinkedIn": "N/A",
                            "Reviewer LinkedIn": "N/A"
                        })
                        
                        print(f"  ✅ Review {i+1} processed successfully")

                    except Exception as e:
                        print(f"⚠️ Skipping review {i+1}: {e}")
                        continue

                await browser.close()
                
                print(f"✅ Page {page_number} completed. Moving to page {page_number + 1}...")
                page_number += 1
                
            except Exception as e:
                print(f"❌ Error scraping page {page_number}: {e}")
                await browser.close()
                consecutive_failures += 1
                
                if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    print(f"❌ Stopping after {consecutive_failures} consecutive failures")
                    break
                else:
                    page_number += 1
                    continue

    if not reviews_found or len(all_reviews) == 0:
        print(f"🚫 No reviews were successfully extracted for {company_name}. Skipping file updates.")
        return

    if not os.path.exists(REVIEW_OUTPUT_FILE):
        empty_df = pd.DataFrame(columns=[
            "ID", "Company Name", "Profile URL", "Page", "Project Title", 
            "Services", "Project Size", "Project Length", "Summary", "Rating",
            "Reviewer Name", "Reviewer Position", "Reviewer Company", "Verified",
            "Industry", "Location", "City", "Country", "Client Size", "Review Date",
            "Company Website", "Company Email", "Company Phone", "Company LinkedIn", "Reviewer LinkedIn"
        ])
        empty_df.to_excel(REVIEW_OUTPUT_FILE, index=False)
        print(f"📁 Created review file: {REVIEW_OUTPUT_FILE}")

    df_new = pd.DataFrame(all_reviews)
    
    if os.path.exists(REVIEW_OUTPUT_FILE):
        try:
            df_existing = pd.read_excel(REVIEW_OUTPUT_FILE)
            df_combined = pd.concat([df_existing, df_new], ignore_index=True)
        except Exception as e:
            print(f"❌ Failed to read existing review file: {e}")
            df_combined = df_new
    else:
        df_combined = df_new

    df_combined.drop_duplicates(subset=["ID", "Project Title", "Reviewer Name", "Reviewer Company"], inplace=True)

    try:
        df_combined.to_excel(REVIEW_OUTPUT_FILE, index=False)
        print(f"💾 Excel updated with {len(df_new)} reviews for '{company_name}'. Total rows: {len(df_combined)}")
    except Exception as e:
        print(f"❌ Failed to write review file: {e}")
        return

    if os.path.exists(COMPANY_TRACK_FILE):
        progress_df = pd.read_excel(COMPANY_TRACK_FILE)
        idx = progress_df[progress_df["ID"] == company_id].index
        if len(idx) == 0:
            print(f"⚠️ Company ID {company_id} not found in progress file.")
            return

        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        old_done = progress_df.loc[idx, "Review Done"].values[0]
        old_count = progress_df.loc[idx, "Review Count"].values[0]
        actual_count = len(all_reviews)

        if old_done != 1 and actual_count > 0:
            progress_df.at[idx[0], "Date Created"] = current_time
            progress_df.at[idx[0], "Review Done"] = 1
            progress_df.at[idx[0], "Review Count"] = actual_count
            progress_df.at[idx[0], "Reviews Fetched"] = actual_count
            print("🟢 First-time scrape complete.")

        elif old_done == 1 and actual_count != old_count and actual_count > 0:
            progress_df.at[idx[0], "Date Updated"] = current_time
            progress_df.at[idx[0], "Review Count"] = actual_count
            progress_df.at[idx[0], "Reviews Fetched"] = actual_count
            print("🔄 Count mismatch — updated.")
        else:
            print("⏩ No update needed.")

        progress_df.to_excel(COMPANY_TRACK_FILE, index=False)
        print("📁 Company progress file updated.")

    SCRAPING_COUNTER += 1
    check_and_merge_periodic()
    check_and_sync_periodic()


# ---------- MAIN WRAPPER ----------
async def wrapper(base_url):
    global COMPANY_TRACK_FILE, SKIP_UPDATES, SCRAPING_COUNTER, REVIEW_OUTPUT_FILE

    if not os.path.exists(REVIEW_OUTPUT_FILE):
        empty_df = pd.DataFrame(columns=[
            "ID", "Company Name", "Profile URL", "Page", "Project Title", 
            "Services", "Project Size", "Project Length", "Summary", "Rating",
            "Reviewer Name", "Reviewer Position", "Reviewer Company", "Verified",
            "Industry", "Location", "City", "Country", "Client Size", "Review Date",
            "Company Website", "Company Email", "Company Phone", "Company LinkedIn", "Reviewer LinkedIn"
        ])
        empty_df.to_excel(REVIEW_OUTPUT_FILE, index=False)
        print(f"📁 Created initial review file: {REVIEW_OUTPUT_FILE}")

    if SKIP_UPDATES and os.path.exists(COMPANY_TRACK_FILE):
        print("🚀 Skip updates mode enabled. Processing incomplete companies first...")
        
        progress_df = pd.read_excel(COMPANY_TRACK_FILE)
        incomplete_companies = progress_df[progress_df["Review Done"] == 0]
        
        if not incomplete_companies.empty:
            print(f"📋 Found {len(incomplete_companies)} incomplete companies to process:")
            
            for idx, row in incomplete_companies.iterrows():
                company_name = row["Company Name"]
                profile_url = row["Profile URL"]
                company_id = row["ID"]
                
                print(f"🔄 Processing incomplete: {company_name}")
                await scrape_reviews(company_id, company_name, profile_url)
        else:
            print("✅ No incomplete companies found in progress file.")
    
    resume_page = find_resume_page(base_url)
    if resume_page == -1:
        if os.path.exists(COMPANY_TRACK_FILE):
            progress_df = pd.read_excel(COMPANY_TRACK_FILE)
            resume_page = len(progress_df) // 20
        else:
            resume_page = 0
    
    page_number = resume_page
    print(f"🎯 Starting from page: {page_number}")
    
    while True:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=False)
            context = await browser.new_context()
            page = await context.new_page()
            company_names, profile_urls = await scrape_companies_on_page(page, page_number, base_url)
            await browser.close()

        if not company_names:
            print(f"✅ No companies found on page {page_number}. Ending.")
            break

        progress_df = pd.read_excel(COMPANY_TRACK_FILE)
        for company_name, profile_url in zip(company_names, profile_urls):
            row = progress_df[progress_df["Profile URL"] == profile_url]
            if not row.empty:
                review_done = row.iloc[0]["Review Done"]
                existing_count = row.iloc[0]["Review Count"]
                company_id = row.iloc[0]["ID"]
                
                if SKIP_UPDATES and review_done == 1:
                    print(f"⏩ Skipping {company_name} (skip updates mode enabled)")
                    continue
                
                if not SKIP_UPDATES and review_done == 1 and os.path.exists(REVIEW_OUTPUT_FILE):
                    df_reviews = pd.read_excel(REVIEW_OUTPUT_FILE)
                    actual_count = len(df_reviews[df_reviews["ID"] == company_id])
                    if actual_count == existing_count:
                        print(f"⏩ Skipping {company_name} (already done)")
                        continue
                    else:
                        print(f"🔄 Rescraping {company_name} (count mismatch)")
                        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        progress_df.loc[progress_df["ID"] == company_id, "Date Updated"] = current_time
                        progress_df.to_excel(COMPANY_TRACK_FILE, index=False)
                        
                await scrape_reviews(company_id, company_name, profile_url)

        page_number += 1

# ---------- GRACEFUL SHUTDOWN HANDLER ----------
def handle_shutdown():
    """Handle graceful shutdown and merge files"""
    global REVIEW_OUTPUT_FILE, ENRICHMENT_OUTPUT_FILE, SCRAPING_COUNTER, SQL_CLIENT, SQL_ENABLED
    
    print("\n🛑 Shutting down gracefully...")
    print(f"📊 Total scraping operations completed: {SCRAPING_COUNTER}")
    
    if REVIEW_OUTPUT_FILE and ENRICHMENT_OUTPUT_FILE:
        print("🔄 Attempting final merge of enrichment data...")
        merge_enrichment(REVIEW_OUTPUT_FILE, ENRICHMENT_OUTPUT_FILE)
    
    if SQL_ENABLED and SQL_CLIENT:
        print("🔄 Performing final database sync and fixing foreign key issues...")
        fix_sql_foreign_key_issues()
        sync_to_database()
        
        print("\n📊 Final Database Statistics:")
        stats = SQL_CLIENT.get_statistics()
        for key, value in stats.items():
            print(f"   {key}: {value}")
        
        SQL_CLIENT.disconnect()
    
    print("👋 Program ended gracefully.")

# ---------- MAIN ----------
async def main():
    global COMPANY_TRACK_FILE, REVIEW_OUTPUT_FILE, ENRICHMENT_OUTPUT_FILE
    global SKIP_UPDATES, MERGE_INTERVAL, SQL_CLIENT, SQL_ENABLED
    global SQL_SERVER, SQL_DATABASE, DB_SYNC_INTERVAL

    base_url = input("🔗 Enter the base URL (e.g., https://clutch.co/web-developers): ").strip()
    if not base_url.startswith("http"):
        print("❌ Invalid URL.")
        return

    slug = get_slug_from_url(base_url)

    COMPANY_TRACK_FILE = sanitize_filename(slug, "company_progress", ".xlsx")
    REVIEW_OUTPUT_FILE = sanitize_filename(slug, "reviews", ".xlsx")
    ENRICHMENT_OUTPUT_FILE = sanitize_filename(slug, "enriched", ".xlsx")

    print(f"📁 Files will be saved as:")
    print(f"   - Company progress: {COMPANY_TRACK_FILE}")
    print(f"   - Reviews: {REVIEW_OUTPUT_FILE}")
    print(f"   - Enrichment: {ENRICHMENT_OUTPUT_FILE}")

    print("\n" + "="*50)
    print("SQL SERVER CONFIGURATION")
    print("="*50)
    
    print(f"\n🖥️  Server:   {SQL_SERVER}")
    print(f"🗄️  Database: {SQL_DATABASE}")
    
    SQL_CLIENT = SQLServerIntegration(SQL_SERVER, SQL_DATABASE, trusted_connection=True)
    
    if SQL_CLIENT.connect():
        SQL_ENABLED = True
        print("✅ SQL Server connected successfully!")
        
        fix_sql_foreign_key_issues()
        
        stats = SQL_CLIENT.get_statistics()
        if stats:
            print("\n📊 Current Database Statistics:")
            for key, value in stats.items():
                print(f"   {key}: {value}")
        
        sync_input = input(f"\n🔄 Database sync interval (default: {DB_SYNC_INTERVAL} operations): ").strip()
        if sync_input.isdigit() and int(sync_input) > 0:
            DB_SYNC_INTERVAL = int(sync_input)
        print(f"✅ Database will sync every {DB_SYNC_INTERVAL} operations")
    else:
        print("❌ Database connection failed — continuing without database")
        SQL_ENABLED = False

    print("\n" + "="*50)
    print("SCRAPING CONFIGURATION")
    print("="*50)
    
    skip_choice = input("\n🔄 Skip update checking and resume from last position? (y/n): ").strip().lower()
    if skip_choice in ['y', 'yes']:
        SKIP_UPDATES = True
        print("✅ Update checking disabled. Will skip already completed companies.")
    else:
        SKIP_UPDATES = False
        print("🔍 Update checking enabled. Will verify completed companies for changes.")

    MERGE_INTERVAL = 1
    print(f"🔄 Merge interval set to {MERGE_INTERVAL} (immediate merging after each operation)")

    print(f"\n🔄 Merging will occur after EACH scraping/enrichment operation.")
    if SQL_ENABLED:
        print(f"💾 Database sync will occur every {DB_SYNC_INTERVAL} scraping operations.")
    print("📊 Scraping operations include both review scraping and enrichment tasks.")
    
    print("\n" + "="*50)
    print("STARTING SCRAPER")
    print("="*50)

    scraper = asyncio.create_task(wrapper(base_url))
    enricher = asyncio.create_task(enrichment_loop())

    try: 
        await asyncio.gather(scraper, enricher)
    except asyncio.CancelledError:
        print("❌ Tasks cancelled.")
    except KeyboardInterrupt:
        print("🛑 Interrupted by user.")
    finally:
        handle_shutdown()


if __name__ == "__main__":
    atexit.register(handle_shutdown)
    
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("👋 Gracefully exiting...")