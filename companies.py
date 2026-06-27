import asyncio
import pandas as pd
import subprocess
import sys
import os
from playwright.async_api import async_playwright, TimeoutError

MAX_RETRIES = 5
PROGRESS_FILE = "progress.txt"
EXCEL_FILE = "clutch_companies_final.xlsx"

all_data = []

def load_last_page():
    if os.path.exists(PROGRESS_FILE):
        try:
            with open(PROGRESS_FILE, "r") as f:
                return int(f.read().strip())
        except:
            return 0
    return 0

def save_current_page(page_number):
    with open(PROGRESS_FILE, "w") as f:
        f.write(str(page_number))

def save_data():
    if all_data:
        df = pd.DataFrame(all_data)
        df.to_excel(EXCEL_FILE, index=False)
        print("✅ Progress saved to clutch_companies_final.xlsx")
    else:
        print("⚠️ No data to save.")

def restart_program():
    print("🔁 Restarting entire script...\n")
    save_data()
    python = sys.executable
    subprocess.run([python] + sys.argv)
    sys.exit()

async def detect_captcha(page):
    if await page.locator("text=Checking if the site connection is secure").count() > 0:
        return True
    if await page.locator("iframe[src*='captcha']").count() > 0:
        return True
    if await page.locator("text=Please verify you are a human").count() > 0:
        return True
    return False

async def scrape_page(page_number, all_data, retries=MAX_RETRIES):
    base_url = "https://clutch.co/web-developers"
    url = f"{base_url}?page={page_number}" if page_number > 0 else base_url
    print(f"\n🌐 Visiting: {url} (Retries left: {retries})")

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=False)
            context = await browser.new_context()
            page = await context.new_page()

            try:
                response = await page.goto(url, timeout=60000)
                if not response or response.status != 200:
                    print(f"⚠️ Page {page_number} failed. Status: {response.status if response else 'None'}.")
                    await browser.close()
                    raise Exception("Page failed to load.")

                if await detect_captcha(page):
                    print("🚨 CAPTCHA detected! Restarting script...")
                    await browser.close()
                    restart_program()
                    return False

                for _ in range(5):
                    await page.mouse.wheel(0, 5000)
                    await asyncio.sleep(1)

                await page.wait_for_selector(".provider", timeout=5000)
                companies = page.locator(".provider")
                count = await companies.count()

                if count == 0:
                    print("🚫 No companies found. Done.")
                    await browser.close()
                    return False

                print(f"🔍 Found {count} companies on page {page_number}")

                for i in range(count):
                    company = companies.nth(i)
                    try:
                        name_el = company.locator(".provider__title-link")
                        if not await name_el.is_visible(timeout=1000):
                            continue

                        name = (await name_el.inner_text()).strip()
                        href = await name_el.get_attribute("href")

                        if not href:
                            continue

                        if href.startswith("/redirect") or href.startswith("https://r.clutch.co/redirect"):
                            continue

                        profile_url = href if href.startswith("http") else f"https://clutch.co{href}"

                        try:
                            review_el = company.locator(".sg-rating__reviews")
                            review_text = await review_el.inner_text(timeout=1000)
                            review_count = int(review_text.strip().split()[0])
                        except TimeoutError:
                            review_count = 0

                        all_data.append({
                            "Company Name": name,
                            "Review Count": review_count,
                            "Profile URL": profile_url
                        })

                    except Exception as e:
                        print(f"❌ Error on company #{i}: {e}")
                        continue

                await browser.close()
                return True

            except Exception as e:
                print(f"❌ Page error: {e}")
                await browser.close()
                raise e

    except Exception as e:
        if retries > 1:
            print(f"🔁 Retrying page {page_number} ({MAX_RETRIES - retries + 1}/{MAX_RETRIES})...")
            await asyncio.sleep(3)
            return await scrape_page(page_number, all_data, retries=retries - 1)
        else:
            print("❌ Max retries reached. Restarting script...")
            restart_program()
            return False

async def main():
    page_number = load_last_page()
    print(f"▶️ Resuming from page {page_number}...\n")

    # Load previously saved data (no deduplication)
    if os.path.exists(EXCEL_FILE):
        try:
            df = pd.read_excel(EXCEL_FILE)
            all_data.extend(df.to_dict(orient="records"))
        except Exception as e:
            print(f"⚠️ Failed to load previous Excel data: {e}")

    while True:
        success = await scrape_page(page_number, all_data)
        if not success:
            break
        page_number += 1
        save_current_page(page_number)
        save_data()

    print("✅ Scraping complete.")

# Run with Ctrl+C interrupt handling
try:
    asyncio.run(main())
except KeyboardInterrupt:
    print("\n🛑 Script interrupted by user. Saving progress...")
    save_current_page(load_last_page())  # Ensure current page is saved
    save_data()
    sys.exit(0)
