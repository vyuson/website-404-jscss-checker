# Sitemap Asset Checker (Python)

Check CSS and JS assets across your websites for 404 errors and broken links.

## Features
- ✅ Checks ALL pages from sitemap (auto-filters out images, PDFs, etc.)
- ✅ Checks ALL CSS/JS assets per page (unlimited by default)
- ✅ **Smart asset caching** - Global assets (GTM, Analytics, etc.) checked only once per domain
- ✅ **CSV support** - Check multiple websites at once
- ✅ Fast batch processing (20 assets per batch by default)
- ✅ Respectful rate limiting with configurable delays
- ✅ HEAD/GET requests with automatic retries
- ✅ Optional Slack alerts for broken assets
- ✅ Detailed timing and summary reports with cache efficiency metrics

## Install
```bash
python -m venv .venv && source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp env.example .env  # optional if you want Slack alerts
```

## Usage

### Check a Single Website
```bash
# Check entire website (all pages, all assets)
python sitemap_asset_checker.py --site https://example.com/

# For testing - limit to first 5 pages
python sitemap_asset_checker.py --site https://example.com/ --page-limit 5
```

### Check Multiple Websites from CSV

1. **Create a CSV file** (e.g., `websites.csv`):
   ```csv
   website_url,sitemap_path
   https://example.com/,
   https://anothersite.com/,/page-sitemap.xml
   https://site3.com/,
   ```

2. **Run the checker**:
   ```bash
   python sitemap_asset_checker.py --sites-csv websites.csv
   ```

The script will check all websites in sequence and provide an overall summary.

### Advanced Options
```bash
# Adjust rate limiting (if you're getting rate-limited)
python sitemap_asset_checker.py --sites-csv websites.csv --batch-size 10 --delay-seconds 3

# Limit pages per site (useful for testing)
python sitemap_asset_checker.py --sites-csv websites.csv --page-limit 10

# Increase concurrency for faster checks
python sitemap_asset_checker.py --site https://example.com/ --concurrency 10
```

## Slack Alerts

Set `SLACK_WEBHOOK_URL` in `.env` file to receive alerts when broken assets are found.

## CSV File Format

The CSV file should have these columns:
- `website_url` (required) - Full URL including https://
- `sitemap_path` (optional) - Custom sitemap path (e.g., `/page-sitemap.xml`)

See `websites.example.csv` for a template.

## Performance Optimization

The script uses **smart asset caching** to dramatically improve performance:

- **Global assets** (Google Tag Manager, Analytics, jQuery CDN, etc.) appear on every page
- Instead of checking them 50+ times, they're **checked once and cached**
- Results in **90-95% faster execution** for typical websites

**Example:** For a site with 58 pages:
- Without caching: 1807 asset checks, 10 minutes
- With caching: ~150 unique assets, ~30-60 seconds ⚡

The summary shows cache efficiency:
```
[SUMMARY]
  Pages checked: 58
  Total asset references: 1807
  Unique assets checked: 147
  Cache hits: 1660 (91.9% cached)  ← 90%+ cache hit rate is normal!
  Broken assets found: 1
  Time elapsed: 0m 42s
```
