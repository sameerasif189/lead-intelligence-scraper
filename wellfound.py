from playwright.sync_api import sync_playwright
import pandas as pd
import time
import re
import os
from datetime import datetime
import pyodbc
import math
import hashlib


def apply_stealth(page):
    """Apply anti-detection stealth scripts directly — no external package needed."""
    page.add_init_script("""
        // Remove webdriver flag
        Object.defineProperty(navigator, 'webdriver', { get: () => undefined });

        // Fake chrome runtime
        window.chrome = {
            runtime: {},
            loadTimes: function() { return {}; },
            csi: function() { return {}; },
            app: { isInstalled: false },
        };

        // Fake plugins
        Object.defineProperty(navigator, 'plugins', {
            get: () => {
                return [
                    { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer' },
                    { name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai' },
                    { name: 'Native Client', filename: 'internal-nacl-plugin' },
                ];
            }
        });

        // Fake languages
        Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });

        // Fake permissions
        const originalQuery = window.navigator.permissions.query;
        window.navigator.permissions.query = (parameters) =>
            parameters.name === 'notifications'
                ? Promise.resolve({ state: Notification.permission })
                : originalQuery(parameters);

        // Hide automation-related properties
        delete navigator.__proto__.webdriver;

        // Fake connection info
        Object.defineProperty(navigator, 'connection', {
            get: () => ({ effectiveType: '4g', rtt: 50, downlink: 10, saveData: false })
        });

        // Override toString to hide native code modifications
        const origToString = Function.prototype.toString;
        Function.prototype.toString = function() {
            if (this === Function.prototype.toString) return 'function toString() { [native code] }';
            return origToString.call(this);
        };
    """)


class WellfoundSQLIntegration:
    """SQL Server integration for Wellfound - same pattern as LinkedIn scraper"""

    def __init__(self, server, database):
        self.server = server
        self.database = database
        self.connection_string = (
            f"DRIVER={{ODBC Driver 17 for SQL Server}};"
            f"SERVER={server};"
            f"DATABASE={database};"
            f"Trusted_Connection=yes;"
        )
        self.conn = None
        self.source_id = None

    def test_connection(self):
        try:
            conn = pyodbc.connect(self.connection_string, timeout=5)
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.close()
            conn.close()
            return True
        except Exception as e:
            print(f"❌ Database connection test failed: {e}")
            return False

    def connect(self):
        try:
            if self.conn is None or not self._is_connection_alive():
                self.conn = pyodbc.connect(self.connection_string)
            return True
        except Exception as e:
            print(f"❌ Database connection error: {e}")
            return False

    def _is_connection_alive(self):
        try:
            if self.conn:
                cursor = self.conn.cursor()
                cursor.execute("SELECT 1")
                cursor.close()
                return True
        except:
            return False
        return False

    def close(self):
        if self.conn:
            try:
                self.conn.close()
                self.conn = None
            except:
                pass

    def ensure_source_exists(self):
        try:
            cursor = self.conn.cursor()
            cursor.execute("SELECT SourceID FROM Source WHERE SourceName = 'Wellfound'")
            result = cursor.fetchone()
            if not result:
                cursor.execute("SELECT ISNULL(MAX(SourceID), 0) + 1 FROM Source")
                next_id = cursor.fetchone()[0]
                cursor.execute("""
                    INSERT INTO Source (SourceID, SourceName, Website, DateCreated)
                    VALUES (?, 'Wellfound', 'https://wellfound.com', GETDATE())
                """, next_id)
                self.conn.commit()
                print(f"✅ Wellfound source added to database (ID: {next_id})")
                cursor.close()
                return next_id
            else:
                source_id = result[0]
                print(f"✅ Wellfound source already exists (ID: {source_id})")
                cursor.close()
                return source_id
        except Exception as e:
            print(f"⚠️ Error ensuring source exists: {e}")
            self.conn.rollback()
            return None

    def verify_tables(self):
        if not self.connect():
            return False
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES
                WHERE TABLE_NAME IN ('Source', 'OrganizationInfo', 'ContactPersonInfo', 'Jobs')
            """)
            table_count = cursor.fetchone()[0]
            if table_count < 4:
                print("❌ Error: Required tables do not exist!")
                cursor.close()
                return False
            self.source_id = self.ensure_source_exists()
            if not self.source_id:
                return False
            cursor.close()
            print("✅ Database tables verified")
            return True
        except Exception as e:
            print(f"❌ Error verifying tables: {e}")
            return False

    def clean_value(self, value):
        if value is None:
            return None
        if isinstance(value, float) and math.isnan(value):
            return None
        value_str = str(value).strip()
        if value_str.upper() in ['N/A', 'PENDING', '', 'NAN']:
            return None
        return value_str

    def normalize_company_name(self, name):
        if not name or str(name).strip() == '' or str(name).strip().upper() == 'N/A':
            return None
        normalized = str(name).strip().lower()
        normalized = normalized.replace('inc.', '').replace('llc', '').replace('ltd', '')
        normalized = normalized.replace('.', '').replace(',', '').strip()
        return normalized

    def find_organization_by_name(self, company_name):
        try:
            normalized = self.normalize_company_name(company_name)
            if not normalized:
                return None
            cursor = self.conn.cursor()
            cursor.execute("""
                SELECT OrganizationID FROM OrganizationInfo
                WHERE NormalizedName = ? AND BaseOrganizationID IS NULL AND SourceID = ?
            """, (normalized, self.source_id))
            row = cursor.fetchone()
            cursor.close()
            return row[0] if row else None
        except Exception as e:
            print(f"  ❌ Error finding organization: {e}")
            return None

    def get_or_create_organization(self, company_name, location='N/A', website='N/A',
                                    email='N/A', phone='N/A', client_size='N/A'):
        try:
            org_id = self.find_organization_by_name(company_name)
            if org_id:
                self._update_organization_extra_fields(org_id, client_size=client_size)
                return org_id

            normalized = self.normalize_company_name(company_name)

            cursor = self.conn.cursor()
            cursor.execute("""
                INSERT INTO OrganizationInfo
                    (BaseOrganizationID, CompanyName, NormalizedName, Location,
                     Website, Email, Phone, ClientSize, SourceID, DateCreated)
                VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, GETDATE())
            """, (company_name, normalized,
                  self.clean_value(location), self.clean_value(website),
                  self.clean_value(email), self.clean_value(phone),
                  self.clean_value(client_size), self.source_id))
            self.conn.commit()
            cursor.close()

            org_id = self.find_organization_by_name(company_name)
            if org_id:
                print(f"  ✅ Created company: {company_name} (ID: {org_id})")
            return org_id
        except Exception as e:
            print(f"  ❌ Error creating organization: {e}")
            self.conn.rollback()
            return None

    def _update_organization_extra_fields(self, org_id, client_size='N/A'):
        try:
            client_size_clean = self.clean_value(client_size)
            if client_size_clean:
                cursor = self.conn.cursor()
                cursor.execute("""
                    UPDATE OrganizationInfo
                    SET ClientSize = CASE WHEN ClientSize IS NULL OR LTRIM(RTRIM(ClientSize)) = ''
                        THEN ? ELSE ClientSize END,
                        DateUpdated = GETDATE()
                    WHERE OrganizationID = ?
                """, (client_size_clean, org_id))
                self.conn.commit()
                cursor.close()
        except Exception as e:
            print(f"  ⚠️ Error updating org fields: {e}")
            self.conn.rollback()

    def update_organization_contact_info(self, org_id, email='N/A', phone='N/A', website='N/A'):
        try:
            updates = []
            params = []

            def is_valid(v):
                if v is None:
                    return False
                if isinstance(v, float) and math.isnan(v):
                    return False
                return str(v).strip().upper() not in ['N/A', 'PENDING', '', 'NAN']

            if is_valid(email) and '@' in str(email):
                updates.append("Email = ?")
                params.append(str(email).strip())
            if is_valid(phone):
                updates.append("Phone = ?")
                params.append(str(phone).strip())
            if is_valid(website):
                ws = str(website).strip()
                if not ws.startswith('http'):
                    ws = 'https://' + ws
                updates.append("Website = ?")
                params.append(ws)

            if updates:
                updates.append("DateUpdated = GETDATE()")
                params.append(org_id)
                cursor = self.conn.cursor()
                cursor.execute(f"UPDATE OrganizationInfo SET {', '.join(updates)} WHERE OrganizationID = ?", params)
                self.conn.commit()
                cursor.close()
        except Exception as e:
            print(f"  ❌ Error updating organization: {e}")
            self.conn.rollback()

    def insert_job(self, job_data):
        if not self.connect():
            return False
        try:
            cursor = self.conn.cursor()
            cursor.execute("SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Jobs'")
            columns = [row[0] for row in cursor.fetchall()]

            mapping = {
                'JobID': job_data.get('job_id'),
                'Title': self.clean_value(job_data.get('title')) or 'N/A',
                'Company': self.clean_value(job_data.get('company')) or 'N/A',
                'Location': self.clean_value(job_data.get('location')) or 'N/A',
                'Description': self.clean_value(job_data.get('description')) or 'N/A',
                'PostedDate': self.clean_value(job_data.get('posted_date')) or 'N/A',
                'JobURL': self.clean_value(job_data.get('url')) or '',
                'OrganizationID': job_data.get('organization_id'),
                'SourceID': self.source_id,
            }

            insert_cols = []
            insert_vals = []
            insert_params = []
            for col, val in mapping.items():
                if col in columns:
                    insert_cols.append(col)
                    insert_vals.append('?')
                    insert_params.append(val)
            if 'ScrapedDate' in columns:
                insert_cols.append('ScrapedDate')
                insert_vals.append('GETDATE()')

            if not insert_cols:
                return False

            job_id = job_data.get('job_id')
            if 'JobID' in columns:
                cursor.execute("SELECT JobID FROM Jobs WHERE JobID = ?", job_id)
                if cursor.fetchone():
                    cursor.close()
                    return False

            cursor.execute(
                f"INSERT INTO Jobs ({', '.join(insert_cols)}) VALUES ({', '.join(insert_vals)})",
                insert_params
            )
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"  ❌ Error inserting job: {e}")
            self.conn.rollback()
            return False

    def get_existing_job_ids(self):
        try:
            cursor = self.conn.cursor()
            cursor.execute("SELECT JobID FROM Jobs WHERE SourceID = ?", self.source_id)
            job_ids = {str(row[0]) for row in cursor.fetchall() if row[0]}
            cursor.close()
            if job_ids:
                print(f"  📋 Found {len(job_ids)} existing jobs in database")
            return job_ids
        except Exception as e:
            print(f"  ⚠️ Error loading existing jobs: {e}")
            return set()

    def sync_excel_to_database(self, excel_df):
        if excel_df is None or excel_df.empty:
            return 0
        synced = 0
        print("\n📥 Syncing Excel data to database...")
        for _, row in excel_df.iterrows():
            job_id = row.get('job_id', 'N/A')
            if not job_id or job_id == 'N/A':
                continue
            try:
                cursor = self.conn.cursor()
                cursor.execute("SELECT JobID FROM Jobs WHERE JobID = ?", job_id)
                if cursor.fetchone():
                    cursor.close()
                    continue
                cursor.close()

                org_id = self.get_or_create_organization(
                    row.get('company', 'N/A'),
                    location=row.get('location', 'N/A'),
                    website=row.get('company_website', 'N/A'),
                    email=row.get('company_emails', 'N/A'),
                    phone=row.get('company_phones', 'N/A'),
                    client_size=row.get('employee_count', 'N/A')
                )
                if self.insert_job({
                    'job_id': job_id, 'title': row.get('title', 'N/A'),
                    'company': row.get('company', 'N/A'), 'location': row.get('location', 'N/A'),
                    'description': row.get('description', 'N/A'),
                    'posted_date': row.get('posted_date', 'N/A'),
                    'url': row.get('url', ''), 'organization_id': org_id
                }):
                    synced += 1
            except Exception as e:
                continue
        print(f"✅ Synced {synced} jobs" if synced else "✓ All Excel jobs already in database")
        return synced

    def get_statistics(self):
        if not self.connect():
            return None
        try:
            cursor = self.conn.cursor()
            stats = {}
            cursor.execute("SELECT COUNT(*) FROM Jobs WHERE SourceID = ?", self.source_id)
            stats['Total Jobs (Wellfound)'] = cursor.fetchone()[0]
            cursor.execute("""
                SELECT COUNT(*) FROM OrganizationInfo
                WHERE BaseOrganizationID IS NULL AND SourceID = ?
            """, self.source_id)
            stats['Total Companies'] = cursor.fetchone()[0]
            cursor.execute("""
                SELECT COUNT(*) FROM OrganizationInfo
                WHERE BaseOrganizationID IS NULL AND SourceID = ?
                AND ClientSize IS NOT NULL AND LTRIM(RTRIM(ClientSize)) != ''
            """, self.source_id)
            stats['Companies with Employee Count'] = cursor.fetchone()[0]
            cursor.execute("""
                SELECT COUNT(*) FROM OrganizationInfo
                WHERE BaseOrganizationID IS NULL AND SourceID = ?
                AND Website IS NOT NULL
            """, self.source_id)
            stats['Companies with Website'] = cursor.fetchone()[0]
            cursor.close()
            return stats
        except Exception as e:
            print(f"❌ Error getting statistics: {e}")
            return None


# ── Helpers ─────────────────────────────────────────────────────────────────────

def generate_job_id_hash(url, title, company):
    unique_string = f"{url}|{title}|{company}".strip().lower()
    return hashlib.md5(unique_string.encode('utf-8')).hexdigest()


def extract_contact_info(text):
    emails = []
    for m in re.finditer(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b', text):
        e = m.group(0).lower()
        if not any(ext in e for ext in ['.png', '.jpg', '.css', '.js', '.svg']):
            emails.append(e)
    phones = []
    for pattern in [r'\+\d{1,4}[\s.-]?\(?\d{1,4}\)?[\s.-]?\d{1,4}[\s.-]?\d{1,9}',
                    r'\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}']:
        for m in re.findall(pattern, text):
            if 7 <= len(re.sub(r'[^\d]', '', m)) <= 15:
                phones.append(m.strip())
    return list(dict.fromkeys(emails))[:10], list(dict.fromkeys(phones))[:10]


def search_company_contact(browser, company_name):
    try:
        ctx = browser.new_context(
            viewport={'width': 1920, 'height': 1080},
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        )
        pg = ctx.new_page()
        info = {'website': 'N/A', 'emails': [], 'phones': []}

        print(f"  Searching for: {company_name} official website")
        pg.goto(f"https://duckduckgo.com/?q={company_name.replace(' ', '+')}+official+website", timeout=30000)
        time.sleep(2)

        first = pg.query_selector('a[data-testid="result-title-a"]')
        if first:
            info['website'] = first.get_attribute('href')
            print(f"  Found website: {info['website']}")
            try:
                pg.goto(info['website'], timeout=30000)
                time.sleep(2)
                for _ in range(3):
                    pg.evaluate('window.scrollTo(0, document.body.scrollHeight)')
                    time.sleep(1)
                emails, phones = extract_contact_info(pg.inner_text('body'))
                info['emails'].extend(emails)
                info['phones'].extend(phones)
                if emails or phones:
                    print(f"  ✓ Found contact info on homepage")

                contact_link = pg.query_selector('a[href*="contact"], a:has-text("Contact")')
                if contact_link:
                    try:
                        contact_link.click(timeout=10000)
                        time.sleep(2)
                        e2, p2 = extract_contact_info(pg.inner_text('body'))
                        info['emails'].extend(e2)
                        info['phones'].extend(p2)
                    except:
                        pass
            except:
                pass

        info['emails'] = list(dict.fromkeys(info['emails']))
        info['phones'] = list(dict.fromkeys(info['phones']))
        ctx.close()
        return info
    except Exception as e:
        print(f"  ✗ Error searching company: {e}")
        return {'website': 'N/A', 'emails': [], 'phones': []}


def load_existing_data(filename):
    if os.path.exists(filename):
        try:
            df = pd.read_excel(filename)
            ids = set(df['job_id'].tolist())
            print(f"✓ Loaded {len(ids)} existing records from {filename}")
            return df, ids
        except:
            return None, set()
    return None, set()


def save_to_excel(data, filename, existing_df=None):
    try:
        new_df = pd.DataFrame(data)
        if existing_df is not None and not existing_df.empty:
            combined = pd.concat([existing_df, new_df], ignore_index=True)
        else:
            combined = new_df
        combined = combined.drop_duplicates(subset=['job_id'], keep='first')
        combined.to_excel(filename, index=False, engine='openpyxl')
        print(f"✓ Data saved to {filename} ({len(combined)} total records)")
        return combined
    except Exception as e:
        print(f"✗ Error saving to Excel: {e}")
        return existing_df


def save_to_database(sql_client, job_data):
    try:
        org_id = sql_client.get_or_create_organization(
            job_data.get('company', 'N/A'),
            location=job_data.get('location', 'N/A'),
            website=job_data.get('company_website', 'N/A'),
            email=job_data.get('company_emails', 'N/A'),
            phone=job_data.get('company_phones', 'N/A'),
            client_size=job_data.get('employee_count', 'N/A')
        )
        if org_id:
            sql_client.update_organization_contact_info(
                org_id,
                email=job_data.get('company_emails', 'N/A'),
                phone=job_data.get('company_phones', 'N/A'),
                website=job_data.get('company_website', 'N/A')
            )

        success = sql_client.insert_job({
            'job_id': job_data.get('job_id'),
            'title': job_data.get('title', 'N/A'),
            'company': job_data.get('company', 'N/A'),
            'location': job_data.get('location', 'N/A'),
            'description': job_data.get('description', 'N/A'),
            'posted_date': job_data.get('posted_date', 'N/A'),
            'url': job_data.get('url', ''),
            'organization_id': org_id,
        })
        if success:
            print(f"  ✅ Saved to database")
        return success
    except Exception as e:
        print(f"  ❌ Error saving to database: {e}")
        return False


# ══════════════════════════════════════════════════════════════════════════════
#  Main scraper
# ══════════════════════════════════════════════════════════════════════════════

def scrape_wellfound_jobs(url, output_file='wellfound_jobs.xlsx', sql_client=None):
    """
    Scrapes Wellfound job listings.
    Collects same relevant fields as LinkedIn scraper:
      - job_id, title, company, location, posted_date, description, url
      - employee_count (from card — equivalent to LinkedIn company page visit)
      - salary, employment_type, experience (bonus — visible on Wellfound cards)
      - company_wellfound_url
      - company_website, company_emails, company_phones (via DuckDuckGo)
    """
    existing_df, excel_scraped_ids = load_existing_data(output_file)

    db_scraped_ids = set()
    if sql_client:
        print("Loading existing jobs from database...")
        db_scraped_ids = sql_client.get_existing_job_ids()

    scraped_ids = excel_scraped_ids.union(db_scraped_ids)
    if scraped_ids:
        print(f"✓ Total already scraped: {len(scraped_ids)}")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            args=[
                '--start-maximized',
                '--disable-blink-features=AutomationControlled',
                '--disable-features=IsolateOrigins,site-per-process',
                '--disable-infobars',
                '--no-first-run',
                '--no-default-browser-check',
            ]
        )
        context = browser.new_context(
            viewport=None, no_viewport=True,
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            locale='en-US',
            timezone_id='America/New_York',
        )
        page = context.new_page()

        # Apply stealth to hide automation signals
        apply_stealth(page)
        print("🥷 Stealth mode applied")

        print(f"Navigating to: {url}")
        page.goto(url, wait_until='domcontentloaded', timeout=60000)
        time.sleep(3)

        # ── Captcha detection & wait ────────────────────────────────────────
        def wait_for_captcha(pg, max_wait=300):
            """
            Detect Cloudflare / hCaptcha / reCAPTCHA challenge pages.
            If found, pause and let the user solve it manually.
            Returns True once the page is clear of captchas.
            """
            captcha_selectors = [
                'iframe[src*="challenges.cloudflare.com"]',
                'iframe[src*="hcaptcha.com"]',
                'iframe[src*="recaptcha"]',
                '#challenge-running',
                '#challenge-stage',
                'div.cf-turnstile',
                'div[class*="captcha"]',
            ]
            captcha_texts = [
                'verify you are human',
                'checking your browser',
                'just a moment',
                'attention required',
                'please wait',
                'ray id',
            ]

            waited = 0
            while waited < max_wait:
                # Check for captcha elements
                found_captcha = False
                for sel in captcha_selectors:
                    if pg.query_selector(sel):
                        found_captcha = True
                        break

                # Check page text for captcha indicators
                if not found_captcha:
                    try:
                        body_text = pg.inner_text('body').lower()
                        for txt in captcha_texts:
                            if txt in body_text:
                                # Make sure it's not just a mention on a normal page
                                # by checking page has very little content
                                if len(body_text) < 2000:
                                    found_captcha = True
                                    break
                    except:
                        pass

                if not found_captcha:
                    return True

                if waited == 0:
                    print("\n" + "=" * 60)
                    print("🛡️  CAPTCHA DETECTED!")
                    print("   Please solve the captcha in the browser window.")
                    print("   The scraper will continue automatically once solved.")
                    print("=" * 60)

                time.sleep(3)
                waited += 3

                if waited % 30 == 0:
                    print(f"  ⏳ Still waiting for captcha... ({waited}s / {max_wait}s)")

            print("❌ Captcha wait timed out after 5 minutes.")
            return False

        # Check for captcha on initial load
        if not wait_for_captcha(page):
            print("❌ Could not get past captcha. Exiting.")
            browser.close()
            return existing_df

        print("✅ Page loaded successfully (no captcha or captcha solved)")
        time.sleep(2)

        # ── Scroll to load all jobs (infinite scroll) ───────────────────────
        print("Scrolling to load all jobs...")
        last_count = 0
        stale_rounds = 0

        while stale_rounds < 3:
            page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
            time.sleep(2)
            cards = page.query_selector_all('div.mb-6.w-full.rounded.border')
            if len(cards) == last_count:
                stale_rounds += 1
                # Try "Show more" / "Load more" button
                btn = page.query_selector('button:has-text("Show more"), button:has-text("Load more")')
                if btn:
                    try:
                        btn.click()
                        time.sleep(2)
                        stale_rounds = 0
                    except:
                        pass
            else:
                stale_rounds = 0
                last_count = len(cards)
                if last_count % 10 == 0:
                    print(f"  Loaded {last_count} company cards...")

        company_cards = page.query_selector_all('div.mb-6.w-full.rounded.border')
        print(f"\nFound {len(company_cards)} company cards")
        print("=" * 60)

        jobs_data = []
        batch_save_interval = 5
        # Cache: skip DuckDuckGo for companies we already searched this session
        searched_companies = {}

        for card_idx, card in enumerate(company_cards, 1):
            try:
                # ── Company info from card header ───────────────────────────
                company_name = 'N/A'
                company_wellfound_url = 'N/A'
                employee_count = 'N/A'

                name_elem = card.query_selector('a[href^="/company/"] h2')
                if name_elem:
                    company_name = name_elem.inner_text().strip()

                link_elem = card.query_selector('a[href^="/company/"]')
                if link_elem:
                    href = link_elem.get_attribute('href')
                    if href:
                        company_wellfound_url = f"https://wellfound.com{href}" if href.startswith('/') else href

                emp_elem = card.query_selector('span.text-xs.italic.text-neutral-500')
                if emp_elem:
                    employee_count = emp_elem.inner_text().strip()

                # ── Find all job links in this card ─────────────────────────
                job_links = card.query_selector_all('a[href^="/jobs/"]')
                if not job_links:
                    continue

                for job_link in job_links:
                    try:
                        job_title = job_link.inner_text().strip()
                        job_href = job_link.get_attribute('href')
                        if not job_title or not job_href:
                            continue

                        job_url = f"https://wellfound.com{job_href}" if job_href.startswith('/') else job_href
                        job_id = generate_job_id_hash(job_url, job_title, company_name)

                        if job_id in scraped_ids:
                            print(f"\n{card_idx}. Skipping (already scraped): {job_title} at {company_name}")
                            continue

                        print(f"\n{card_idx}. {job_title} at {company_name}")
                        print(f"  ✓ Employee count: {employee_count}")
                        print(f"  ✓ Wellfound URL: {company_wellfound_url}")

                        job_data = {
                            'job_id': job_id,
                            'title': job_title,
                            'company': company_name,
                            'location': 'N/A',
                            'posted_date': 'N/A',
                            'url': job_url,
                            'description': 'N/A',
                            'company_wellfound_url': company_wellfound_url,
                            'employee_count': employee_count,
                            'salary': 'N/A',
                            'employment_type': 'N/A',
                            'experience': 'N/A',
                            'company_website': 'N/A',
                            'company_emails': '',
                            'company_phones': '',
                        }

                        # ── Extract details from the job row ────────────────
                        # Go up to the job section wrapper
                        section = job_link.evaluate_handle(
                            'el => el.closest("div.min-h-\\\\[50px\\\\]") || el.closest("div.mb-4") || el.parentElement.parentElement'
                        )
                        if section:
                            try:
                                section_text = section.evaluate('el => el.innerText') or ''

                                # Employment type
                                type_match = re.search(r'(Full-time|Part-time|Contract|Internship|Freelance)', section_text, re.IGNORECASE)
                                if type_match:
                                    job_data['employment_type'] = type_match.group(1)
                                    print(f"  ✓ Type: {job_data['employment_type']}")

                                # Salary
                                salary_match = re.search(r'(\$[\d,]+k?\s*[–\-]\s*\$[\d,]+k?)', section_text)
                                if salary_match:
                                    job_data['salary'] = salary_match.group(1)
                                    print(f"  ✓ Salary: {job_data['salary']}")

                                # Location (In office • City / Remote / Hybrid)
                                loc_match = re.search(r'((?:In office|Remote|Hybrid)(?:\s*[•·]\s*[^\n]+)?)', section_text)
                                if loc_match:
                                    job_data['location'] = loc_match.group(1).strip()
                                    print(f"  ✓ Location: {job_data['location']}")

                                # Experience
                                exp_match = re.search(r'(\d+\+?\s*years?\s*of\s*exp)', section_text, re.IGNORECASE)
                                if exp_match:
                                    job_data['experience'] = exp_match.group(1)
                                    print(f"  ✓ Experience: {job_data['experience']}")

                                # Posted date
                                date_match = re.search(r'(\d+\s*(?:hours?|days?|weeks?|months?)\s*ago)', section_text, re.IGNORECASE)
                                if date_match:
                                    job_data['posted_date'] = date_match.group(1)
                                    print(f"  ✓ Posted: {job_data['posted_date']}")
                            except:
                                pass

                        # ── Open job detail page in NEW TAB for description ─
                        try:
                            print(f"  Opening job detail page...")
                            detail_tab = context.new_page()
                            apply_stealth(detail_tab)
                            detail_tab.goto(job_url, wait_until='domcontentloaded', timeout=30000)
                            time.sleep(3)

                            # Check for captcha on detail page
                            wait_for_captcha(detail_tab)

                            for _ in range(4):
                                detail_tab.evaluate('window.scrollBy(0, 500)')
                                time.sleep(0.5)

                            # Try multiple selectors for description
                            for sel in ['.styles_description__RqmUE',
                                        '[data-test="JobDescription"]',
                                        '.break-words.text-sm',
                                        'div[class*="description"]']:
                                elem = detail_tab.query_selector(sel)
                                if elem:
                                    text = elem.inner_text().strip()
                                    if text and len(text) > 50:
                                        job_data['description'] = text
                                        print(f"  ✓ Description ({len(text)} chars)")
                                        break

                            # Fallback: grab the largest text block on page
                            if job_data['description'] == 'N/A':
                                try:
                                    body = detail_tab.inner_text('body')
                                    if body and len(body) > 200:
                                        job_data['description'] = body[:5000]
                                        print(f"  ✓ Description (body fallback, {len(job_data['description'])} chars)")
                                except:
                                    pass

                            detail_tab.close()
                            print(f"  ✓ Detail tab closed")
                        except Exception as e:
                            print(f"  ⚠️ Error loading detail page: {e}")
                            try:
                                detail_tab.close()
                            except:
                                pass

                        # ── Company contact search (DuckDuckGo) ─────────────
                        if company_name != 'N/A':
                            if company_name in searched_companies:
                                cached = searched_companies[company_name]
                                job_data['company_website'] = cached['website']
                                job_data['company_emails'] = cached['emails']
                                job_data['company_phones'] = cached['phones']
                                print(f"  ♻️ Using cached contact info for {company_name}")
                            else:
                                print(f"  Searching for company contact info...")
                                contact = search_company_contact(browser, company_name)
                                job_data['company_website'] = contact['website']
                                job_data['company_emails'] = ', '.join(contact['emails'])
                                job_data['company_phones'] = ', '.join(contact['phones'])
                                searched_companies[company_name] = {
                                    'website': contact['website'],
                                    'emails': ', '.join(contact['emails']),
                                    'phones': ', '.join(contact['phones']),
                                }
                                if contact['emails']:
                                    print(f"  ✓ Found {len(contact['emails'])} email(s)")
                                if contact['phones']:
                                    print(f"  ✓ Found {len(contact['phones'])} phone(s)")

                        job_data['scraped_at'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

                        # Save to DB
                        if sql_client:
                            print(f"  💾 Saving to database...")
                            save_to_database(sql_client, job_data)

                        jobs_data.append(job_data)
                        scraped_ids.add(job_id)

                        # Batch save
                        if len(jobs_data) % batch_save_interval == 0 and jobs_data:
                            print(f"\n{'=' * 60}")
                            print(f"Saving batch of {len(jobs_data)} jobs to Excel...")
                            existing_df = save_to_excel(jobs_data, output_file, existing_df)
                            jobs_data = []
                            print(f"{'=' * 60}\n")

                    except Exception as e:
                        print(f"  ✗ Error processing job: {e}")
                        continue

            except Exception as e:
                print(f"Error processing card {card_idx}: {e}")
                continue

        # Save remaining
        if jobs_data:
            print(f"\n{'=' * 60}")
            print(f"Saving final batch of {len(jobs_data)} jobs to Excel...")
            existing_df = save_to_excel(jobs_data, output_file, existing_df)
            print(f"{'=' * 60}")

        browser.close()

    return existing_df


# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    print("=" * 60)
    print("Wellfound Job Scraper with SQL Database Integration")
    print("=" * 60)

    # ── Hardcoded DB config (same as LinkedIn scraper) ──────────────────────
    SQL_SERVER = "LAPTOP-JGBLDT2D\\SQLEXPRESS"
    SQL_DATABASE = "DataBankProjectDB"

    print("\n🗄️  SQL Server Configuration")
    print("-" * 40)
    print(f"Server:   {SQL_SERVER}")
    print(f"Database: {SQL_DATABASE}")

    sql_client = WellfoundSQLIntegration(SQL_SERVER, SQL_DATABASE)

    if sql_client.test_connection():
        print("✅ Database connection successful")
        if sql_client.verify_tables():
            print("✅ Database schema ready")

            stats = sql_client.get_statistics()
            if stats:
                print("\n📊 Current Database Statistics:")
                for key, value in stats.items():
                    print(f"   {key}: {value}")

            sync_input = input(
                "\nSync existing Excel file to database? (y/n, default=n): "
            ).strip().lower()
            if sync_input == 'y':
                excel_file = (
                    input("Enter Excel filename (default: wellfound_jobs.xlsx): ").strip()
                    or 'wellfound_jobs.xlsx'
                )
                if not excel_file.endswith('.xlsx'):
                    excel_file += '.xlsx'
                if os.path.exists(excel_file):
                    try:
                        excel_df = pd.read_excel(excel_file)
                        sql_client.sync_excel_to_database(excel_df)
                    except Exception as e:
                        print(f"⚠️ Could not sync Excel file: {e}")
                else:
                    print(f"⚠️ File '{excel_file}' not found — skipping sync")
        else:
            print("❌ Failed to verify database schema — continuing without database")
            sql_client = None
    else:
        print("❌ Database connection failed — continuing without database")
        sql_client = None

    # ── Scraping inputs ─────────────────────────────────────────────────────
    print("\n" + "=" * 60)
    wellfound_url = input("\nEnter Wellfound jobs search URL: ").strip()
    if not wellfound_url:
        print("Error: No URL provided")
        exit()

    output_file = (
        input("Enter output filename (default: wellfound_jobs.xlsx): ").strip()
        or 'wellfound_jobs.xlsx'
    )
    if not output_file.endswith('.xlsx'):
        output_file += '.xlsx'

    print(f"\n{'=' * 60}")
    print(f"Starting scraper...")
    print(f"Output file: {output_file}")
    print(f"Database: {'ENABLED' if sql_client else 'DISABLED'}")
    print(f"{'=' * 60}\n")

    try:
        result_df = scrape_wellfound_jobs(wellfound_url, output_file, sql_client=sql_client)

        if result_df is not None and not result_df.empty:
            print(f"\n{'=' * 60}")
            print("SCRAPING COMPLETED")
            print(f"{'=' * 60}")
            print(f"📊 Excel File Statistics:")
            print(f"  Total jobs scraped: {len(result_df)}")
            print(f"  Jobs with descriptions: "
                  f"{sum(1 for _, r in result_df.iterrows() if r.get('description', 'N/A') != 'N/A')}")
            print(f"  Companies with contact info: "
                  f"{sum(1 for _, r in result_df.iterrows() if r.get('company_emails', '') != '')}")
            print(f"  Companies with employee count: "
                  f"{sum(1 for _, r in result_df.iterrows() if r.get('employee_count', 'N/A') != 'N/A')}")
            print(f"  Output file: {output_file}")

            if sql_client:
                print(f"\n📊 Database Statistics:")
                stats = sql_client.get_statistics()
                if stats:
                    for key, value in stats.items():
                        print(f"  {key}: {value}")
            print(f"{'=' * 60}\n")
        else:
            print("\n⚠️ No jobs found")

    finally:
        if sql_client:
            sql_client.close()
            print("✅ Database connection closed")