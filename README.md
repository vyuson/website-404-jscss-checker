# Sitemap Asset Checker (Python)

Check CSS and JS assets across your websites for 404 errors and broken links.

## Features
- ✅ Checks ALL pages from sitemap (auto-filters out images, PDFs, etc.)
- ✅ **Focuses on layout-critical assets** - Skips tracking/analytics (GTM, GA, Facebook Pixel, etc.)
- ✅ Checks CSS and functional JavaScript that affect website appearance
- ✅ **Smart asset caching** - Global assets checked only once per domain
- ✅ **CSV support** - Check multiple websites at once
- ✅ Fast batch processing (20 assets per batch by default)
- ✅ Respectful rate limiting with configurable delays
- ✅ HEAD/GET requests with automatic retries
- ✅ Optional Slack alerts for broken assets
- ✅ Detailed timing and summary reports with cache efficiency metrics
- ✅ **GUI Application** - User-friendly tkinter interface with progress tracking and CSV editor

## Install
```bash
python -m venv .venv && source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp env.example .env  # optional if you want Slack alerts
```

## Usage

### GUI Application (Recommended)

Launch the graphical interface:

```bash
python gui.py
```

The GUI provides:
- **Asset Checker Tab**: Run checks with real-time progress bar and view pages with 404 errors
- **CSV Editor Tab**: View, add, and delete websites from your CSV file

Features:
- Visual progress tracking during checks
- Expandable tree view showing pages with broken assets
- Built-in CSV editor for managing websites
- Works on Windows and macOS

### Command Line Interface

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

## What Gets Checked vs Skipped

### ✅ **Checked (Layout-Critical Assets):**
- CSS files (stylesheets)
- JavaScript files (functionality, sliders, forms, etc.)
- Theme assets
- Plugin assets
- Custom scripts

### ⏭️ **Skipped (Tracking/Analytics - Don't Affect Layout):**
- Google Tag Manager
- Google Analytics
- Facebook Pixel
- TikTok Analytics
- Hotjar
- Microsoft Clarity
- Other tracking scripts

**Why skip tracking scripts?** 
- They don't affect website appearance or layout
- Network timeouts on tracking scripts are common (bot detection)
- Broken tracking doesn't break your site visually
- Focus on what actually impacts user experience

## Performance Optimization

The script uses **smart asset caching** to dramatically improve performance:

- **Global assets** (jQuery CDN, common libraries, etc.) appear on every page
- Instead of checking them 50+ times, they're **checked once and cached**
- **Tracking scripts are skipped entirely** - even faster!
- Results in **90-95% faster execution** for typical websites

**Example:** For a site with 58 pages:
- Without optimization: 1807 asset checks, 10 minutes
- With caching + filtering: ~100 unique layout assets, ~20-30 seconds ⚡

The summary shows what was done:
```
[SUMMARY]
  Pages checked: 58
  Tracking scripts skipped: 116 (GTM, GA, etc.)
  Layout-critical assets: 147
  Unique assets checked: 98
  Cache hits: 49 (33.3% cached)
  Broken assets found: 2
  Time elapsed: 0m 28s
```
