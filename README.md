# Google Maps Business + Reviews Scraper

Complete Google Maps scraping toolkit — extract business listings, customer reviews, and services from Google Maps using Selenium + Chrome DevTools Protocol.

## Features

- **Business listings** — name, category, rating, address, phone, website, hours
- **Customer reviews** — reviewer, rating, full text (expanded), date
- **Services** — extracted from About tab (Offerings, Service options, Highlights)
- **Review text cleanup** — strips truncated `… More` artifacts, owner responses, UI noise
- **Two modes** — city discovery (search + scrape) or CSV lookup (existing company list)
- **Deduplication** — by normalized company name across regions
- **Progressive saving** — backups every 25 companies, resumable

## Prerequisites

- Python 3.9+
- [Selenium](https://selenium-python.readthedocs.io/) (`pip install selenium`)
- Chrome browser with remote debugging on port 9222
- Logged into Google account in Chrome (for full review access)

## Quick Start

### City Discovery Mode

Search for businesses in cities, then scrape reviews for each:

```bash
python3 scripts/scrape-with-reviews.py \
  --cities "San Jose CA,Oakland CA,Fremont CA" \
  --query "HVAC repair" \
  --max-reviews 20 \
  --output ./hvac-bay-area
```

### CSV Lookup Mode

Take an existing CSV and look up reviews for each company:

```bash
python3 scripts/scrape-with-reviews.py \
  --csv ./companies.csv \
  --max-reviews 20 \
  --output ./reviews-output
```

### Using the Bulk Feed Extractor

Extract listings from a Maps search results page (standalone JS):

```bash
# Load bulk-feed-extract.js in browser console or Selenium
node -e "console.log('Use with Selenium execute_script')"
```

## Output Files

Each run produces 3 files:

| File | Description |
|------|-------------|
| `{slug}-businesses.csv` | One row per company with reviews JSON column |
| `{slug}-reviews.csv` | Flat file — one row per review |
| `{slug}-full.json` | Complete nested JSON backup |

### Business CSV Columns

```
Company, category, rating, address, phone, website, hours,
google_maps_url, leadSource, reviews
```

### Reviews JSON Structure

The `reviews` column contains:

```json
{
  "google_rating": "4.5",
  "google_review_count": "127",
  "services": ["AC Repair", "Furnace Installation"],
  "reviews": [
    {"reviewer": "John D.", "rating": 5, "text": "Great service!", "date": "2 months ago"}
  ]
}
```

## Architecture

### Review Extraction Pipeline

1. Navigate to company URL → wait for load
2. Click **About tab** → parse services (split on Material Design checkmarks `\ue5ca`)
3. Click **Reviews tab** → scroll to load reviews
4. **Expand truncated reviews** — click `button.w8nwRe` "More" buttons (3 rounds)
5. Extract page text → parse via time-marker anchoring (`X months ago`)
6. Clean text — strip `… More`, owner responses, UI artifacts

### Key Design Decisions

- **JS loaded from files** — inline JS in Python strings causes Selenium parse errors
- **Multi-round expansion** — expanding one review reveals new truncated ones below
- **Scroll container auto-detection** — handles both old (`[role="feed"]`) and new (2026) Maps layouts
- **Single JSON column** — cleaner CSV than 5+ separate review columns
- **Time-marker parsing** — reviews don't have structured containers; parsed from raw text using relative dates as anchors

## Sample Output

Real output from production runs (business listings across 3 cities, and extracted customer reviews):

**Business listings** — [`samples/sample-business-output.csv`](samples/sample-business-output.csv)

| Company | Category | Rating | Reviews | Phone |
|---|---|---|---|---|
| M&M Roofing, Siding & Windows - Austin | Roofing contractor | 4.7 | 127 | (512) 831-4785 |

**Customer reviews** — [`samples/sample-reviews-output.csv`](samples/sample-reviews-output.csv)

| Reviewer | Rating | Review |
|---|---|---|
| Isla Penrose | 5★ | I used the air conditioning repair service, and they did a great job… |

## Performance

- ~8-10 seconds per company (full pipeline)
- 300 companies in ~50 minutes
- Progress saves every 25 companies (resumable)

## Files

| File | Purpose |
|------|---------|
| `scripts/scrape-with-reviews.py` | Main scraper (city discovery + CSV lookup modes) |
| `scripts/parse-results.py` | CSV export helper with reviews JSON column |
| `scripts/bulk-feed-extract.js` | Standalone JS for feed-level listing extraction |
| `SKILL.md` | Full documentation, pitfalls, and workflows |

## License

MIT
