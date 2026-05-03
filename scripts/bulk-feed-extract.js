// Google Maps feed-level bulk extraction JS
// Usage: save to /tmp/hvac_scraper.js, load with open().read(), pass to driver.execute_script()
// Returns: JSON {count: N, items: [{Company, rating, category, address, phone, website, hours, google_maps_url}]}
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
    const addrMatch = fullText.match(/(\d+[\w\s]+(?:St|Blvd|Ave|Dr|Ln|Way|Ct|Rd|Pkwy|Circle|Court|Street|Boulevard|Avenue|Drive|Lane|Road)[^]*?(?:CA|California)\s*\d{0,5})/);
    let rating = '';
    if (ratingEl) {
        const m = ratingEl.getAttribute('aria-label').match(/[\d.]+/);
        if (m) rating = m[0];
    }
    let category = '';
    const catPatterns = ['HVAC', 'Heating', 'Air', 'Contractor', 'Plumbing', 'Mechanical', 'Cooling', 'Furnace'];
    for (const t of texts) {
        if (catPatterns.some(p => t.includes(p)) && t.length < 60) { category = t; break; }
    }
    items.push({
        Company: name, rating: rating, category: category,
        address: addrMatch ? addrMatch[1].trim().substring(0, 200) : '',
        phone: phone, website: webEl ? new URL(webEl.href).hostname : '',
        hours: '', google_maps_url: link ? link.href : ''
    });
});
return JSON.stringify({count: items.length, items: items});
