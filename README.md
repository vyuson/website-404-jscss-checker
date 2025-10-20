# Sitemap Asset Checker (Python)

This replicates your n8n flow:
- Manual trigger via CLI
- Set website URL
- Fetch sitemap (index or page)
- Parse to extract page URLs
- Limit pages
- Loop pages (batch size 1 by default)
- Fetch HTML
- Extract CSS/JS
- Normalize/dedupe/classify
- Limit assets
- HEAD/GET status checks with retries
- Wait between batches
- Filter non-200
- Slack alert via webhook

## Install
```bash
python -m venv .venv && source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env  # optional if you want Slack alerts
```

## Run
```bash
python sitemap_asset_checker.py --site https://christmaslighthanging.ca/ --page-limit 1 --asset-limit 3 --delay-seconds 2
```

Set `SLACK_WEBHOOK_URL` in `.env` if you want Slack alerts.
