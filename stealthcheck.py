import asyncio
import csv
import re
import time
from urllib.parse import unquote, quote
from playwright.async_api import async_playwright


EMAIL_REGEX = re.compile(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}')
PHONE_REGEX = re.compile(r'(\+?\d[\d\s\-()]{6,}\d)')

from pathlib import Path

async def stealth(context):
    stealth_js = Path("stealth_patch.js").read_text()
    await context.add_init_script(stealth_js)


async def run_stealth_check(page):
    safe_print("\n🧪 Running stealth check...")
    await page.goto("https://bot.sannysoft.com", timeout=60000)
    await page.screenshot(path="stealth_check.png")
    safe_print("📸 Screenshot saved as 'stealth_check.png'")
    webdriver_flag = await page.evaluate("() => navigator.webdriver")
    safe_print(f"🔍 navigator.webdriver: {webdriver_flag}")
    input("✅ Review the screenshot and press Enter to continue...")
def clean_phone_number(num):
    num = num.strip().replace("%", "").replace(" ", "")
    raw = re.sub(r"[^\d]", "", num)
    if len(raw) >= 7 and not num.startswith("-"):
        return num
    return None

def safe_print(*args, **kwargs):
    try:
        print(*args, **kwargs)
    except UnicodeEncodeError:
        print(*[str(a).encode('utf-8', 'ignore').decode('utf-8') for a in args], **kwargs)

async def wait_for_captcha(page):
    if "captcha" in page.url.lower() or "sorry" in page.url:
        safe_print("\n\u26d4 CAPTCHA detected. Stopping script.")
        return True
    return False

async def extract_address(page):
    try:
        addr_el = await page.query_selector('div.zloOqf span.LrzXr')
        if addr_el:
            return (await addr_el.inner_text()).strip()
    except:
        pass
    return "N/A"

async def extract_socials_and_contacts(page):
    social_domains = ["linkedin.com", "facebook.com", "instagram.com", "twitter.com", "youtube.com"]
    found_links = {domain.split('.')[0]: "N/A" for domain in social_domains}
    all_phones, all_emails = set(), set()

    anchors = await page.query_selector_all("a[href]")
    for a in anchors:
        href = await a.get_attribute("href")
        if not href:
            continue
        href = href.strip()
        if href.startswith("//"): href = "https:" + href
        elif href.startswith("/"): continue

        for domain in social_domains:
            if domain in href:
                key = domain.split('.')[0]
                if found_links[key] == "N/A":
                    found_links[key] = href

        if href.startswith("tel:"):
            raw_phone = href.replace("tel:", "").replace("%", "").replace(" ", "").strip()
            clean = clean_phone_number(raw_phone)
            if clean:
                all_phones.add(clean)
        elif href.startswith("mailto:"):
            email = href.replace("mailto:", "").replace("%", "").replace(" ", "").strip()
            if EMAIL_REGEX.fullmatch(email):
                all_emails.add(email)

    return found_links, "; ".join(sorted(all_phones)), "; ".join(sorted(all_emails))

async def extract_phone_numbers_from_data_attrs(page):
    phone_elements = await page.query_selector_all('a[data-phone-number]')
    phone_numbers = set()
    for el in phone_elements:
        phone = (await el.get_attribute("data-phone-number") or "").replace("%", "").replace(" ", "")
        clean = clean_phone_number(phone)
        if clean:
            phone_numbers.add(clean)
    return phone_numbers

async def scrape_single_result_by_index(page, context, idx):
    try:
        results = await page.query_selector_all("div.VkpGBb")
        if idx >= len(results): return None
        result = results[idx]

        await result.scroll_into_view_if_needed()
        await result.click()
        await page.wait_for_timeout(1500)
        if await wait_for_captcha(page): return None

        name_el = await page.query_selector("h2.qrShPb")
        name = await name_el.inner_text() if name_el else "N/A"

        rating_el = await result.query_selector("span.yi40Hd.YrbPuc")
        rating = await rating_el.inner_text() if rating_el else "N/A"

        ratings_count_el = await result.query_selector("span.RDApEe.YrbPuc")
        ratings_count = await ratings_count_el.inner_text() if ratings_count_el else "N/A"
        ratings_count = ratings_count.strip("()")

        website = "N/A"
        website_button = await page.query_selector('div[jsname="UXbvIb"] a[href^="http"]')
        if website_button:
            website = await website_button.get_attribute("href")

        address = await extract_address(page)
        lat, lng = "N/A", "N/A"

        google_phones = await extract_phone_numbers_from_data_attrs(page)
        phones = "; ".join(sorted(google_phones))
        emails = ""
        socials = {key: "N/A" for key in ["linkedin", "facebook", "instagram", "twitter", "youtube"]}

        if website != "N/A":
            try:
                site_page = await context.new_page()
                await site_page.goto(website, timeout=30000)
                for _ in range(2):
                    await site_page.mouse.wheel(0, 400)
                    await site_page.wait_for_timeout(700)

                socials, site_phones, site_emails = await extract_socials_and_contacts(site_page)
                extra_site_phones = await extract_phone_numbers_from_data_attrs(site_page)

                combined_phones = set(phones.split("; ")) | set(site_phones.split("; ")) | extra_site_phones
                all_emails = set(site_emails.split("; "))

                contact_terms = ["contact", "contacts", "get in touch", "reach us", "reach out", "customer support", "support", "help center", "call us", "talk to us"]
                about_terms = ["about", "about us", "our story", "who we are", "mission", "company info", "overview", "meet the team", "our team", "what we do"]

                anchors = await site_page.query_selector_all("a[href]")
                selected_href = None
                contact_match = None
                about_match = None

                for a in anchors:
                    href = await a.get_attribute("href") or ""
                    text = (await a.inner_text() or "").lower()
                    href_lower = href.lower()

                    def match_terms(text, terms):
                        return any(term in text for term in terms)

                    if not contact_match and (match_terms(text, contact_terms) or match_terms(href_lower, contact_terms)):
                        contact_match = href
                    elif not about_match and (match_terms(text, about_terms) or match_terms(href_lower, about_terms)):
                        about_match = href

                selected_href = contact_match or about_match

                if selected_href:
                    if selected_href.startswith("/"):
                        selected_href = website.rstrip("/") + selected_href
                    elif not selected_href.startswith("http"):
                        selected_href = None

                if selected_href:
                    try:
                        subpage = await context.new_page()
                        await subpage.goto(selected_href, timeout=15000)
                        await subpage.mouse.wheel(0, 400)
                        await subpage.wait_for_timeout(700)

                        _, sub_phones, sub_emails = await extract_socials_and_contacts(subpage)
                        extra_phones = await extract_phone_numbers_from_data_attrs(subpage)

                        combined_phones |= set(sub_phones.split("; ")) | extra_phones
                        all_emails |= set(sub_emails.split("; "))

                        await subpage.close()
                    except Exception as e:
                        safe_print(f"🔍 Failed subpage {selected_href}: {e}")

                phones = "; ".join(sorted(p.strip() for p in combined_phones if p))
                emails = "; ".join(sorted(e.strip() for e in all_emails if e))
                await site_page.close()

            except Exception as e:
                safe_print(f"⚠️ Website error: {e}")

        photo_count_from_text = 0
        try:
            span_el = await page.query_selector('span.JXPFgd')
            if span_el:
                photo_count_text = await span_el.inner_text()
                match = re.search(r'(\d+)', photo_count_text.replace("+", ""))
                if match:
                    photo_count_from_text = int(match.group(1))
        except:
            pass

        elements_with_bg = await page.query_selector_all('.wDYxhc[style*="background-image"]')
        bg_urls = set()
        for el in elements_with_bg:
            style_attr = await el.get_attribute("style")
            if not style_attr:
                continue
            url_match = re.search(r'background-image:\s*url\((.*?)\)', style_attr)
            if url_match:
                url = url_match.group(1).strip('"\'')
                bg_urls.add(url)

        total_photo_count = photo_count_from_text + len(bg_urls) + 6

        data = {
            "Name": name,
            "Rating": rating,
            "Ratings_Count": ratings_count,
            "Phones": phones.strip('; '),
            "Emails": emails.strip('; '),
            "Website": website,
            "Address": address,
            "Latitude": lat,
            "Longitude": lng,
            "Photos": total_photo_count,
            **socials
        }

        safe_print("\n✅ Result scraped:")
        for k, v in data.items():
            safe_print(f"{k}: {v}")

        return data
    except Exception as e:
        safe_print(f"❌ Error scraping result #{idx + 1}: {e}")
        return None

async def scrape_multiple_results(base_url, total_results=100):
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=False,
            args=["--disable-blink-features=AutomationControlled"]
        )
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            locale="en-US",
            viewport={"width": 1280, "height": 800}
        )
        await context.add_init_script(Path("stealth_patch.js").read_text())


        page = await context.new_page()

        await run_stealth_check(page)

        await page.goto(base_url)

        if await wait_for_captcha(page):
            safe_print("🚫 CAPTCHA detected — exiting.")
            await browser.close()
            return

        results, seen_keys = [], set()
        start_total = time.time()

        while len(results) < total_results:
            await page.wait_for_timeout(2000)

            for _ in range(3):
                try:
                    await page.mouse.wheel(0, 800)
                    await page.wait_for_timeout(500)
                except Exception:
                    pass

            card_count = await page.eval_on_selector_all("div.VkpGBb", "els => els.length")
            safe_print(f"\n📄 Found {card_count} listings on this page")

            for idx in range(card_count):
                try:
                    cards = await page.query_selector_all("div.VkpGBb")
                    if idx >= len(cards): break
                    card = cards[idx]

                    await card.scroll_into_view_if_needed()
                    await card.click()
                    await page.wait_for_timeout(1500)

                    name_el = await page.query_selector("h2.qrShPb")
                    name = await name_el.inner_text() if name_el else ""
                    phones = "; ".join(sorted(await extract_phone_numbers_from_data_attrs(page)))
                    address = await extract_address(page)

                    key = f"{name.strip().lower()}|{phones.strip()}|{address.strip().lower()}"
                    if key in seen_keys:
                        safe_print("⚠️ Duplicate found — skipping.")
                        continue

                    start = time.time()
                    data = await scrape_single_result_by_index(page, context, idx)
                    if data:
                        key = f"{data['Name'].strip().lower()}|{data['Phones'].strip()}|{data['Address'].strip().lower()}"
                        if key not in seen_keys:
                            seen_keys.add(key)
                            results.append(data)
                            safe_print(f"⏱️ Time taken for result #{len(results)}: {time.time() - start:.2f} seconds")
                           # await context.clear_cookies()
                            #safe_print("🔄 Cookies cleared after result.")
                            #await page.wait_for_timeout(10000)

                    if len(results) >= total_results:
                        break
                except Exception as e:
                    safe_print(f"⚠️ Error handling card #{idx+1}: {e}")

            next_button = await page.query_selector('a#pnnext')
            if next_button:
                safe_print("➡️ Moving to next page...")
                await next_button.click()
                await page.wait_for_timeout(2000)
                await context.clear_cookies()
                safe_print("🔄 Cookies cleared after next page.")
            else:
                break

        safe_print(f"\n⏲️ Total scraping time: {time.time() - start_total:.2f} seconds")

        if results:
            with open("results_scrape.csv", "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=list(results[0].keys()))
                writer.writeheader()
                for row in results:
                    safe_row = {
                        k: (v.encode('utf-8', 'ignore').decode('utf-8') if isinstance(v, str) else v)
                        for k, v in row.items()
                    }
                    writer.writerow(safe_row)

        await browser.close()

if __name__ == "__main__":
    query = input("Enter search query: ")
    base_url = f"https://www.google.com/search?q={quote(query)}&tbm=lcl"
    asyncio.run(scrape_multiple_results(base_url, total_results=100))