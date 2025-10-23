#!/usr/bin/env python3
"""
Sitemap CSS/JS asset checker (Python version of your n8n flow)

Flow:
1) Manual trigger via CLI.
2) Set website URL (--site) or CSV file (--sites-csv).
3) Fetch XML sitemap (handles both page sitemap and index sitemap).
4) Parse XML -> filter HTML pages (skip images, PDFs, etc.).
5) Extract page URLs.
6) Limit page count (--page-limit).
7) Loop over pages (batch size 20 by default).
8) Fetch HTML of each page.
9) Extract CSS/JS links with CSS selectors.
10) Normalize/deduplicate/classify assets.
11) Limit asset count (--asset-limit).
12) Filter out tracking/analytics scripts (GTM, GA, etc.) - they don't affect layout.
13) Check HTTP status of layout-critical assets (HEAD with GET fallback).
    - OPTIMIZED: Caches results per domain to avoid re-checking global assets
14) Wait between batches (--delay-seconds) to avoid overloading servers.
15) Filter to non-200s (e.g., 404).
16) Send Slack alert if broken assets found (via webhook).

Usage:
  # Check a single site (default: unlimited pages/assets, batch_size=20):
  python sitemap_asset_checker.py --site https://christmaslighthanging.ca/
  
  # Check multiple sites from CSV file:
  python sitemap_asset_checker.py --sites-csv websites.csv
  
  # For testing, limit to first few pages:
  python sitemap_asset_checker.py --site https://christmaslighthanging.ca/ --page-limit 5
  
  # Adjust rate limiting (lower batch-size or increase delay if getting rate-limited):
  python sitemap_asset_checker.py --sites-csv websites.csv --batch-size 10 --delay-seconds 3
  
CSV Format (websites.csv):
  website_url,sitemap_path
  https://example.com/,
  https://anothersite.com/,/page-sitemap.xml

Env:
  SLACK_WEBHOOK_URL=... (optional; if set, alerts go to Slack)

Install:
  pip install -r requirements.txt
"""

from __future__ import annotations
import asyncio
import csv
import json
import os
import sys
import time
import traceback
from dataclasses import dataclass
from typing import Iterable, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
import xml.etree.ElementTree as ET
import argparse

DEFAULT_USER_AGENT = "Mozilla/5.0 (compatible; AssetChecker/1.0; +https://example.com/bot)"
TIMEOUT = 20.0  # seconds
RETRIES = 2
RETRY_STATUSES = {429, 500, 502, 503, 504}

@dataclass
class Config:
    site: str
    page_limit: int = 0  # 0 = unlimited
    asset_limit: int = 0  # 0 = unlimited
    delay_seconds: float = 2.0
    concurrency: int = 5
    batch_size: int = 20  # Process 20 assets per batch (good balance of speed and being respectful)
    sitemap_path: Optional[str] = None  # if you want to override (e.g., /page-sitemap.xml)
    send_all_failures_one_message: bool = True  # single Slack message per page

def is_probably_sitemap(url: str) -> bool:
    return url.endswith(".xml") and "sitemap" in url

def is_html_page(url: str) -> bool:
    """Filter out non-HTML resources like images, PDFs, etc."""
    path = urlparse(url).path.lower()
    # Skip common non-HTML extensions
    skip_extensions = (
        '.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.ico',  # images
        '.pdf', '.zip', '.tar', '.gz',  # documents/archives
        '.mp4', '.mov', '.avi', '.webm',  # videos
        '.mp3', '.wav', '.ogg',  # audio
        '.xml', '.txt', '.json',  # data files
        '.css', '.js',  # already assets, not pages
    )
    return not path.endswith(skip_extensions)

def to_sitemap_url(base_url: str, explicit_path: Optional[str]) -> str:
    if explicit_path:
        return urljoin(base_url, explicit_path)
    # Try common locations
    for candidate in ("/sitemap.xml", "/page-sitemap.xml"):
        test = urljoin(base_url, candidate)
        # We can't HEAD synchronously; just return the first; we'll handle 404 later.
        return test

async def fetch_text(client: httpx.AsyncClient, url: str) -> Tuple[Optional[str], Optional[int], Optional[str]]:
    """
    Return (text, status, final_url) or (None, status, final_url on error) if HTTP error.
    """
    for attempt in range(RETRIES + 1):
        try:
            r = await client.get(url, timeout=TIMEOUT, follow_redirects=True)
            if r.status_code in RETRY_STATUSES and attempt < RETRIES:
                await asyncio.sleep(1.0 * (attempt + 1))
                continue
            if r.status_code >= 400:
                return None, r.status_code, str(r.url)
            return r.text, r.status_code, str(r.url)
        except httpx.HTTPError:
            if attempt < RETRIES:
                await asyncio.sleep(1.0 * (attempt + 1))
                continue
            return None, None, None

async def head_or_get(client: httpx.AsyncClient, url: str) -> Tuple[int, str]:
    """
    HEAD an asset; fallback to GET if HEAD not allowed or returns 405/403.
    Returns (status_code, final_url).
    """
    for attempt in range(RETRIES + 1):
        try:
            r = await client.request("HEAD", url, timeout=TIMEOUT, follow_redirects=True)
            status = r.status_code
            final_url = str(r.url)
            if status in {405, 403}:
                r = await client.request("GET", url, timeout=TIMEOUT, follow_redirects=True)
                status = r.status_code
                final_url = str(r.url)
            if status in RETRY_STATUSES and attempt < RETRIES:
                await asyncio.sleep(1.0 * (attempt + 1))
                continue
            return status, final_url
        except httpx.HTTPError:
            if attempt < RETRIES:
                await asyncio.sleep(1.0 * (attempt + 1))
                continue
            return 0, url

def parse_sitemap(xml_text: str) -> Tuple[List[str], List[str]]:
    """
    Returns (page_urls, index_urls)
    - If it's a sitemap index, page URLs may be empty but index_urls will have child sitemaps.
    - If it's a urlset, page_urls will contain URLs.
    """
    page_urls: List[str] = []
    index_urls: List[str] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return page_urls, index_urls

    # Namespaces in sitemaps are common; ignore namespace by stripping.
    def strip_ns(tag: str) -> str:
        return tag.split("}", 1)[1] if "}" in tag else tag

    tag = strip_ns(root.tag)
    if tag == "sitemapindex":
        for sm in root.findall(".//"):
            if strip_ns(sm.tag) == "loc" and sm.text:
                index_urls.append(sm.text.strip())
    elif tag == "urlset":
        for u in root.findall(".//"):
            if strip_ns(u.tag) == "loc" and u.text:
                page_urls.append(u.text.strip())
    return page_urls, index_urls

def extract_assets_from_html(html: str, base_url: str) -> Tuple[Set[str], Set[str]]:
    """
    Returns (css_urls, js_urls) normalized and absolute.
    """
    soup = BeautifulSoup(html, "lxml")
    css: Set[str] = set()
    js: Set[str] = set()

    # <link rel="stylesheet" href="...">
    for link in soup.select('link[rel="stylesheet"][href]'):
        href = link.get("href")
        if href:
            css.add(urljoin(base_url, href))

    # <script src="...">
    for script in soup.select("script[src]"):
        src = script.get("src")
        if src:
            js.add(urljoin(base_url, src))

    # Optional: basic @import inside <style> tags (simple heuristic)
    for style in soup.find_all("style"):
        txt = style.get_text() or ""
        # naive pattern for url('...') inside @import
        for part in txt.split("url(")[1:]:
            url_part = part.split(")", 1)[0].strip(" '\"")
            if url_part.endswith(".css"):
                css.add(urljoin(base_url, url_part))

    return css, js

def is_tracking_script(url: str) -> bool:
    """
    Identify tracking/analytics scripts that don't affect layout.
    These are safe to ignore as they don't impact visual appearance.
    """
    tracking_domains = (
        'googletagmanager.com',
        'google-analytics.com',
        'googleadservices.com',
        'doubleclick.net',
        'facebook.net',
        'facebook.com/tr',
        'connect.facebook.net',
        'analytics.tiktok.com',
        'bat.bing.com',
        'analytics.twitter.com',
        'static.hotjar.com',
        'script.hotjar.com',
        'clarity.ms',
        'segment.com',
        'mixpanel.com',
        'amplitude.com',
        'fullstory.com',
    )
    url_lower = url.lower()
    return any(domain in url_lower for domain in tracking_domains)

def classify_asset(url: str) -> str:
    path = urlparse(url).path.lower()
    if path.endswith(".css"):
        return "css"
    if path.endswith(".js"):
        return "js"
    # fallback: infer from query or path segments (lightweight)
    if ".css" in path:
        return "css?"
    if ".js" in path:
        return "js?"
    return "other"

async def check_assets(assets: List[str], concurrency: int, client: httpx.AsyncClient) -> List[Tuple[str, int, str]]:
    sem = asyncio.Semaphore(concurrency)
    results: List[Tuple[str, int, str]] = []

    async def worker(url: str):
        async with sem:
            status, final_url = await head_or_get(client, url)
            results.append((url, status, final_url))

    await asyncio.gather(*(worker(u) for u in assets))
    return results

def chunked(iterable: Iterable, n: int) -> Iterable[List]:
    it = iter(iterable)
    while True:
        chunk = list()
        try:
            for _ in range(n):
                chunk.append(next(it))
        except StopIteration:
            if chunk:
                yield chunk
            break
        yield chunk

async def send_slack_alert(webhook: str, text: str) -> None:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        await client.post(webhook, json={"text": text})

async def gather_pages_from_sitemap(cfg: Config, client: httpx.AsyncClient) -> List[str]:
    sitemap_url = to_sitemap_url(cfg.site, cfg.sitemap_path)
    xml_text, status, final_url = await fetch_text(client, sitemap_url)
    if not xml_text:
        print(f"[WARN] Failed to fetch sitemap: {sitemap_url} (status={status})", file=sys.stderr)
        return []

    pages, index_urls = parse_sitemap(xml_text)
    if not pages and index_urls:
        # handle index: fetch each child sitemap and collect pages
        all_pages: List[str] = []
        for sm in index_urls:
            xml, s, fu = await fetch_text(client, sm)
            if not xml:
                continue
            p, _ = parse_sitemap(xml)
            all_pages.extend(p)
        # Filter out non-HTML pages (images, PDFs, etc.)
        filtered = [url for url in all_pages if is_html_page(url)]
        print(f"[INFO] Filtered {len(all_pages)} URLs -> {len(filtered)} HTML pages (skipped {len(all_pages) - len(filtered)} non-HTML resources)")
        return filtered
    # Filter out non-HTML pages (images, PDFs, etc.)
    filtered = [url for url in pages if is_html_page(url)]
    print(f"[INFO] Filtered {len(pages)} URLs -> {len(filtered)} HTML pages (skipped {len(pages) - len(filtered)} non-HTML resources)")
    return filtered

async def process(cfg: Config) -> int:
    start_time = time.time()
    headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "*/*"}
    async with httpx.AsyncClient(headers=headers) as client:
        all_pages = await gather_pages_from_sitemap(cfg, client)
        if not all_pages:
            print("[ERROR] No pages found from sitemap.")
            return 2

        if cfg.page_limit > 0:
            all_pages = all_pages[: cfg.page_limit]

        print(f"[INFO] Asset caching enabled - global assets checked only once per domain")
        print(f"[INFO] Skipping tracking/analytics scripts (GTM, GA, etc.) - only checking layout-critical assets")
        
        broken_total = 0
        total_assets_checked = 0
        total_assets_skipped = 0
        
        # Asset cache: URL -> (status_code, final_url)
        # Prevents duplicate checks of global assets (Google Tag Manager, Analytics, etc.)
        asset_cache: dict[str, Tuple[int, str]] = {}
        unique_assets_checked = 0
        cached_hits = 0

        for page_url in all_pages:
            print(f"\n[PAGE] {page_url}")
            html, status, final = await fetch_text(client, page_url)
            if not html:
                print(f"  [WARN] Failed to fetch page (status={status}) -> {final}")
                continue

            css_urls, js_urls = extract_assets_from_html(html, final or page_url)
            assets = list(sorted(set(css_urls) | set(js_urls)))

            # Classify + normalize/dedupe already done
            classified = [(u, classify_asset(u)) for u in assets]

            # Filter out tracking/analytics scripts (don't affect layout)
            layout_critical = []
            for url, asset_type in classified:
                if is_tracking_script(url):
                    total_assets_skipped += 1
                    print(f"  [SKIP-TRACKING] {url}")
                else:
                    layout_critical.append((url, asset_type))
            
            if cfg.asset_limit > 0:
                layout_critical = layout_critical[: cfg.asset_limit]
            assets_to_check = [u for (u, _) in layout_critical]

            broken_for_page: List[Tuple[str, int, str]] = []

            # Process in batches of batch_size to mimic SplitInBatches
            for batch in chunked(assets_to_check, cfg.batch_size):
                # Separate cached vs new assets
                assets_to_fetch = []
                for asset_url in batch:
                    if asset_url in asset_cache:
                        # Use cached result
                        cached_hits += 1
                        status_code, final_url = asset_cache[asset_url]
                        if status_code != 200:
                            broken_for_page.append((asset_url, status_code, final_url))
                            print(f"  [BROKEN-CACHED] {status_code} {asset_url}")
                        else:
                            print(f"  [OK-CACHED] {status_code} {asset_url}")
                    else:
                        assets_to_fetch.append(asset_url)
                
                # Only fetch assets not in cache
                if assets_to_fetch:
                    results = await check_assets(assets_to_fetch, cfg.concurrency, client)
                    unique_assets_checked += len(results)
                    total_assets_checked += len(results)
                    
                    for orig, status_code, final_url in results:
                        # Cache the result
                        asset_cache[orig] = (status_code, final_url)
                        
                        if status_code != 200:
                            broken_for_page.append((orig, status_code, final_url))
                            print(f"  [BROKEN] {status_code} {orig} -> {final_url}")
                        else:
                            print(f"  [OK] {status_code} {orig}")
                    
                    # Wait between batches (only when we actually fetched new assets)
                    await asyncio.sleep(cfg.delay_seconds)
                else:
                    # All assets were cached, just count them
                    total_assets_checked += len(batch)

            broken_total += len(broken_for_page)

            if broken_for_page:
                # Slack alert formatting
                lines = [
                    f":rotating_light: Broken assets detected for *{cfg.site}*",
                    f"Page: {page_url}",
                    "Issues:"
                ]
                for (orig, status_code, final_url) in broken_for_page:
                    lines.append(f"• `{status_code}` {orig} -> {final_url}")
                text = "\n".join(lines)

                webhook = os.getenv("SLACK_WEBHOOK_URL", "").strip()
                if webhook:
                    try:
                        await send_slack_alert(webhook, text)
                        print("  [SLACK] Alert sent.")
                    except Exception as e:
                        print(f"  [SLACK] Failed to send alert: {e}")
                else:
                    print("  [SLACK] Skipped (no SLACK_WEBHOOK_URL set).")

        elapsed_time = time.time() - start_time
        minutes = int(elapsed_time // 60)
        seconds = int(elapsed_time % 60)
        
        cache_efficiency = (cached_hits / total_assets_checked * 100) if total_assets_checked > 0 else 0
        
        print(f"\n{'='*60}")
        print(f"[SUMMARY]")
        print(f"  Pages checked: {len(all_pages)}")
        print(f"  Tracking scripts skipped: {total_assets_skipped} (GTM, GA, etc.)")
        print(f"  Layout-critical assets: {total_assets_checked}")
        print(f"  Unique assets checked: {unique_assets_checked}")
        print(f"  Cache hits: {cached_hits} ({cache_efficiency:.1f}% cached)")
        print(f"  Broken assets found: {broken_total}")
        print(f"  Time elapsed: {minutes}m {seconds}s ({elapsed_time:.2f}s)")
        print(f"{'='*60}")
        return 0 if broken_total == 0 else 1

def read_sites_from_csv(csv_path: str) -> List[Tuple[str, Optional[str]]]:
    """Read websites from CSV file. Returns list of (url, sitemap_path) tuples."""
    sites = []
    try:
        with open(csv_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                url = row.get('website_url', '').strip()
                sitemap = row.get('sitemap_path', '').strip() or None
                if url:
                    sites.append((url, sitemap))
        print(f"[INFO] Loaded {len(sites)} websites from {csv_path}")
        return sites
    except FileNotFoundError:
        print(f"[ERROR] CSV file not found: {csv_path}", file=sys.stderr)
        sys.exit(2)
    except Exception as e:
        print(f"[ERROR] Failed to read CSV: {e}", file=sys.stderr)
        traceback.print_exc()
        sys.exit(2)

def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Check CSS/JS assets from a site's sitemap pages.")
    p.add_argument("--site", required=False, help="Base site URL (e.g., https://example.com/)")
    p.add_argument("--sites-csv", type=str, help="Path to CSV file with multiple sites (columns: website_url, sitemap_path)")
    p.add_argument("--page-limit", type=int, default=0, help="Limit number of pages to process (0 = unlimited)")
    p.add_argument("--asset-limit", type=int, default=0, help="Limit number of assets per page (0 = unlimited)")
    p.add_argument("--delay-seconds", type=float, default=2.0, help="Delay between asset batches (seconds)")
    p.add_argument("--concurrency", type=int, default=5, help="Concurrent asset checks within a batch")
    p.add_argument("--batch-size", type=int, default=20, help="Asset batch size - checks this many assets before delay")
    p.add_argument("--sitemap-path", type=str, default=None, help="Override sitemap path (e.g., /page-sitemap.xml)")
    args = p.parse_args(argv)
    return args

def main():
    args = parse_args()
    
    # Determine if single site or multiple from CSV
    if args.sites_csv:
        # Multi-site mode
        sites = read_sites_from_csv(args.sites_csv)
        if not sites:
            print("[ERROR] No valid sites found in CSV file", file=sys.stderr)
            sys.exit(2)
        
        print(f"\n[INFO] Starting check for {len(sites)} websites...\n")
        
        overall_start = time.time()
        all_results = []
        
        for idx, (site_url, sitemap_path) in enumerate(sites, 1):
            print(f"\n{'='*70}")
            print(f"[SITE {idx}/{len(sites)}] {site_url}")
            print(f"{'='*70}")
            
            # Use sitemap_path from CSV if provided, otherwise use CLI arg
            final_sitemap_path = sitemap_path or args.sitemap_path
            
            cfg = Config(
                site=site_url,
                page_limit=args.page_limit,
                asset_limit=args.asset_limit,
                delay_seconds=args.delay_seconds,
                concurrency=args.concurrency,
                batch_size=args.batch_size,
                sitemap_path=final_sitemap_path,
            )
            
            # Validate URL
            if not urlparse(cfg.site).scheme:
                print(f"[ERROR] Invalid URL (missing scheme): {site_url}", file=sys.stderr)
                all_results.append((site_url, 2))
                continue
            
            try:
                exit_code = asyncio.run(process(cfg))
                all_results.append((site_url, exit_code))
            except KeyboardInterrupt:
                print("\n[INFO] Interrupted by user.")
                sys.exit(130)
            except Exception as e:
                print(f"[ERROR] Failed to process {site_url}: {e}")
                all_results.append((site_url, 2))
                traceback.print_exc()
        
        # Final summary for all sites
        overall_time = time.time() - overall_start
        minutes = int(overall_time // 60)
        seconds = int(overall_time % 60)
        
        print(f"\n{'='*70}")
        print(f"[OVERALL SUMMARY - ALL SITES]")
        print(f"  Total websites checked: {len(sites)}")
        print(f"  ✓ Clean (no broken assets): {sum(1 for _, code in all_results if code == 0)}")
        print(f"  ⚠ With broken assets: {sum(1 for _, code in all_results if code == 1)}")
        print(f"  ✗ Failed to check: {sum(1 for _, code in all_results if code == 2)}")
        print(f"  Total time: {minutes}m {seconds}s ({overall_time:.2f}s)")
        print(f"{'='*70}")
        
        # List sites with issues
        broken_sites = [(url, code) for url, code in all_results if code != 0]
        if broken_sites:
            print(f"\n[SITES WITH ISSUES]")
            for url, code in broken_sites:
                status = "Failed to check" if code == 2 else "Has broken assets"
                print(f"  • {url} - {status}")
        
        sys.exit(0 if all(code == 0 for _, code in all_results) else 1)
    
    else:
        # Single site mode (existing behavior)
        if not args.site:
            print("[ERROR] Either --site or --sites-csv is required", file=sys.stderr)
            sys.exit(2)
        
        cfg = Config(
            site=args.site,
            page_limit=args.page_limit,
            asset_limit=args.asset_limit,
            delay_seconds=args.delay_seconds,
            concurrency=args.concurrency,
            batch_size=args.batch_size,
            sitemap_path=args.sitemap_path,
        )
        
        # Normalize site to ensure it has scheme
        if not urlparse(cfg.site).scheme:
            print("[ERROR] Please include scheme (e.g., https://) in --site", file=sys.stderr)
            sys.exit(2)
        
        try:
            exit_code = asyncio.run(process(cfg))
            sys.exit(exit_code)
        except KeyboardInterrupt:
            print("\n[INFO] Interrupted by user.")
            sys.exit(130)
        except Exception:
            traceback.print_exc()
            sys.exit(2)

if __name__ == "__main__":
    main()
