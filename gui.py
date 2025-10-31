#!/usr/bin/env python3
"""
Tkinter GUI for Website 404 Asset Checker
"""

import asyncio
import csv
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
from typing import List, Optional, Tuple, Callable
from dataclasses import dataclass
import sys
import os

# Import from the main checker script
from sitemap_asset_checker import (
    Config, read_sites_from_csv, urlparse,
    httpx, gather_pages_from_sitemap, fetch_text,
    extract_assets_from_html, is_tracking_script, classify_asset,
    check_assets, chunked, head_or_get, DEFAULT_USER_AGENT
)

DEFAULT_CSV_FILE = "websites.csv"


@dataclass
class CheckResult:
    """Result for a single page check"""
    page_url: str
    broken_assets: List[Tuple[str, int, str]]  # (url, status_code, final_url)
    site_url: str


class ProgressCallback:
    """Callback handler for progress updates"""
    def __init__(self, update_func: Callable):
        self.update_func = update_func
        self.current_page = 0
        self.total_pages = 0
        self.current_site = 0
        self.total_sites = 0
        
    def update_progress(self, message: str, current: int = None, total: int = None):
        """Update progress with message and optional counts"""
        if current is not None and total is not None:
            self.update_func(message, current, total)
        else:
            self.update_func(message)


class AssetCheckerGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Website 404 Asset Checker")
        self.root.geometry("1000x700")
        
        # Handle window close
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        
        # Data storage
        self.check_results: List[CheckResult] = []
        self.is_running = False
        self.current_task = None
        
        # CSV file path
        self.csv_file = DEFAULT_CSV_FILE
        
        # Create notebook for tabs
        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # Create tabs
        self.create_checker_tab()
        self.create_csv_editor_tab()
        
        # Load CSV initially
        self.load_csv_to_editor()
        
    def create_checker_tab(self):
        """Create the main checker tab"""
        checker_frame = ttk.Frame(self.notebook)
        self.notebook.add(checker_frame, text="Asset Checker")
        
        # Top section: Controls
        control_frame = ttk.LabelFrame(checker_frame, text="Controls", padding=10)
        control_frame.pack(fill=tk.X, padx=5, pady=5)
        
        # CSV file selection
        file_frame = ttk.Frame(control_frame)
        file_frame.pack(fill=tk.X, pady=5)
        
        ttk.Label(file_frame, text="CSV File:").pack(side=tk.LEFT, padx=5)
        self.csv_path_var = tk.StringVar(value=self.csv_file)
        csv_entry = ttk.Entry(file_frame, textvariable=self.csv_path_var, width=40)
        csv_entry.pack(side=tk.LEFT, padx=5, fill=tk.X, expand=True)
        
        ttk.Button(file_frame, text="Browse", command=self.browse_csv_file).pack(side=tk.LEFT, padx=5)
        
        # Options frame
        options_frame = ttk.Frame(control_frame)
        options_frame.pack(fill=tk.X, pady=5)
        
        ttk.Label(options_frame, text="Page Limit:").grid(row=0, column=0, padx=5, sticky=tk.W)
        self.page_limit_var = tk.StringVar(value="0")
        ttk.Entry(options_frame, textvariable=self.page_limit_var, width=10).grid(row=0, column=1, padx=5, sticky=tk.W)
        
        ttk.Label(options_frame, text="Batch Size:").grid(row=0, column=2, padx=5, sticky=tk.W)
        self.batch_size_var = tk.StringVar(value="20")
        ttk.Entry(options_frame, textvariable=self.batch_size_var, width=10).grid(row=0, column=3, padx=5, sticky=tk.W)
        
        ttk.Label(options_frame, text="Delay (sec):").grid(row=0, column=4, padx=5, sticky=tk.W)
        self.delay_var = tk.StringVar(value="2.0")
        ttk.Entry(options_frame, textvariable=self.delay_var, width=10).grid(row=0, column=5, padx=5, sticky=tk.W)
        
        # Start/Stop button
        button_frame = ttk.Frame(control_frame)
        button_frame.pack(fill=tk.X, pady=5)
        
        self.start_button = ttk.Button(button_frame, text="Start Check", command=self.start_check)
        self.start_button.pack(side=tk.LEFT, padx=5)
        
        self.stop_button = ttk.Button(button_frame, text="Stop", command=self.stop_check, state=tk.DISABLED)
        self.stop_button.pack(side=tk.LEFT, padx=5)
        
        # Progress section
        progress_frame = ttk.LabelFrame(checker_frame, text="Progress", padding=10)
        progress_frame.pack(fill=tk.X, padx=5, pady=5)
        
        self.progress_var = tk.StringVar(value="Ready")
        ttk.Label(progress_frame, textvariable=self.progress_var).pack(anchor=tk.W)
        
        self.progress_bar = ttk.Progressbar(progress_frame, mode='determinate')
        self.progress_bar.pack(fill=tk.X, pady=5)
        
        # Results section
        results_frame = ttk.LabelFrame(checker_frame, text="Results - Pages with 404 Errors", padding=10)
        results_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # Treeview for results
        tree_frame = ttk.Frame(results_frame)
        tree_frame.pack(fill=tk.BOTH, expand=True)
        
        # Scrollbars
        tree_scroll_y = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL)
        tree_scroll_x = ttk.Scrollbar(tree_frame, orient=tk.HORIZONTAL)
        
        # Treeview
        columns = ('Site', 'Page URL', 'Broken Assets', 'Status Code')
        self.results_tree = ttk.Treeview(tree_frame, columns=columns, show='tree headings', 
                                        yscrollcommand=tree_scroll_y.set,
                                        xscrollcommand=tree_scroll_x.set)
        
        tree_scroll_y.config(command=self.results_tree.yview)
        tree_scroll_x.config(command=self.results_tree.xview)
        
        # Configure columns
        self.results_tree.heading('#0', text='')
        self.results_tree.column('#0', width=0, stretch=tk.NO)
        
        self.results_tree.heading('Site', text='Site')
        self.results_tree.column('Site', width=200, anchor=tk.W)
        
        self.results_tree.heading('Page URL', text='Page URL')
        self.results_tree.column('Page URL', width=400, anchor=tk.W)
        
        self.results_tree.heading('Broken Assets', text='Broken Assets')
        self.results_tree.column('Broken Assets', width=300, anchor=tk.W)
        
        self.results_tree.heading('Status Code', text='Status Code')
        self.results_tree.column('Status Code', width=100, anchor=tk.CENTER)
        
        # Pack treeview and scrollbars
        self.results_tree.grid(row=0, column=0, sticky='nsew')
        tree_scroll_y.grid(row=0, column=1, sticky='ns')
        tree_scroll_x.grid(row=1, column=0, sticky='ew')
        
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)
        
        # Summary label
        self.summary_var = tk.StringVar(value="No checks run yet")
        ttk.Label(results_frame, textvariable=self.summary_var).pack(anchor=tk.W, pady=5)
        
    def create_csv_editor_tab(self):
        """Create the CSV editor tab"""
        editor_frame = ttk.Frame(self.notebook)
        self.notebook.add(editor_frame, text="CSV Editor")
        
        # Top section: Controls
        control_frame = ttk.LabelFrame(editor_frame, text="Controls", padding=10)
        control_frame.pack(fill=tk.X, padx=5, pady=5)
        
        button_frame = ttk.Frame(control_frame)
        button_frame.pack(fill=tk.X, pady=5)
        
        ttk.Button(button_frame, text="Add Website", command=self.add_website).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="Delete Selected", command=self.delete_website).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="Save CSV", command=self.save_csv).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="Reload CSV", command=self.load_csv_to_editor).pack(side=tk.LEFT, padx=5)
        
        # CSV data table
        table_frame = ttk.LabelFrame(editor_frame, text="Websites", padding=10)
        table_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # Scrollbars
        table_scroll_y = ttk.Scrollbar(table_frame, orient=tk.VERTICAL)
        table_scroll_x = ttk.Scrollbar(table_frame, orient=tk.HORIZONTAL)
        
        # Treeview for CSV data
        csv_columns = ('Website URL', 'Sitemap Path')
        self.csv_tree = ttk.Treeview(table_frame, columns=csv_columns, show='headings',
                                     yscrollcommand=table_scroll_y.set,
                                     xscrollcommand=table_scroll_x.set)
        
        table_scroll_y.config(command=self.csv_tree.yview)
        table_scroll_x.config(command=self.csv_tree.xview)
        
        # Configure columns
        self.csv_tree.heading('Website URL', text='Website URL')
        self.csv_tree.column('Website URL', width=500, anchor=tk.W)
        
        self.csv_tree.heading('Sitemap Path', text='Sitemap Path')
        self.csv_tree.column('Sitemap Path', width=300, anchor=tk.W)
        
        # Pack treeview and scrollbars
        self.csv_tree.grid(row=0, column=0, sticky='nsew')
        table_scroll_y.grid(row=0, column=1, sticky='ns')
        table_scroll_x.grid(row=1, column=0, sticky='ew')
        
        table_frame.grid_rowconfigure(0, weight=1)
        table_frame.grid_columnconfigure(0, weight=1)
        
        # Status label
        self.csv_status_var = tk.StringVar(value=f"Loaded: {self.csv_file}")
        ttk.Label(editor_frame, textvariable=self.csv_status_var).pack(anchor=tk.W, padx=5, pady=5)
        
    def browse_csv_file(self):
        """Browse for CSV file"""
        from tkinter import filedialog
        filename = filedialog.askopenfilename(
            title="Select CSV File",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")]
        )
        if filename:
            self.csv_path_var.set(filename)
            self.csv_file = filename
            self.load_csv_to_editor()
    
    def load_csv_to_editor(self):
        """Load CSV file into the editor"""
        csv_file = self.csv_path_var.get() or self.csv_file
        
        # Clear existing items
        for item in self.csv_tree.get_children():
            self.csv_tree.delete(item)
        
        try:
            if not os.path.exists(csv_file):
                self.csv_status_var.set(f"File not found: {csv_file}")
                return
                
            with open(csv_file, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    url = row.get('website_url', '').strip()
                    sitemap = row.get('sitemap_path', '').strip() or ''
                    if url:
                        self.csv_tree.insert('', tk.END, values=(url, sitemap))
            
            self.csv_status_var.set(f"Loaded: {csv_file} ({len(self.csv_tree.get_children())} websites)")
            self.csv_file = csv_file
        except Exception as e:
            messagebox.showerror("Error", f"Failed to load CSV: {e}")
            self.csv_status_var.set(f"Error loading: {csv_file}")
    
    def add_website(self):
        """Add a new website to the CSV"""
        dialog = tk.Toplevel(self.root)
        dialog.title("Add Website")
        dialog.geometry("500x150")
        dialog.transient(self.root)
        dialog.grab_set()
        
        ttk.Label(dialog, text="Website URL:").pack(pady=5, padx=10, anchor=tk.W)
        url_entry = ttk.Entry(dialog, width=60)
        url_entry.pack(pady=5, padx=10, fill=tk.X)
        url_entry.focus()
        
        ttk.Label(dialog, text="Sitemap Path (optional):").pack(pady=5, padx=10, anchor=tk.W)
        sitemap_entry = ttk.Entry(dialog, width=60)
        sitemap_entry.pack(pady=5, padx=10, fill=tk.X)
        
        def save():
            url = url_entry.get().strip()
            sitemap = sitemap_entry.get().strip()
            
            if not url:
                messagebox.showwarning("Warning", "Website URL is required")
                return
            
            # Validate URL
            parsed = urlparse(url)
            if not parsed.scheme:
                messagebox.showwarning("Warning", "Please include scheme (e.g., https://) in URL")
                return
            
            # Add to treeview
            self.csv_tree.insert('', tk.END, values=(url, sitemap))
            dialog.destroy()
        
        button_frame = ttk.Frame(dialog)
        button_frame.pack(pady=10)
        ttk.Button(button_frame, text="Add", command=save).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="Cancel", command=dialog.destroy).pack(side=tk.LEFT, padx=5)
        
        # Bind Enter key
        url_entry.bind('<Return>', lambda e: save())
        sitemap_entry.bind('<Return>', lambda e: save())
    
    def delete_website(self):
        """Delete selected website from CSV"""
        selected = self.csv_tree.selection()
        if not selected:
            messagebox.showwarning("Warning", "Please select a website to delete")
            return
        
        if messagebox.askyesno("Confirm", "Delete selected website(s)?"):
            for item in selected:
                self.csv_tree.delete(item)
            self.csv_status_var.set(f"Deleted. Don't forget to save! ({len(self.csv_tree.get_children())} websites)")
    
    def save_csv(self):
        """Save CSV file"""
        csv_file = self.csv_path_var.get() or self.csv_file
        
        try:
            with open(csv_file, 'w', encoding='utf-8', newline='') as f:
                writer = csv.writer(f)
                writer.writerow(['website_url', 'sitemap_path'])
                for item in self.csv_tree.get_children():
                    values = self.csv_tree.item(item, 'values')
                    writer.writerow(values)
            
            self.csv_status_var.set(f"Saved: {csv_file} ({len(self.csv_tree.get_children())} websites)")
            messagebox.showinfo("Success", f"CSV file saved: {csv_file}")
            self.csv_file = csv_file
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save CSV: {e}")
    
    def update_progress(self, message: str, current: int = None, total: int = None):
        """Update progress bar and status"""
        self.progress_var.set(message)
        if current is not None and total is not None:
            self.progress_bar['maximum'] = total
            self.progress_bar['value'] = current
        self.root.update_idletasks()
    
    def clear_results(self):
        """Clear results tree"""
        for item in self.results_tree.get_children():
            self.results_tree.delete(item)
        self.check_results.clear()
        self.summary_var.set("No results")
    
    def add_result(self, result: CheckResult):
        """Add a result to the results tree"""
        if result.broken_assets:
            # Create a parent item for the page
            page_id = self.results_tree.insert('', tk.END, 
                                               text=f"Page: {len(self.check_results) + 1}",
                                               values=(result.site_url, result.page_url, 
                                                      f"{len(result.broken_assets)} broken asset(s)", ""))
            
            # Add child items for each broken asset
            for asset_url, status_code, final_url in result.broken_assets:
                asset_display = asset_url[:80] + "..." if len(asset_url) > 80 else asset_url
                self.results_tree.insert(page_id, tk.END, values=("", "", asset_display, str(status_code)))
            
            # Expand the parent
            self.results_tree.item(page_id, open=True)
            
            self.check_results.append(result)
            self.update_summary()
    
    def update_summary(self):
        """Update summary statistics"""
        total_pages = len(self.check_results)
        total_broken = sum(len(r.broken_assets) for r in self.check_results)
        unique_sites = len(set(r.site_url for r in self.check_results))
        
        self.summary_var.set(
            f"Summary: {total_pages} page(s) with errors across {unique_sites} site(s). "
            f"Total broken assets: {total_broken}"
        )
    
    def process_with_callbacks(self, sites: List[Tuple[str, Optional[str]]], 
                              progress_callback: ProgressCallback):
        """Process sites with progress callbacks"""
        self.clear_results()
        
        total_sites = len(sites)
        progress_callback.total_sites = total_sites
        
        for site_idx, (site_url, sitemap_path) in enumerate(sites, 1):
            if not self.is_running:
                break
                
            progress_callback.current_site = site_idx
            progress_callback.update_progress(
                f"Checking site {site_idx}/{total_sites}: {site_url}",
                site_idx - 1,
                total_sites
            )
            
            # Create config
            try:
                page_limit = int(self.page_limit_var.get() or "0")
                batch_size = int(self.batch_size_var.get() or "20")
                delay = float(self.delay_var.get() or "2.0")
            except ValueError:
                page_limit = 0
                batch_size = 20
                delay = 2.0
            
            cfg = Config(
                site=site_url,
                page_limit=page_limit,
                batch_size=batch_size,
                delay_seconds=delay,
                sitemap_path=sitemap_path
            )
            
            # Modified process function that collects results
            async def process_site(cfg, site_url):
                """Process a single site and collect results"""
                headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "*/*"}
                
                async with httpx.AsyncClient(headers=headers) as client:
                    all_pages = await gather_pages_from_sitemap(cfg, client)
                    if not all_pages:
                        return []
                    
                    if cfg.page_limit > 0:
                        all_pages = all_pages[:cfg.page_limit]
                    
                    progress_callback.total_pages = len(all_pages)
                    results = []
                    asset_cache = {}
                    
                    for page_idx, page_url in enumerate(all_pages, 1):
                        if not self.is_running:
                            break
                        
                        progress_callback.current_page = page_idx
                        progress_callback.update_progress(
                            f"Site {site_idx}/{total_sites}: Page {page_idx}/{len(all_pages)} - {page_url[:60]}...",
                            page_idx - 1,
                            len(all_pages)
                        )
                        
                        html, status, final = await fetch_text(client, page_url)
                        if not html:
                            continue
                        
                        css_urls, js_urls = extract_assets_from_html(html, final or page_url)
                        assets = list(sorted(set(css_urls) | set(js_urls)))
                        
                        classified = [(u, classify_asset(u)) for u in assets]
                        
                        layout_critical = []
                        for url, asset_type in classified:
                            if not is_tracking_script(url):
                                layout_critical.append((url, asset_type))
                        
                        if cfg.asset_limit > 0:
                            layout_critical = layout_critical[:cfg.asset_limit]
                        
                        assets_to_check = [u for (u, _) in layout_critical]
                        broken_for_page = []
                        
                        for batch in chunked(assets_to_check, cfg.batch_size):
                            if not self.is_running:
                                break
                            
                            assets_to_fetch = []
                            for asset_url in batch:
                                if asset_url in asset_cache:
                                    status_code, final_url = asset_cache[asset_url]
                                    if status_code != 200:
                                        broken_for_page.append((asset_url, status_code, final_url))
                                else:
                                    assets_to_fetch.append(asset_url)
                            
                            if assets_to_fetch:
                                batch_results = await check_assets(assets_to_fetch, cfg.concurrency, client)
                                for orig, status_code, final_url in batch_results:
                                    asset_cache[orig] = (status_code, final_url)
                                    if status_code != 200:
                                        broken_for_page.append((orig, status_code, final_url))
                                
                                await asyncio.sleep(cfg.delay_seconds)
                            
                            # Progress is updated per page, not per asset batch
                        
                        if broken_for_page:
                            result = CheckResult(page_url=page_url, broken_assets=broken_for_page, site_url=site_url)
                            results.append(result)
                            # Update GUI in main thread
                            self.root.after(0, lambda r=result: self.add_result(r))
                    
                    return results
            
            # Run async process
            try:
                site_results = asyncio.run(process_site(cfg, site_url))
            except Exception as e:
                self.root.after(0, lambda: messagebox.showerror("Error", f"Failed to check {site_url}: {e}"))
                continue
        
        # Done
        if self.is_running:
            self.root.after(0, lambda: self.update_progress("Check complete!", total_sites, total_sites))
            self.root.after(0, lambda: self.start_button.config(state=tk.NORMAL))
            self.root.after(0, lambda: self.stop_button.config(state=tk.DISABLED))
            self.is_running = False
    
    def start_check(self):
        """Start the checking process"""
        csv_file = self.csv_path_var.get() or self.csv_file
        
        if not os.path.exists(csv_file):
            messagebox.showerror("Error", f"CSV file not found: {csv_file}")
            return
        
        try:
            sites = read_sites_from_csv(csv_file)
            if not sites:
                messagebox.showwarning("Warning", "No websites found in CSV file")
                return
        except Exception as e:
            messagebox.showerror("Error", f"Failed to read CSV: {e}")
            return
        
        # Disable start button, enable stop button
        self.start_button.config(state=tk.DISABLED)
        self.stop_button.config(state=tk.NORMAL)
        self.is_running = True
        
        # Clear previous results
        self.clear_results()
        
        # Create progress callback
        progress_callback = ProgressCallback(self.update_progress)
        
        # Run in separate thread
        thread = threading.Thread(
            target=self.process_with_callbacks,
            args=(sites, progress_callback),
            daemon=True
        )
        thread.start()
    
    def stop_check(self):
        """Stop the checking process"""
        self.is_running = False
        self.update_progress("Stopping...")
        self.start_button.config(state=tk.NORMAL)
        self.stop_button.config(state=tk.DISABLED)
    
    def on_closing(self):
        """Handle window close event"""
        if self.is_running:
            if messagebox.askokcancel("Quit", "A check is in progress. Stop and quit?"):
                self.is_running = False
                self.root.destroy()
        else:
            self.root.destroy()


def main():
    """Main entry point"""
    root = tk.Tk()
    app = AssetCheckerGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()

