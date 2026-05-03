#!/usr/bin/env python3
"""
Google Maps scraper with full review extraction.

Requires: Selenium + Chrome on port 9222 logged into Google.
Uses: instagram_activity.build_driver helper.

Usage:
  python3 scrape-with-reviews.py --cities "San Jose CA,Fremont CA" --query "HVAC repair"
  python3 scrape-with-reviews.py --csv input.csv --max-reviews 20

The --csv mode reads Company + address columns from an existing CSV and looks up each company.
The --cities mode searches for businesses in each city.

Output:
  - {slug}-businesses.csv    — one row per business with review summary columns
  - {slug}-reviews.csv       — one row per review (flat, CRM-friendly)
  - {slug}-full.json         — complete structured data with all reviews
"""
import json, time, csv, sys, os, re, functools, subprocess, urllib.parse, argparse

print = functools.partial(print, flush=True)

# ─── JS HELPER FUNCTIONS (saved to /tmp/ at runtime) ───────────────────────

JS_EXTRACT_LISTINGS = r"""
const feed = document.querySelector('[role="feed"]');
if (!feed) return JSON.stringify({error: 'no feed', items: []});
const arts = feed.querySelectorAll('div[role="article"]');
const items = [];
arts.forEach(a => {
    const name = a.getAttribute('aria-label') || '';
    if (!name || name === 'Ad' || name === 'Results') return;
    const link = a.querySelector('a[href*="/maps/place/"]');
    const ratingEl = a.querySelector('[role="img"][aria-label*="star"]');
    const texts = [];
    a.querySelectorAll('span').forEach(s => {
        const t = s.textContent.trim();
        if (t && t !== name && t.length < 200 && !texts.includes(t)) texts.push(t);
    });
    const fullText = texts.join(' ');
    const phone = (fullText.match(/\(\d{3}\)\s*\d{3}-\d{4}/) || [])[0] || '';
    const webEl = Array.from(a.querySelectorAll('a')).find(l => l.textContent.trim() === 'Website');
    let rating = '';
    if (ratingEl) { const m = ratingEl.getAttribute('aria-label').match(/[\d.]+/); if (m) rating = m[0]; }
    let category = '';
    const catPats = ['HVAC','Heating','Air','Contractor','Plumbing','Mechanical','Cooling','Furnace',
                     'Coffee','Restaurant','Dentist','Doctor','Plumber','Electrician','Roofing',
                     'Landscaping','Auto','Salon','Gym','Fitness','Yoga','Pizza','Burger','Thai',
                     'Chinese','Mexican','Japanese','Italian','Bakery','Barber','Nail','Massage',
                     'Chiropractor','Veterinarian','Painting','Garage','Tree','Pest','Pool'];
    for (const t of texts) {
        if (catPats.some(p => t.includes(p)) && t.length < 60) { category = t; break; }
    }
    const addrMatch = fullText.match(/(\d+[\w\s]+(?:St|Blvd|Ave|Dr|Ln|Way|Ct|Rd|Pkwy|Circle|Court|Street|Boulevard|Avenue|Drive|Lane|Road)[^]*?(?:CA|TX|NY|FL|IL|WA|OR|NV|AZ)\s*\d{0,5})/);
    items.push({
        Company: name, rating: rating, category: category,
        address: addrMatch ? addrMatch[1].trim().substring(0,200) : '',
        phone: phone, website: webEl ? new URL(webEl.href).hostname : '',
        hours: '', google_maps_url: link ? link.href : ''
    });
});
return JSON.stringify({count: items.length, items: items});
"""

JS_GET_OVERVIEW = r"""
const main = document.querySelector('[role="main"]');
if (!main) return JSON.stringify({rating: null, count: null});
const text = main.textContent;
const ratingEl = main.querySelector('div[role="img"][aria-label*="star"], button[aria-label*="star"]');
let rating = null;
if (ratingEl) {
    const m = ratingEl.getAttribute('aria-label').match(/(\d+\.?\d*)/);
    if (m) rating = m[1];
}
const countMatch = text.match(/(\d[\d,]*)\s*(?:Google\s*)?(?:reviews?)/i);
const count = countMatch ? countMatch[1] : null;
return JSON.stringify({rating, count});
"""

JS_CLICK_REVIEWS_TAB = r"""
const main = document.querySelector('[role="main"]');
if (!main) return JSON.stringify({clicked: false, reason: 'no main'});
const buttons = main.querySelectorAll('button');
for (const b of buttons) {
    const aria = b.getAttribute('aria-label') || '';
    if (aria.match(/^Reviews\s+for\s+/i)) {
        b.click();
        return JSON.stringify({clicked: true, aria: aria});
    }
}
return JSON.stringify({clicked: false, reason: 'no reviews button'});
"""

JS_CLICK_ABOUT_TAB = r"""
const main = document.querySelector('[role="main"]');
if (!main) return JSON.stringify({clicked: false, reason: 'no main'});
const buttons = main.querySelectorAll('button');
for (const b of buttons) {
    const aria = b.getAttribute('aria-label') || '';
    if (aria.match(/^About\s+/i)) {
        b.click();
        return JSON.stringify({clicked: true, aria: aria});
    }
}
return JSON.stringify({clicked: false, reason: 'no about button'});
"""

JS_SCROLL_FEED = r"""
const main = document.querySelector('[role="main"]');
if (main) {
    // Try [role="feed"] first (older Maps layout)
    const feed = main.querySelector('[role="feed"]');
    if (feed) { feed.scrollBy(0, 800); return; }
    // Newer Maps: find the scrollable reviews container by aria-label
    const containers = main.querySelectorAll('[aria-label]');
    for (const c of containers) {
        const label = c.getAttribute('aria-label') || '';
        if (label.toLowerCase().includes('review') && c.scrollHeight > c.clientHeight + 50) {
            c.scrollTop += 800;
            return;
        }
    }
    // Fallback: biggest scrollable container
    let best = null;
    const all = main.querySelectorAll('*');
    for (const el of all) {
        const style = window.getComputedStyle(el);
        if ((style.overflowY === 'auto' || style.overflowY === 'scroll') && el.scrollHeight > el.clientHeight + 100) {
            if (!best || el.scrollHeight > best.scrollHeight) best = el;
        }
    }
    if (best) best.scrollTop += 800;
}
"""

JS_GET_TEXT = r"""
const main = document.querySelector('[role="main"]');
return main ? main.textContent : '';
"""

JS_EXPAND_REVIEWS = r"""
const main = document.querySelector('[role="main"]');
if (!main) return JSON.stringify({clicked: 0});
let count = 0;
// Primary: Google Maps "More" expander button class
const w8nwReButtons = main.querySelectorAll('button.w8nwRe');
for (const b of w8nwReButtons) {
    try { b.click(); count++; } catch(e) {}
}
// Secondary: broader search for any "More" expander elements
const allElements = main.querySelectorAll('button, [role="button"], span[jsaction], div[jsaction], a[role="button"]');
for (const el of allElements) {
    const text = el.textContent.trim();
    const aria = (el.getAttribute('aria-label') || '').trim();
    if (text === 'More' || text === '… More' || text.endsWith('… More') ||
        aria === 'More' || aria === 'See more' || aria.startsWith('Expand') || aria.startsWith('Read more') ||
        aria.toLowerCase().includes('expand review') || aria.toLowerCase().includes('show full')) {
        try { el.click(); count++; } catch(e) {}
    }
}
return JSON.stringify({clicked: count});
"""

JS_GET_DETAIL = r"""
const main = document.querySelector('[role="main"]');
if (!main) return JSON.stringify({error: 'no main'});
const text = main.textContent;
const detail = {};
detail.name = main.querySelector('h1')?.textContent || '';
const addrMatch = text.match(/(\d+[\w\s]+(?:St|Blvd|Ave|Dr|Ln|Way|Ct|Rd|Pkwy)[^]*?(?:CA|TX|NY|FL|IL|WA|OR|NV|AZ)\s+\d{5})/);
if (addrMatch) detail.address = addrMatch[1].trim();
const phoneMatch = text.match(/\(\d{3}\)\s*\d{3}-\d{4}/);
if (phoneMatch) detail.phone = phoneMatch[0];
main.querySelectorAll('a[href]').forEach(a => {
    const href = a.href || '';
    if (href.startsWith('http') && !href.includes('google.com') && !href.includes('gstatic') && !href.includes('googleapis')) {
        try { const url = new URL(href); if (url.hostname !== 'www.google.com') detail.website = url.hostname; } catch(e) {}
    }
});
const hoursMatch = text.match(/(Open [\d]+ hours|Open 24 hours|Closed[^·]*?Opens \d+:?\d*\s*(?:AM|PM))/);
if (hoursMatch) detail.hours = hoursMatch[1];
return JSON.stringify(detail);
"""


# ─── REVIEW PARSING (Python, uses time-marker anchoring) ────────────────────

OWNER_RESPONSE_PATTERNS = [
    r'^Thank\s+you', r'^Thanks\s+', r'^Hi\s+[A-Z]', r'^We\s+appreciate',
    r'^We\s+are\s+', r'^We\s+first\s+', r'^We\s+had\s+', r'^Thank\s+you\s+for\s+your',
    r'^Our\s+team', r'^I\s+apologize', r'^Please\s+contact', r'^Sorry',
    r'^Response\s+from\s+the\s+owner', r'^We\s+value\s+your',
]

def parse_reviews(reviews_text):
    """Extract structured reviews from Reviews tab text using time markers."""
    times = list(re.finditer(
        r'((?:a|\d+)\s+(?:second|minute|hour|day|week|month|year)s?\s+ago)',
        reviews_text, re.I
    ))
    if not times:
        return []

    reviews = []
    for i, tm in enumerate(times):
        review = {'date': tm.group(1)}

        # Text after time marker, before next time marker
        start = tm.end()
        end = times[i+1].start() if i+1 < len(times) else len(reviews_text)
        chunk = reviews_text[start:end]
        chunk_clean = re.sub(r'[\ue000-\uf8ff]+', ' ', chunk).strip()
        chunk_clean = re.sub(r'^(?:More[\s\xa0]*)?(?:Like[\s\xa0]*)?(?:Share[\s\xa0]*)*', '', chunk_clean).strip()
        chunk_clean = re.sub(r'^[^A-Z\u00C0-\u024F"\'(0-9]+', '', chunk_clean)

        # Also strip "More +N", "More Like", "More Translated" that appear at start of chunks
        chunk_clean = re.sub(r'^More\s+\+\d+\s*', '', chunk_clean)
        chunk_clean = re.sub(r'^More\s+Like\s*', '', chunk_clean)

        like_idx = chunk_clean.find('Like')
        if like_idx > 5:
            review_text = chunk_clean[:like_idx].strip()[:1000]
        elif chunk_clean and not chunk_clean.startswith('Sort'):
            review_text = chunk_clean.strip()[:1000]
        else:
            review_text = ''

        # Clean trailing "More" / "… More" from unexpanded review text
        if review_text:
            # "More" followed by anything = truncated review, strip from … More onwards
            review_text = re.sub(r'\s*…\s*More.*$', '', review_text)
            review_text = re.sub(r'\s*\.{3}\s*More.*$', '', review_text)
            review_text = re.sub(r'\s+More\s+Like.*$', '', review_text)  # "More Like Share" artifacts
            review_text = re.sub(r'\s+More\s+Translated.*$', '', review_text)
            review_text = re.sub(r'\s+More\s+\+\d+$', '', review_text)
            review_text = re.sub(r'\s+More0.*$', '', review_text)  # "More0:14" video timestamp
            review_text = re.sub(r'\s+More$', '', review_text)
            # Trailing ellipsis = text was truncated and full review wasn't captured
            review_text = re.sub(r'\s*…\s*$', '', review_text)
            review_text = re.sub(r'\s*\.{3}\s*$', '', review_text)
            review_text = review_text.strip()

        # Skip owner responses
        if review_text:
            is_owner = any(re.match(pat, review_text) for pat in OWNER_RESPONSE_PATTERNS)
            if is_owner:
                continue

        if not review_text or len(review_text) <= 5:
            continue
        review['text'] = review_text

        # Name: look BEFORE the time marker
        before_start = times[i-1].end() if i > 0 else 0
        before = reviews_text[before_start:tm.start()]
        before_clean = _extract_name_from_before(before)
        review['reviewer'] = _clean_reviewer_name(before_clean)

        # Rating: count filled star chars
        stars = before.count('\ue838')
        if 0 < stars <= 5:
            review['rating'] = stars

        reviews.append(review)
    return reviews


def _extract_name_from_before(before):
    """Extract reviewer name from the text block before a time marker."""
    before_no_stars = before.rstrip('\ue838\ue83a')
    before_clean = re.sub(r'[\ue000-\uf8ff]+', ' ', before_no_stars).strip()

    resp_idx = before_clean.rfind('Response from the owner')
    if resp_idx >= 0:
        before_clean = before_clean[resp_idx + len('Response from the owner'):]

    before_clean = re.sub(r'^[\s\xa0]*(?:More[\s\xa0]+)?(?:Like[\s\xa0]+)?(?:Share[\s\xa0]+)*', '', before_clean).strip()
    before_clean = re.sub(r'^[^A-Z\u00C0-\u024F]+', '', before_clean)
    before_clean = re.sub(r'\s*·\s*\d+\s*(?:photos?|photo)\s*$', '', before_clean).strip()
    before_clean = re.sub(r'\s*\d+\s*(?:photos?|photo)\s*$', '', before_clean).strip()

    name = 'MISSING'
    # Pattern 1: "Name N reviews"
    m = re.search(r'([A-Z\u00C0-\u024F][A-Za-z\u00C0-\u024F\s.\-\']{1,40}?)\d+\s*reviews?$', before_clean)
    if m:
        name = m.group(1).strip()
    else:
        m2 = re.search(r'([A-Z\u00C0-\u024F][A-Za-z\u00C0-\u024F\s.\-\']{1,40}?)Local\s+Guide.*?\d+\s*reviews?$', before_clean)
        if m2:
            name = m2.group(1).strip()
        else:
            m3 = re.search(r'([A-Z\u00C0-\u024F][A-Za-z\u00C0-\u024F\s.\-\']{2,40}?)Local\s+Guide', before_clean)
            if m3:
                name = m3.group(1).strip()
            else:
                stripped = re.sub(r'\d+\s*reviews?\s*$', '', before_clean).strip()
                stripped = re.sub(r'\s*·\s*$', '', stripped).strip()
                if 2 <= len(stripped) <= 50 and re.match(r'^[A-Z\u00C0-\u024F]', stripped):
                    if not re.search(r'[.!?].*[A-Z]', stripped):
                        name = stripped
    return name


def _clean_reviewer_name(name):
    """Clean and validate reviewer name."""
    name = name.strip()
    name = re.sub(r'\s*Local Guide\s*$', '', name)
    name = re.sub(r'^(?:More\s+)?(?:Like\s+)?Share\s+', '', name)
    name = re.sub(r'^(?:More\s+)?Like\s+', '', name)
    name = re.sub(r'\s+(?:More\s+)?(?:Like\s+)?Share$', '', name)
    name = re.sub(r'^[^A-Z\u00C0-\u024F]+', '', name).strip()

    bad = {'Share', 'Like', 'More', 'Edited', 'Sort', 'Overview', 'About', 'Reviews'}
    if not name or name in bad or len(name) < 2 or len(name) > 50 or not name[0].isupper():
        return 'MISSING'
    return name


def parse_services(about_text):
    """Extract services from About tab text."""
    services = []
    for section in ['Offerings', 'Service options', 'Highlights']:
        match = re.search(rf'{section}(.+?)(?:Overview|Reviews|About|$)', about_text)
        if match:
            items = match.group(1).split('\ue5ca')
            for item in items:
                clean = re.sub(r'[\ue000-\uf8ff\s]+', ' ', item).strip()
                if 2 < len(clean) < 80 and clean not in services:
                    services.append(clean)
    return services


# ─── CSV OUTPUT ─────────────────────────────────────────────────────────────

BUSINESS_FIELDNAMES = [
    "Company", "category", "rating", "address", "phone", "website",
    "hours", "google_maps_url", "leadSource", "reviews"
]

REVIEW_FIELDNAMES = [
    "Company", "phone", "reviewer", "rating", "date", "text"
]


def _build_reviews_cell(biz):
    """Build the reviews JSON cell: {"google_rating", "google_review_count", "services": [], "reviews": []}"""
    cell = {
        "google_rating": biz.get("google_rating"),
        "google_review_count": biz.get("google_review_count"),
        "services": biz.get("services", []),
        "reviews": biz.get("reviews", [])
    }
    return json.dumps(cell, ensure_ascii=False)


def write_businesses_csv(businesses, path):
    """Write businesses CSV with a single `reviews` JSON column."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=BUSINESS_FIELDNAMES)
        writer.writeheader()
        for biz in businesses:
            row = {}
            for field in BUSINESS_FIELDNAMES:
                if field == "reviews":
                    continue  # handled separately
                val = biz.get(field, "")
                row[field] = val.strip() if isinstance(val, str) else (val or "")
            row["reviews"] = _build_reviews_cell(biz)
            writer.writerow(row)
    return path


def write_reviews_csv(businesses, path):
    """Write flat reviews CSV — one row per review."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=REVIEW_FIELDNAMES)
        writer.writeheader()
        for biz in businesses:
            reviews_data = biz.get("reviews_data", biz.get("reviews", []))
            # If reviews is a string (raw JSON), skip; if list, iterate
            if isinstance(reviews_data, list):
                for rev in reviews_data:
                    writer.writerow({
                        "Company": biz.get("Company", ""),
                        "phone": biz.get("phone", ""),
                        "reviewer": rev.get("reviewer", ""),
                        "rating": rev.get("rating", ""),
                        "date": rev.get("date", ""),
                        "text": rev.get("text", "")
                    })
    return path


def write_full_json(businesses, path):
    """Write complete structured JSON."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump({
            "scraped_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "total_businesses": len(businesses),
            "businesses": businesses
        }, f, indent=2, ensure_ascii=False)
    return path


# ─── SCRAPER ENGINE ─────────────────────────────────────────────────────────

def init_driver():
    """Initialize Selenium driver on local Chrome."""
    # Kill old chromedriver
    result = subprocess.run(["lsof", "-i", ":9222"], capture_output=True, text=True)
    for line in result.stdout.strip().split("\n")[1:]:
        parts = line.split()
        if "chromedri" in parts[0]:
            os.kill(int(parts[1]), 9)
            print(f"Killed old chromedriver PID {parts[1]}")

    sys.path.insert(0, '/Users/skd/.hermes/scripts')
    from instagram_activity import build_driver
    driver = build_driver("127.0.0.1:9222")
    driver.set_page_load_timeout(30)
    return driver


def save_js_files():
    """Write JS helper files to /tmp/."""
    files = {
        'gm_extract_listings.js': JS_EXTRACT_LISTINGS,
        'gm_get_overview.js': JS_GET_OVERVIEW,
        'gm_click_reviews_tab.js': JS_CLICK_REVIEWS_TAB,
        'gm_click_about_tab.js': JS_CLICK_ABOUT_TAB,
        'gm_scroll_feed.js': JS_SCROLL_FEED,
        'gm_get_text.js': JS_GET_TEXT,
        'gm_expand_reviews.js': JS_EXPAND_REVIEWS,
        'gm_get_detail.js': JS_GET_DETAIL,
    }
    for name, content in files.items():
        with open(f'/tmp/{name}', 'w') as f:
            f.write(content)
    return files


def load_js(name):
    with open(f'/tmp/{name}') as f:
        return f.read()


def scrape_city(driver, city, query="HVAC repair", max_reviews=20, scroll_count=15):
    """Scrape all businesses with reviews for a single city."""
    slug = city.lower().replace(' ', '-').replace(',', '')
    search_url = f"https://www.google.com/maps/search/{urllib.parse.quote(query)}+{urllib.parse.quote(city)}/"

    print(f"\n[{city}] Navigating to Google Maps...")
    try:
        driver.get(search_url)
        time.sleep(3)
    except:
        driver.execute_script("window.stop()")
        time.sleep(1)

    # Scroll to load listings
    print(f"[{city}] Scrolling feed ({scroll_count}x)...")
    for _ in range(scroll_count):
        driver.execute_script("document.querySelector('[role=\"feed\"]').scrollBy(0, 1500);")
        time.sleep(0.5)
    time.sleep(1)

    # Extract listings
    raw = driver.execute_script(load_js('gm_extract_listings.js'))
    data = json.loads(raw)
    items = data.get('items', [])
    print(f"[{city}] Found {len(items)} listings")

    # For each listing, click in and extract reviews
    for idx, biz in enumerate(items):
        name = biz.get('Company', '')
        maps_url = biz.get('google_maps_url', '')

        if not maps_url:
            print(f"  [{idx+1}] {name} — no maps URL, skipping")
            continue

        # Navigate to search URL for this company (search URL loads full detail panel)
        search_term = name.replace('&', 'and').replace("'", '')
        city_short = city.split(',')[0].strip()
        company_url = f"https://www.google.com/maps/search/{urllib.parse.quote(search_term + ' ' + city_short)}/"

        try:
            driver.get(company_url)
            time.sleep(3)
        except:
            driver.execute_script("window.stop()")
            time.sleep(1)

        # Get overview (rating + review count)
        try:
            overview_raw = driver.execute_script(load_js('gm_get_overview.js'))
            overview = json.loads(overview_raw)
            biz['google_rating'] = overview.get('rating')
            biz['google_review_count'] = overview.get('count')
        except:
            biz['google_rating'] = None
            biz['google_review_count'] = None

        # Get detail data (phone, address, website, hours)
        try:
            detail_raw = driver.execute_script(load_js('gm_get_detail.js'))
            detail = json.loads(detail_raw)
            if detail.get('phone'): biz['phone'] = detail['phone']
            if detail.get('address'): biz['address'] = detail['address']
            if detail.get('website'): biz['website'] = detail['website']
            if detail.get('hours'): biz['hours'] = detail['hours']
        except:
            pass

        # Click About tab for services
        try:
            about_result = driver.execute_script(load_js('gm_click_about_tab.js'))
            about_data = json.loads(about_result)
            if about_data.get('clicked'):
                time.sleep(1.5)
                about_text = driver.execute_script(load_js('gm_get_text.js'))
                biz['services'] = parse_services(about_text)
            else:
                biz['services'] = []
        except:
            biz['services'] = []

        # Click Reviews tab
        try:
            click_result = driver.execute_script(load_js('gm_click_reviews_tab.js'))
            click_data = json.loads(click_result)
            time.sleep(2)
        except:
            click_data = {'clicked': False}

        # Scroll reviews to load them
        if click_data.get('clicked'):
            # Calculate scrolls needed: ~10 reviews per scroll
            review_count_str = biz.get('google_review_count', '0') or '0'
            review_count = int(re.sub(r'[^0-9]', '', str(review_count_str)) or '0')
            target_reviews = min(max_reviews, review_count)
            needed_scrolls = max(5, min(30, target_reviews // 5))

            for _ in range(needed_scrolls):
                driver.execute_script(load_js('gm_scroll_feed.js'))
                time.sleep(0.4)
            time.sleep(0.5)

        # Click all "More" buttons to expand truncated reviews (multiple rounds)
        expanded_total = 0
        for _round in range(3):
            try:
                expand_raw = driver.execute_script(load_js('gm_expand_reviews.js'))
                expand_data = json.loads(expand_raw)
                expanded_total += expand_data.get('clicked', 0)
                time.sleep(0.8)
            except:
                pass

        # Extract reviews text and parse
        try:
            reviews_text = driver.execute_script(load_js('gm_get_text.js'))
            parsed_reviews = parse_reviews(reviews_text)
            # Trim to max_reviews
            biz['reviews'] = parsed_reviews[:max_reviews]
        except Exception as e:
            biz['reviews'] = []

        biz['leadSource'] = 'googleMaps'
        rev_count = len(biz.get('reviews', []))
        print(f"  [{idx+1}/{len(items)}] {name}: {biz.get('google_rating','?')}★ ({biz.get('google_review_count','?')}) | {rev_count} reviews scraped")

        time.sleep(0.5)

    return items


def scrape_companies(driver, companies, max_reviews=20):
    """Scrape reviews for a list of companies from an existing CSV."""
    results = []
    for idx, comp in enumerate(companies):
        name = comp.get('Company', '')
        address = comp.get('address', '')

        search_term = name.replace('&', 'and').replace("'", '')
        city_match = re.search(r'([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*),\s*[A-Z]{2}', address)
        if city_match:
            search_term += f" {city_match.group(0)}"

        company_url = f"https://www.google.com/maps/search/{urllib.parse.quote(search_term)}/"

        try:
            driver.get(company_url)
            time.sleep(3)
        except:
            driver.execute_script("window.stop()")
            time.sleep(1)

        # Overview
        try:
            overview_raw = driver.execute_script(load_js('gm_get_overview.js'))
            overview = json.loads(overview_raw)
            comp['google_rating'] = overview.get('rating')
            comp['google_review_count'] = overview.get('count')
        except:
            comp['google_rating'] = None
            comp['google_review_count'] = None

        # Detail
        try:
            detail_raw = driver.execute_script(load_js('gm_get_detail.js'))
            detail = json.loads(detail_raw)
            if detail.get('phone') and not comp.get('phone'): comp['phone'] = detail['phone']
            if detail.get('address') and not comp.get('address'): comp['address'] = detail['address']
            if detail.get('website') and not comp.get('website'): comp['website'] = detail['website']
            if detail.get('hours') and not comp.get('hours'): comp['hours'] = detail['hours']
        except:
            pass

        # Click About tab for services
        try:
            about_result = driver.execute_script(load_js('gm_click_about_tab.js'))
            about_data = json.loads(about_result)
            if about_data.get('clicked'):
                time.sleep(1.5)
                about_text = driver.execute_script(load_js('gm_get_text.js'))
                comp['services'] = parse_services(about_text)
            else:
                comp['services'] = []
        except:
            comp['services'] = []

        # Reviews tab
        try:
            click_result = driver.execute_script(load_js('gm_click_reviews_tab.js'))
            click_data = json.loads(click_result)
            time.sleep(2)
        except:
            click_data = {'clicked': False}

        if click_data.get('clicked'):
            review_count_str = comp.get('google_review_count', '0') or '0'
            review_count = int(re.sub(r'[^0-9]', '', str(review_count_str)) or '0')
            needed_scrolls = max(5, min(30, min(max_reviews, review_count) // 5))
            for _ in range(needed_scrolls):
                driver.execute_script(load_js('gm_scroll_feed.js'))
                time.sleep(0.4)
            time.sleep(0.5)

        # Click all "More" buttons to expand truncated reviews (multiple rounds)
        for _round in range(3):
            try:
                driver.execute_script(load_js('gm_expand_reviews.js'))
                time.sleep(0.8)
            except:
                pass

        try:
            reviews_text = driver.execute_script(load_js('gm_get_text.js'))
            parsed = parse_reviews(reviews_text)
            comp['reviews'] = parsed[:max_reviews]
        except:
            comp['reviews'] = []

        comp['leadSource'] = 'googleMaps'
        rev_count = len(comp.get('reviews', []))
        print(f"[{idx+1}/{len(companies)}] {name}: {comp.get('google_rating','?')}★ ({comp.get('google_review_count','?')}) | {rev_count} reviews")

        time.sleep(0.5)
        results.append(comp)

    return results


# ─── MAIN ───────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Google Maps scraper with reviews')
    parser.add_argument('--cities', type=str, help='Comma-separated city names (e.g. "San Jose CA,Oakland CA")')
    parser.add_argument('--query', type=str, default='HVAC repair', help='Search query (default: HVAC repair)')
    parser.add_argument('--csv', type=str, help='Input CSV with Company column to look up reviews for')
    parser.add_argument('--output', type=str, default='./output', help='Output directory')
    parser.add_argument('--max-reviews', type=int, default=20, help='Max reviews per business (default: 20)')
    parser.add_argument('--scroll', type=int, default=15, help='Feed scroll count per city (default: 15)')
    args = parser.parse_args()

    os.makedirs(args.output, exist_ok=True)
    save_js_files()
    driver = init_driver()

    all_businesses = []

    if args.csv:
        # Mode: look up existing companies
        with open(args.csv, 'r', encoding='utf-8') as f:
            companies = list(csv.DictReader(f))
        print(f"Looking up {len(companies)} companies from {args.csv}")
        all_businesses = scrape_companies(driver, companies, max_reviews=args.max_reviews)

    elif args.cities:
        # Mode: discover + scrape cities
        cities = [c.strip() for c in args.cities.split(',')]
        print(f"Scraping {len(cities)} cities for '{args.query}'")
        for city in cities:
            items = scrape_city(driver, city, query=args.query,
                                max_reviews=args.max_reviews, scroll_count=args.scroll)
            all_businesses.extend(items)
    else:
        print("ERROR: Provide --cities or --csv")
        sys.exit(1)

    # Write output files
    slug = "scrape-results"
    if args.cities:
        slug = args.cities.split(',')[0].strip().lower().replace(' ', '-')

    biz_csv = os.path.join(args.output, f"{slug}-businesses.csv")
    rev_csv = os.path.join(args.output, f"{slug}-reviews.csv")
    full_json = os.path.join(args.output, f"{slug}-full.json")

    write_businesses_csv(all_businesses, biz_csv)
    write_reviews_csv(all_businesses, rev_csv)
    write_full_json(all_businesses, full_json)

    total_reviews = sum(len(b.get('reviews', [])) for b in all_businesses)
    print(f"\n{'='*60}")
    print(f"DONE: {len(all_businesses)} businesses, {total_reviews} reviews")
    print(f"  Businesses CSV: {biz_csv}")
    print(f"  Reviews CSV:    {rev_csv}")
    print(f"  Full JSON:      {full_json}")

    # Telegram notification
    subprocess.run(["bash", os.path.expanduser("~/.hermes/scripts/notify-telegram.sh"),
                    "Maps Scrape Done",
                    f"{len(all_businesses)} businesses, {total_reviews} reviews extracted",
                    "success"])
