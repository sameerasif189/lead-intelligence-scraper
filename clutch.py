import asyncio
import csv
from playwright.async_api import async_playwright

# Reusable function to scrape reviews from one page
async def scrape_reviews_from_page(page, page_number):
    all_data = []

    # Scroll to load lazy-loaded content
    for _ in range(10):
        await page.mouse.wheel(0, 1000)
        await asyncio.sleep(1)

    reviews = page.locator(".profile-review")
    total_reviews = await reviews.count()

    print(f"\n📄 Page {page_number} → 🔍 {total_reviews} reviews found")

    for i in range(total_reviews):
        review = reviews.nth(i)

        title = await review.locator("h3[itemprop='name']").text_content() or "N/A"
        title = title.strip()

        services_raw = await review.locator("span.profile-review__data-item").all_text_contents()
        services = [s.strip() for s in services_raw if s.strip()]
        services_str = ", ".join(services)

        size_el = review.locator('li.data--item[data-tooltip-content*="Project size"]').first
        project_size = (await size_el.text_content()).strip() if await size_el.count() else "N/A"

        length_el = review.locator('li.data--item[data-tooltip-content*="Project length"]').first
        project_length = (await length_el.text_content()).strip() if await length_el.count() else "N/A"

        summary = await review.locator('meta[itemprop="reviewBody"]').get_attribute("content") or "N/A"
        project_summary = summary.strip()

        rating_text = await review.locator("span.sg-rating__number").first.text_content() or "N/A"
        rating = rating_text.strip()

        reviewer_name = await review.locator("div.reviewer_card--name").text_content() or "N/A"
        reviewer_name = reviewer_name.strip()

        reviewer_position = await review.locator("div.reviewer_position").text_content() or "N/A"
        reviewer_position = reviewer_position.strip()

        # ✅ Safe check for verified badge
        verified_el = review.locator("span.profile-review__reviewer-verification-badge-title").first
        if await verified_el.count():
            verified_text = await verified_el.text_content()
            verified_status = verified_text.strip() if verified_text else "Unverified"
        else:
            verified_status = "Unverified"

        details = review.locator("span.reviewer_list__details-title.sg-text__title")
        detail_texts = await details.all_text_contents()
        industry = detail_texts[0].strip() if len(detail_texts) > 0 else "N/A"
        location = detail_texts[1].strip() if len(detail_texts) > 1 else "N/A"
        client_size = detail_texts[2].strip() if len(detail_texts) > 2 else "N/A"

        # 🐞 Debug print preview
        print(f"""
🔹 Review {i+1}/{total_reviews} (Page {page_number}):
📌 Project Title: {title}
🛠️ Services: {services_str}
💰 Project Size: {project_size}
🕒 Project Length: {project_length}
📝 Summary: {project_summary}
⭐ Rating: {rating}
👤 Reviewer Name: {reviewer_name}
🧑‍💼 Reviewer Position: {reviewer_position}
✅ Verified: {verified_status}
🏢 Industry: {industry}
📍 Location: {location}
👥 Client Size: {client_size}
""")


        all_data.append([
            page_number, title, services_str, project_size, project_length,
            project_summary, rating, reviewer_name, reviewer_position,
            verified_status, industry, location, client_size
        ])

    print(f"✅ Finished scraping page {page_number}\n")
    return all_data


async def fetch_all_reviews_and_export_csv():
    all_reviews = []

    async with async_playwright() as p:
        page_number = 0
        while True:
            url = f"https://clutch.co/profile/clarika?page={page_number}" if page_number > 0 else "https://clutch.co/profile/clarika"
            print(f"\n🌐 Opening browser window for page {page_number}: {url}")

            browser = await p.chromium.launch(headless=False)
            context = await browser.new_context()
            page = await context.new_page()

            try:
                # Try to load the page
                response = await page.goto(url, wait_until="domcontentloaded", timeout=15000)
                if not response or response.status != 200:
                    print(f"⚠️ Page {page_number} not accessible (status: {response.status if response else 'None'}). Stopping.")
                    await browser.close()
                    break

                # Check if any reviews are present
                reviews = page.locator(".profile-review")
                review_count = await reviews.count()
                if review_count == 0:
                    print(f"🚫 No reviews found on page {page_number}. Stopping.")
                    await browser.close()
                    break

                # Scrape reviews from the page
                page_data = await scrape_reviews_from_page(page, page_number)
                all_reviews.extend(page_data)

            except Exception as e:
                print(f"❌ Error on page {page_number}: {e}")
                await browser.close()
                break

            await browser.close()
            page_number += 1

        # Save all collected reviews to CSV
        csv_file = "clarika_all_reviews_paginated.csv"
        headers = [
            "Page", "Project Title", "Services", "Project Size", "Project Length",
            "Summary", "Rating", "Reviewer Name", "Reviewer Position",
            "Verified", "Industry", "Location", "Client Size"
        ]

        with open(csv_file, mode="w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(headers)
            writer.writerows(all_reviews)

        print(f"\n📦 Total reviews scraped: {len(all_reviews)}")
        print(f"💾 CSV saved as: {csv_file}")

# Run
asyncio.run(fetch_all_reviews_and_export_csv())
