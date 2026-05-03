"""
Helper script to parse Google Maps snapshot output and write CSV/JSON.

Usage in execute_code:
  Pass the raw snapshot text and optionally the detail data.
  The script will parse business info and write CSV.

This is called from execute_code() — it uses hermes_tools.

For full review scraping, use scripts/scrape-with-reviews.py instead.
This helper is for manual/programmatic use with Hermes browser tools.

Now supports: reviews and owner-uploaded photos extraction.
Review data is saved to CSV columns: google_rating, google_review_count,
reviews_scraped, review_summary, reviews_json.
"""
import csv
import re
import json
import os
from datetime import datetime


def parse_list_results(snapshot_text: str) -> list[dict]:
    """
    Parse the accessibility tree snapshot from a Google Maps results page.
    Extracts business name, rating, category, address snippet, and Maps URL.
    
    Expected format from browser_snapshot:
      article "Business Name" [ref=eN]:
        - link "Business Name" [ref=eM]:
            - /url: https://www.google.com/maps/place/...
        - text: Business Name
        - img "4.5 stars"
        - text: Coffee shop
        - text: 221 W N Loop Blvd Hip coffee shop ...
    """
    businesses = []
    
    # Split into article blocks
    articles = re.split(r'- article\b', snapshot_text)
    
    for article in articles:
        biz = {}
        
        # Extract business name from article header: 'article "Name"'
        # Already split, so check first line
        name_match = re.match(r'\s*"([^"]+)"', article)
        if not name_match:
            continue
        biz['name'] = name_match.group(1)
        
        # Skip non-business articles (like "Results" heading)
        if biz['name'] in ('Results',):
            continue
        
        # Extract Google Maps URL
        url_match = re.search(r'/url:\s*(https://www\.google\.com/maps/place/[^\s]+)', article)
        if url_match:
            biz['google_maps_url'] = url_match.group(1)
        
        # Extract rating from img aria-label: 'img "4.5 stars"'
        rating_match = re.search(r'img\s+"(\d+\.?\d*)\s+stars?"', article)
        if rating_match:
            biz['rating'] = rating_match.group(1)
        else:
            biz['rating'] = ''
        
        # Extract category - look for common business category patterns
        # After the rating img, the next text is usually the category
        # Pattern: text: Category Name
        lines = article.split('\n')
        texts = []
        for line in lines:
            text_match = re.search(r'-\s*text:\s*(.+)', line.strip())
            if text_match:
                texts.append(text_match.group(1).strip())
        
        # Filter out the business name itself and find category
        category_candidates = [t for t in texts if t != biz['name'] and len(t) < 50]
        if category_candidates:
            biz['category'] = category_candidates[0]
        
        # Extract address/snippet from remaining text
        # The longer text usually contains address + description
        address_candidates = [t for t in texts if len(t) > 20 and t != biz.get('category', '')]
        if address_candidates:
            biz['address_snippet'] = address_candidates[0]
        
        if biz.get('name'):
            businesses.append(biz)
    
    return businesses


def parse_detail_panel(snapshot_text: str) -> dict:
    """
    Parse the detail panel snapshot for a single business.
    Extracts phone, website, full address, hours, description, etc.
    """
    detail = {}
    
    # Extract full address
    addr_match = re.search(r'[\'"](?:Address|address):\s*([^"\']+)["\']', snapshot_text)
    if addr_match:
        detail['address'] = addr_match.group(1).strip()
    
    # Extract phone
    phone_match = re.search(r'[\'"]?(?:Phone|phone):\s*([+\d()\-\s]+)[\'"]?', snapshot_text)
    if phone_match:
        detail['phone'] = phone_match.group(1).strip()
    
    # Extract website
    website_match = re.search(r'[\'"]?(?:Website|website):\s*([^"\'\s]+)["\']?', snapshot_text)
    if website_match:
        detail['website'] = website_match.group(1).strip()
    
    # Extract hours
    hours_match = re.search(r'[\'"]?(?:Hours|hours)\s+(.+?)[\'"]?\s*(?:Show|$)', snapshot_text)
    if hours_match:
        detail['hours'] = hours_match.group(1).strip()
    
    # Extract description
    desc_match = re.search(r'region\s+"About[^"]*"[^:]*:\s*-\s*button\s+"([^"]+)"', snapshot_text)
    if desc_match:
        detail['description'] = desc_match.group(1).strip()
    
    # Extract plus code
    plus_match = re.search(r'[\'"]?(?:Plus code|plus code):\s*([^"\']+)["\']', snapshot_text)
    if plus_match:
        detail['plus_code'] = plus_match.group(1).strip()
    
    return detail


def write_csv(businesses: list[dict], output_path: str = "./google-maps-export.csv"):
    """Write the businesses list to a CSV file with a single `reviews` JSON column."""
    fieldnames = [
        "Company", "category", "rating", "address", "phone", "website",
        "hours", "plus_code", "description", "google_maps_url", "address_snippet",
        "leadSource", "reviews"
    ]

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for biz in businesses:
            # Normalize name -> Company
            if 'name' in biz and 'Company' not in biz:
                biz['Company'] = biz['name']

            row = {}
            for field in fieldnames:
                if field == "reviews":
                    continue
                val = biz.get(field, "")
                row[field] = val.strip() if isinstance(val, str) else (val or "")
            row["leadSource"] = row.get("leadSource") or "googleMaps"

            # Build reviews cell
            reviews_list = biz.get('reviews', [])
            if isinstance(reviews_list, str):
                reviews_list = []
            row["reviews"] = json.dumps({
                "google_rating": biz.get("google_rating"),
                "google_review_count": biz.get("google_review_count"),
                "services": biz.get("services", []),
                "reviews": reviews_list
            }, ensure_ascii=False)

            writer.writerow(row)

    return output_path


def write_json(businesses: list[dict], output_path: str = "./google-maps-export.json"):
    """Write the businesses list to a JSON file (preserves reviews and photos arrays)."""
    output_data = {
        "scraped_at": datetime.now().isoformat(),
        "total_businesses": len(businesses),
        "businesses": businesses
    }

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output_data, f, indent=2, ensure_ascii=False)

    return output_path


def write_reviews_csv(businesses: list[dict], output_path: str = "./reviews.csv"):
    """
    Write all reviews from all businesses to a separate CSV file.
    Each review becomes a row with Company name for reference.
    """
    fieldnames = [
        "Company", "phone", "reviewer", "rating", "review_text",
        "relative_date"
    ]

    all_reviews = []
    for biz in businesses:
        biz_name = biz.get('Company') or biz.get('name', 'Unknown')
        biz_phone = biz.get('phone', '')
        reviews = biz.get('reviews', [])

        for review in reviews:
            row = {
                "Company": biz_name,
                "phone": biz_phone,
                "reviewer": review.get('reviewer') or review.get('name', ''),
                "rating": review.get('rating', ''),
                "review_text": review.get('text', ''),
                "relative_date": review.get('date', ''),
            }
            all_reviews.append(row)

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_reviews)

    return output_path


def parse_reviews(reviews_json: str | dict) -> list[dict]:
    """
    Parse reviews from the JSON output of the reviews extraction JS.

    Args:
        reviews_json: Either a JSON string or a dict with 'reviews' key

    Returns:
        List of review dicts with keys: name, rating, text, date, likes
    """
    if isinstance(reviews_json, str):
        data = json.loads(reviews_json)
    else:
        data = reviews_json

    # Handle both direct array and wrapped format
    reviews = data if isinstance(data, list) else data.get('reviews', [])

    return reviews


def parse_owner_photos(photos_json: str | dict) -> list[dict]:
    """
    Parse owner photos from the JSON output of the photos extraction JS.

    Args:
        photos_json: Either a JSON string or a dict with photos data

    Returns:
        List of photo dicts with keys: url, is_owner, description
    """
    if isinstance(photos_json, str):
        data = json.loads(photos_json)
    else:
        data = photos_json

    # Handle different return formats
    if isinstance(data, list):
        return data
    elif 'owner_photo_urls' in data:
        # Convert simple URL list to photo objects
        return [
            {"url": url, "is_owner": True, "description": ""}
            for url in data['owner_photo_urls']
        ]
    elif 'owner_photos' in data:
        return data['owner_photos']
    elif 'all_photos' in data:
        return [p for p in data['all_photos'] if p.get('is_owner')]

    return []


# === Example usage in execute_code ===
# from hermes_tools import browser_snapshot, browser_click, browser_back, browser_console
# import time
#
# # Get the list snapshot
# result = browser_snapshot(full=True)
# businesses = parse_list_results(result["snapshot"])
#
# # For full details including reviews and photos, iterate and click into each
# for biz in businesses:
#     browser_click(ref=biz.get("link_ref"))
#     time.sleep(2)
#
#     # Get basic details
#     detail_snap = browser_snapshot(full=True)
#     details = parse_detail_panel(detail_snap["snapshot"])
#     biz.update(details)
#
#     # Extract all reviews (scroll to load them all)
#     reviews_js = """
#     (() => {
#         const mains = document.querySelectorAll('[role="main"]');
#         const main = mains[1];
#         if (!main) return JSON.stringify({error: 'no detail panel'});
#         const reviewsContainer = main.querySelector('[role="feed"]') || main;
#         let scrollCount = 0;
#         let lastHeight = 0;
#         for (let i = 0; i < 30; i++) {
#             reviewsContainer.scrollBy(0, 1000);
#             const start = Date.now();
#             while (Date.now() - start < 500) {}
#             if (reviewsContainer.scrollHeight === lastHeight) break;
#             lastHeight = reviewsContainer.scrollHeight;
#         }
#         const reviewEls = main.querySelectorAll('[role="feed"] > div');
#         const reviews = [];
#         reviewEls.forEach((el, idx) => {
#             const nameEl = el.querySelector('[class*="user"], [class*="author"]');
#             const ratingEl = el.querySelector('button[aria-label*="star"]');
#             const textEl = el.querySelector('[class*="review"]');
#             const dateEl = el.querySelector('span[aria-label*="ago"]');
#             let rating = null;
#             if (ratingEl) {
#                 const m = ratingEl.getAttribute('aria-label').match(/(\d+(?:\.\d+)?)\s*stars?/);
#                 rating = m ? m[1] : null;
#             }
#             if (textEl || rating) {
#                 reviews.push({
#                     name: nameEl?.textContent?.trim() || `Reviewer ${idx}`,
#                     rating: rating,
#                     text: textEl?.textContent?.trim() || '',
#                     date: dateEl?.textContent?.trim() || ''
#                 });
#             }
#         });
#         return JSON.stringify({reviews: reviews});
#     })()
#     """
#     reviews_result = browser_console(expression=reviews_js)
#     biz['reviews'] = parse_reviews(reviews_result.get('result', '{}'))
#
#     # Extract owner photos
#     photos_js = """
#     (() => {
#         const mains = document.querySelectorAll('[role="main"]');
#         const main = mains[1];
#         if (!main) return JSON.stringify({error: 'no detail panel'});
#         const photos = [];
#         main.querySelectorAll('img[src*="googleusercontent"]').forEach(el => {
#             const parent = el.closest('[aria-label]');
#             const aria = parent?.getAttribute('aria-label') || '';
#             const isOwner = aria.includes('owner') || aria.includes('Owner');
#             photos.push({
#                 url: el.src.replace(/=w\\d+-h\\d+/, '=w800-h800'),
#                 is_owner: isOwner,
#                 description: aria.replace('Photo', '').trim()
#             });
#         });
#         return JSON.stringify({owner_photos: photos.filter(p => p.is_owner)});
#     })()
#     """
#     photos_result = browser_console(expression=photos_js)
#     biz['owner_photos'] = parse_owner_photos(photos_result.get('result', '{}'))
#
#     browser_back()
#     time.sleep(1)
#
# # Write outputs
# write_csv(businesses, "./google-maps-export.csv")
# write_json(businesses, "./google-maps-export.json")
# write_reviews_csv(businesses, "./reviews.csv")
#
# print(f"Exported {len(businesses)} businesses")
# print(f"  - CSV: ./google-maps-export.csv")
# print(f"  - JSON: ./google-maps-export.json")
# print(f"  - Reviews: ./reviews.csv")
