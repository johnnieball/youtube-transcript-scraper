#!/usr/bin/env python3
"""
YouTube Transcript Scraper
Expands playlists and fetches transcripts using Playwright for metadata extraction.
"""

import sys
import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api.proxies import GenericProxyConfig
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / '.env')


def _urls_path():
    """Path to the URL list. Overridable via the URLS_FILE env var so the
    web UI (app.py) can use a per-session temp file instead of urls.txt."""
    override = os.environ.get('URLS_FILE')
    return Path(override) if override else BASE_DIR / 'urls.txt'


def build_dataimpulse_url():
    """Build a DataImpulse proxy URL from separate env vars, if all present."""
    login = os.environ.get('DATAIMPULSE_LOGIN')
    password = os.environ.get('DATAIMPULSE_PASSWORD')
    host = os.environ.get('DATAIMPULSE_HOST')
    port = os.environ.get('DATAIMPULSE_PORT')
    if not (login and password and host and port):
        return None
    country = os.environ.get('DATAIMPULSE_COUNTRY', '').strip().lower()
    user = f"{login}__cr.{country}" if country else login
    return f"http://{user}:{password}@{host}:{port}"


def format_elapsed_time(start_time):
    """Format elapsed time as a human-readable string."""
    elapsed = time.perf_counter() - start_time
    mins = int(elapsed // 60)
    secs = int(elapsed % 60)
    if mins > 0:
        return f"{mins}m {secs}s"
    else:
        return f"{secs}s"


def sanitize_filename(filename, max_length=50):
    """Sanitize filename for filesystem safety."""
    # Remove invalid characters
    filename = re.sub(r'[<>:"/\\|?*]', '', filename)
    # Replace spaces with underscores
    filename = re.sub(r'\s+', '_', filename)
    # Truncate if too long
    if len(filename) > max_length:
        filename = filename[:max_length]
    return filename


def extract_video_id(url):
    """Extract video ID from YouTube URL (watch, youtu.be, or embed)."""
    parsed = urlparse(url)
    if parsed.hostname in ['www.youtube.com', 'youtube.com', 'm.youtube.com']:
        if parsed.path == '/watch':
            return parse_qs(parsed.query).get('v', [None])[0]
        if parsed.path.startswith('/embed/'):
            return parsed.path.split('/embed/', 1)[1].split('/')[0] or None
        if parsed.path.startswith('/shorts/'):
            return parsed.path.split('/shorts/', 1)[1].split('/')[0] or None
    elif parsed.hostname == 'youtu.be':
        return parsed.path.lstrip('/').split('/')[0] or None
    return None


def kebab_filename(title, max_length=100):
    """Convert a title to a clean kebab-case filename (no extension)."""
    s = title.lower()
    s = re.sub(r"[‘’']", '', s)  # strip apostrophes (incl. curly)
    s = re.sub(r'[^a-z0-9]+', '-', s)
    s = s.strip('-')
    if len(s) > max_length:
        s = s[:max_length].rstrip('-')
    return s or 'untitled'


_PERMANENT_TRANSCRIPT_ERRORS = (
    'subtitles are disabled',
    'transcriptsdisabled',
    'transcripts disabled',
    'no transcript available in any language',
    'video is unavailable',
    'video is private',
    'this video is no longer available',
)


def is_permanent_transcript_error(err_str):
    """True if the error indicates retrying won't help."""
    s = err_str.lower()
    return any(p in s for p in _PERMANENT_TRANSCRIPT_ERRORS)


def fetch_one_transcript(video_id, proxy_config):
    """Get transcript text for a video.

    Prefers manual English, then auto-generated English, then any translatable
    transcript translated to English. Raises if no usable transcript exists.
    """
    api = YouTubeTranscriptApi(proxy_config=proxy_config)
    transcript_list = api.list(video_id)
    # 1) Manual English
    try:
        t = transcript_list.find_transcript(['en'])
        return '\n'.join(s.text for s in t.fetch())
    except Exception:
        pass
    # 2) Auto-generated English
    try:
        t = transcript_list.find_generated_transcript(['en'])
        return '\n'.join(s.text for s in t.fetch())
    except Exception:
        pass
    # 3) Translate a translatable transcript into English
    for t in transcript_list:
        if t.is_translatable:
            try:
                translated = t.translate('en')
                return '\n'.join(s.text for s in translated.fetch())
            except Exception:
                continue
    raise Exception('No transcript available in any language')


def fetch_with_retries(video_id, proxy_config, max_retries=3, backoff_base=3):
    """Fetch a transcript with retries on transient errors.

    Returns (text|None, status, error_str|None) where
    status is 'ok', 'permanent_fail', or 'transient_fail'.
    """
    last_err = None
    for attempt in range(max_retries + 1):
        try:
            text = fetch_one_transcript(video_id, proxy_config)
            return text, 'ok', None
        except Exception as e:
            last_err = e
            err_str = str(e)
            if is_permanent_transcript_error(err_str):
                return None, 'permanent_fail', err_str
            if attempt < max_retries:
                wait = backoff_base * (2 ** attempt)
                print(f"     ⏳ Transient error, retrying in {wait}s "
                      f"(attempt {attempt + 2}/{max_retries + 1})")
                time.sleep(wait)
    return None, 'transient_fail', str(last_err)


def parse_date_filter(date_filter):
    """Parse date filter string into from_date and to_date in YYYYMMDD format.
    
    Args:
        date_filter (str): Date filter in format:
            - 'YYYY-MM-DD' (videos from this date onwards)
            - 'YYYY-MM-DD:YYYY-MM-DD' (date range from:to)
    
    Returns:
        tuple: (from_date_str, to_date_str) in YYYYMMDD format, or (None, None) if invalid
    """
    if not date_filter:
        return None, None
    
    try:
        if ':' in date_filter:
            # Date range: FROM:TO
            from_date, to_date = date_filter.split(':', 1)
            from_datetime = datetime.strptime(from_date, '%Y-%m-%d')
            to_datetime = datetime.strptime(to_date, '%Y-%m-%d')
            return from_datetime.strftime('%Y%m%d'), to_datetime.strftime('%Y%m%d')
        else:
            # Single date: FROM this date onwards
            from_datetime = datetime.strptime(date_filter, '%Y-%m-%d')
            return from_datetime.strftime('%Y%m%d'), None
    except ValueError:
        return None, None


def parse_relative_date(relative_text, reference_date=None):
    """Convert relative date text like '1 day ago' to YYYYMMDD.

    Handles: minute(s), hour(s), day(s), week(s), month(s) (~30d), year(s) (~365d).
    Returns None when unknown.
    """
    if reference_date is None:
        reference_date = datetime.now()

    if not relative_text:
        return None

    text = relative_text.lower().strip()
    try:
        if 'minute' in text or 'hour' in text:
            return reference_date.strftime('%Y%m%d')
        
        if 'day' in text:
            m = re.search(r'(\d+)\s*day', text)
            days = int(m.group(1)) if m else 0
            return (reference_date - timedelta(days=days)).strftime('%Y%m%d')
        
        if 'week' in text:
            m = re.search(r'(\d+)\s*week', text)
            weeks = int(m.group(1)) if m else 0
            return (reference_date - timedelta(weeks=weeks)).strftime('%Y%m%d')
        
        if 'month' in text:
            m = re.search(r'(\d+)\s*month', text)
            months = int(m.group(1)) if m else 0
            return (reference_date - timedelta(days=months * 30)).strftime('%Y%m%d')
        
        if 'year' in text:
            m = re.search(r'(\d+)\s*year', text)
            years = int(m.group(1)) if m else 0
            return (reference_date - timedelta(days=years * 365)).strftime('%Y%m%d')
    except Exception:
        pass
    
    return None


def normalize_watch_url(href):
    """Normalize a YouTube href to canonical watch URL.

    - Accepts values like '/watch?v=ID&list=...&pp=...'
    - Returns 'https://www.youtube.com/watch?v=ID' when possible
    """
    if not href:
        return ''
    
    try:
        if href.startswith('/watch') or href.startswith('watch'):
            parsed = urlparse(href if href.startswith('http') else f'https://www.youtube.com{href}')
            vid = parse_qs(parsed.query).get('v', [None])[0]
            if vid:
                return f"https://www.youtube.com/watch?v={vid}"
        
        # Shorts or other paths - just prefix domain
        if href.startswith('/'):
            return f"https://www.youtube.com{href}"
        
        return href
    except Exception:
        if href.startswith('/'):
            return f"https://www.youtube.com{href}"
        return href


def read_urls_file():
    """Read and parse urls.txt file."""
    urls_file = _urls_path()
    if not urls_file.exists():
        print("Error: urls.txt not found. Please create it and add your URLs.")
        sys.exit(1)

    with open(urls_file, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    return lines


def write_urls_file(lines):
    """Write lines back to urls.txt file."""
    with open(_urls_path(), 'w', encoding='utf-8') as f:
        f.writelines(lines)


def remove_url_from_file(url_to_remove):
    """Remove a successfully scraped URL from urls.txt.
    
    Args:
        url_to_remove (str): The URL to remove from the file.
    """
    lines = read_urls_file()
    new_lines = []
    removed = False
    
    for line in lines:
        # Check if this line contains the URL to remove
        if not removed and url_to_remove in line:
            # strict check: either exact line match or follows " | URL" format
            stripped = line.strip()
            if stripped == url_to_remove or stripped.endswith(f" | {url_to_remove}"):
                removed = True
                continue  # Skip this line
        new_lines.append(line)
    
    if removed:
        write_urls_file(new_lines)


def expand_playlists(date_filter=None):
    """Expand playlist and channel URLs using Playwright to scrape YouTube directly.
    
    Args:
        date_filter (str, optional): Date filter in format:
            - 'YYYY-MM-DD' (videos from this date onwards)
            - 'YYYY-MM-DD:YYYY-MM-DD' (date range from:to)
    """
    # Lazy import to avoid requiring playwright unless used
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        print("❌ Playwright not installed. Install with:")
        print("   pip install playwright")
        print("   python -m playwright install chromium")
        sys.exit(1)

    start_time = time.perf_counter()
    print(f"⏱️ Starting playlist/channel expansion at {datetime.now().strftime('%H:%M:%S')}")

    # Parse date filter
    from_date_str, to_date_str = parse_date_filter(date_filter)
    if date_filter and from_date_str is None:
        print(f"❌ Invalid date format: {date_filter}")
        print("Use formats: YYYY-MM-DD or YYYY-MM-DD:YYYY-MM-DD")
        sys.exit(1)
    
    if from_date_str:
        if to_date_str:
            print(f"📅 Filtering videos from {date_filter.split(':')[0]} to {date_filter.split(':')[1]}")
        else:
            print(f"📅 Filtering videos from {date_filter} onwards")

    lines = read_urls_file()
    
    # Remove existing expanded section if present
    expanded_start = -1
    for i, line in enumerate(lines):
        if line.strip() == "## Expanded video URLs":
            expanded_start = i
            break
    
    if expanded_start >= 0:
        lines = lines[:expanded_start]

    # Collect playlist and channel URLs
    playlist_urls = []
    channel_urls = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if 'playlist?list=' in line:
            playlist_urls.append(line)
        elif '/@' in line and '/videos' in line:
            channel_urls.append(line)

    if not playlist_urls and not channel_urls:
        print("❌ No playlist or channel URLs found in urls.txt")
        print("   Playlist format: https://www.youtube.com/playlist?list=PLAYLIST_ID")
        print("   Channel format: https://www.youtube.com/@channelname/videos")
        sys.exit(1)

    video_rows = []  # {url, title, upload_date, formatted_date}

    def scrape_channel(p, channel_url):
        """Scrape a channel videos page using Playwright."""
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            locale='en-US',
            user_agent=(
                'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/120.0.0.0 Safari/537.36'
            )
        )
        page = context.new_page()
        
        # Handle consent page
        page.goto(channel_url, wait_until='domcontentloaded')
        page.wait_for_timeout(2000)
        
        # Check if we're on consent page and try to accept
        if 'consent.youtube.com' in page.url:
            accept_selectors = [
                'button[aria-label*="Accept"]',
                'button:has-text("Accept all")',
                'button:has-text("I agree")',
                'form button[type="submit"]',
                '.VfPpkd-LgbsSe'
            ]
            
            for selector in accept_selectors:
                try:
                    button = page.query_selector(selector)
                    if button:
                        button.click()
                        page.wait_for_timeout(3000)
                        break
                except Exception:
                    continue
            
            # If still on consent, try navigating directly again
            if 'consent.youtube.com' in page.url:
                page.goto(channel_url, wait_until='domcontentloaded')
                page.wait_for_timeout(2000)

        # Scroll to load videos - keep scrolling until no new videos appear
        # YouTube uses infinite scroll, so we need to scroll multiple times and wait
        print("  Scrolling to load all videos...")
        last_count = 0
        stagnation = 0
        max_scrolls = 200  # Increased for very large channels
        
        for scroll_num in range(max_scrolls):
            # Scroll down progressively - scroll more aggressively
            scroll_amount = 1500  # pixels per scroll
            page.evaluate(f'window.scrollBy(0, {scroll_amount})')
            
            # Wait for content to load (YouTube loads videos asynchronously)
            page.wait_for_timeout(1500)  # Longer wait for YouTube's lazy loading
            
            # Periodically scroll to absolute bottom to trigger loading
            if scroll_num % 3 == 0:
                page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
                page.wait_for_timeout(2000)  # Extra wait when scrolling to bottom
            
            # Check both selectors for video cards
            cards1 = page.query_selector_all('ytd-grid-video-renderer')
            cards2 = page.query_selector_all('ytd-rich-grid-media')
            total_cards = len(cards1) + len(cards2)
            
            # Track progress
            if total_cards > last_count:
                print(f"    Scroll {scroll_num + 1}: Found {total_cards} videos...", end='\r')
                last_count = total_cards
                stagnation = 0
            else:
                stagnation += 1
            
            # Stop if no new videos found after several consecutive scrolls
            if stagnation >= 10:
                print(f"\n  Loaded {total_cards} videos after {scroll_num + 1} scrolls")
                break
            
            # Safety check: if we've scrolled a lot and count hasn't changed, we're done
            if scroll_num > 30 and total_cards == last_count and stagnation >= 5:
                print(f"\n  Loaded {total_cards} videos after {scroll_num + 1} scrolls")
                break
        
        # Final aggressive scroll to bottom to ensure everything is loaded
        print("  Final scroll to ensure all videos are loaded...")
        for _ in range(3):
            page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
            page.wait_for_timeout(2000)
        
        # Final check
        cards1 = page.query_selector_all('ytd-grid-video-renderer')
        cards2 = page.query_selector_all('ytd-rich-grid-media')
        final_count = len(cards1) + len(cards2)
        if final_count > last_count:
            print(f"  Found {final_count} total videos after final scroll")
        else:
            print(f"  Final count: {final_count} videos")

        # Extract video data - try both selectors (old and new YouTube layouts)
        cards = page.query_selector_all('ytd-grid-video-renderer')
        if len(cards) == 0:
            cards = page.query_selector_all('ytd-rich-grid-media')
        
        for card in cards:
            # Title and URL - try multiple selectors for different YouTube layouts
            title_link = (
                card.query_selector('a#video-title-link')
                or card.query_selector('a#video-title')
                or card.query_selector('a[href*="/watch"]')
                or card.query_selector('a.ytd-rich-grid-media')
                or card.query_selector('a#video-title-link.ytd-rich-grid-media')
            )
            if not title_link:
                continue
            
            href = title_link.get_attribute('href') or ''
            title = (title_link.inner_text() or title_link.get_attribute('title') or title_link.get_attribute('aria-label') or 'Unknown Title').strip()
            url = normalize_watch_url(href)
            if not url:
                continue

            # Published time - try multiple selectors
            pub_el = (
                card.query_selector('#metadata-line span:nth-of-type(2)')
                or card.query_selector('#metadata-line span:last-child')
                or card.query_selector('span.style-scope.ytd-video-meta-block')
                or card.query_selector('#metadata-line ytd-video-meta-block span')
                or card.query_selector('ytd-video-meta-block #metadata-line span:nth-of-type(2)')
            )
            rel_text = pub_el.inner_text().strip() if pub_el else None
            upload_date = parse_relative_date(rel_text)

            # Apply date filter
            if from_date_str or to_date_str:
                if upload_date:
                    if from_date_str and upload_date < from_date_str:
                        continue
                    if to_date_str and upload_date > to_date_str:
                        continue

            # Format date
            formatted_date = 'Unknown'
            if upload_date and len(upload_date) == 8:
                try:
                    formatted_date = datetime.strptime(upload_date, '%Y%m%d').strftime('%Y-%m-%d')
                except Exception:
                    pass

            video_rows.append({
                'url': url,
                'title': title,
                'upload_date': upload_date or '99999999',
                'formatted_date': formatted_date,
            })

        context.close()
        browser.close()

    def scrape_playlist(p, playlist_url):
        """Scrape a single playlist using Playwright."""
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            locale='en-US',
            user_agent=(
                'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/120.0.0.0 Safari/537.36'
            )
        )
        page = context.new_page()
        
        # Handle consent page
        page.goto(playlist_url, wait_until='domcontentloaded')
        page.wait_for_timeout(2000)
        
        # Check if we're on consent page and try to accept
        if 'consent.youtube.com' in page.url:
            accept_selectors = [
                'button[aria-label*="Accept"]',
                'button:has-text("Accept all")',
                'button:has-text("I agree")',
                'form button[type="submit"]',
                '.VfPpkd-LgbsSe'
            ]
            
            for selector in accept_selectors:
                try:
                    button = page.query_selector(selector)
                    if button:
                        button.click()
                        page.wait_for_timeout(3000)
                        break
                except Exception:
                    continue
            
            # If still on consent, try navigating directly again
            if 'consent.youtube.com' in page.url:
                page.goto(playlist_url, wait_until='domcontentloaded')
                page.wait_for_timeout(2000)

        # Scroll to load all videos
        seen = set()
        stagnation = 0
        for _ in range(40):  # cap scrolls for safety
            page.evaluate('window.scrollBy(0, document.body.scrollHeight)')
            page.wait_for_timeout(600)
            cards = page.query_selector_all('ytd-playlist-video-renderer')
            if len(cards) in seen:
                stagnation += 1
            else:
                stagnation = 0
            seen.add(len(cards))
            if stagnation >= 3:
                break

        # Extract video data
        cards = page.query_selector_all('ytd-playlist-video-renderer')
        for card in cards:
            # Title and URL
            title_link = card.query_selector('a#video-title')
            if not title_link:
                continue
            
            href = title_link.get_attribute('href') or ''
            title = (title_link.inner_text() or 'Unknown Title').strip()
            url = normalize_watch_url(href)
            if not url:
                continue

            # Published time (e.g., '2 days ago')
            pub_el = (
                card.query_selector('span#video-time')
                or card.query_selector('#meta #video-info span:nth-of-type(3)')
            )
            rel_text = pub_el.inner_text().strip() if pub_el else None
            upload_date = parse_relative_date(rel_text)

            # Apply date filter
            if from_date_str or to_date_str:
                if upload_date:
                    if from_date_str and upload_date < from_date_str:
                        continue
                    if to_date_str and upload_date > to_date_str:
                        continue

            # Format date
            formatted_date = 'Unknown'
            if upload_date and len(upload_date) == 8:
                try:
                    formatted_date = datetime.strptime(upload_date, '%Y%m%d').strftime('%Y-%m-%d')
                except Exception:
                    pass

            video_rows.append({
                'url': url,
                'title': title,
                'upload_date': upload_date or '99999999',
                'formatted_date': formatted_date,
            })

        context.close()
        browser.close()

    # Scrape all playlists and channels
    with sync_playwright() as p:
        for playlist_url in playlist_urls:
            print(f"📋 Scraping playlist: {playlist_url} ({format_elapsed_time(start_time)} elapsed)")
            try:
                scrape_playlist(p, playlist_url)
            except Exception as e:
                print(f"❌ Failed to scrape {playlist_url}: {e}")
        
        for channel_url in channel_urls:
            print(f"📺 Scraping channel: {channel_url} ({format_elapsed_time(start_time)} elapsed)")
            try:
                scrape_channel(p, channel_url)
            except Exception as e:
                print(f"❌ Failed to scrape {channel_url}: {e}")

    if not video_rows:
        print("❌ No videos found")
        sys.exit(1)

    # Sort by date (oldest first)
    video_rows.sort(key=lambda x: x['upload_date'])

    # Write expanded section
    lines.append('\n## Expanded video URLs\n')
    lines.append('# Format: [YYYY-MM-DD] Title | URL\n')
    lines.append('# Delete any lines you don\'t want transcripts for\n')
    lines.append('\n')
    
    for video in video_rows:
        lines.append(f"[{video['formatted_date']}] {video['title']} | {video['url']}\n")

    write_urls_file(lines)
    print(f"✍️  Saved updated list to: {_urls_path()}")
    
    # Summary
    print(f"\n📊 Summary: Found {len(video_rows)} videos")
    known_dates = sum(1 for v in video_rows if v['formatted_date'] != 'Unknown')
    if known_dates:
        print(f"   📅 {known_dates} with dates")
    if known_dates < len(video_rows):
        print(f"   ❓ {len(video_rows) - known_dates} without dates")
    
    print("\n✅ Expanded video URLs successfully!")
    print("Now open `urls.txt` and delete any videos you don't want. Then run: python scrape.py fetch")
    print(f"⏱️ Total time: {format_elapsed_time(start_time)}")


def get_video_urls_from_file():
    """Get video URLs and metadata to process from urls.txt.
    
    Returns:
        list: List of dicts with 'url', 'title', and 'date' keys
    """
    lines = read_urls_file()
    
    # Look for expanded section
    expanded_start = -1
    for i, line in enumerate(lines):
        if line.strip() == "## Expanded video URLs":
            expanded_start = i + 1
            break
    
    video_data = []
    
    if expanded_start >= 0:
        # Use only URLs from expanded section
        for line in lines[expanded_start:]:
            line = line.strip()
            if line and not line.startswith('#'):
                # Extract from structured format: [DATE] Title | URL
                if ' | ' in line and _looks_like_youtube_url(line):
                    parts = line.rsplit(' | ', 1)
                    if len(parts) == 2:
                        url = parts[1].strip()
                        # Extract date and title from first part: [DATE] Title
                        first_part = parts[0].strip()
                        date_match = re.match(r'\[([^\]]+)\]\s*(.+)', first_part)
                        if date_match:
                            date_str = date_match.group(1)
                            title = date_match.group(2).strip()
                        else:
                            date_str = ''
                            title = first_part
                        video_data.append({
                            'url': url,
                            'title': title,
                            'date': date_str
                        })
    else:
        # Use all video URLs from file (no metadata available)
        for line in lines:
            line = line.strip()
            if line and not line.startswith('#') and _looks_like_youtube_url(line):
                video_data.append({
                    'url': line,
                    'title': 'Unknown Title',
                    'date': ''
                })

    return video_data


def _looks_like_youtube_url(line):
    return any(s in line for s in ('watch?v=', 'youtu.be/', '/embed/', '/shorts/'))


def _resolve_output_dir(output_subdir):
    """Absolute path → use as-is. Relative or None → under BASE_DIR/output/."""
    if output_subdir:
        p = Path(output_subdir).expanduser()
        return p if p.is_absolute() else BASE_DIR / 'output' / output_subdir
    return BASE_DIR / 'output' / datetime.now().strftime("%Y%m%d_%H%M%S")


def _build_markdown(title, formatted_date, url, transcript_text):
    content = f"# {title}\n\n"
    if formatted_date:
        content += f"Date: {formatted_date}\n"
    content += f"URL: {url}\n\n"
    content += f"Transcript:\n{transcript_text}\n"
    return content


def _rebuild_combined(output_dir):
    """Rebuild combined.md from every transcript .md in the directory."""
    md_files = sorted(
        f for f in output_dir.glob('*.md')
        if f.name != 'combined.md'
    )
    if not md_files:
        return
    parts = ["# Combined Transcripts\n\n"]
    for f in md_files:
        body = f.read_text(encoding='utf-8')
        # Convert per-file H1 to H2 so combined has one top-level header
        body = re.sub(r'^# ', '## ', body, count=1)
        parts.append(body.rstrip() + "\n\n---\n\n")
    (output_dir / 'combined.md').write_text(''.join(parts), encoding='utf-8')


def fetch_transcripts(output_subdir=None, friendly=False, proxy_url=None,
                      kebab=True, prune=False, max_retries=3, force=False):
    """Fetch transcripts for all video URLs.

    Args:
        output_subdir: Subdirectory name OR absolute path. Default = timestamped subdir.
        friendly: Use longer delays and smaller batches to avoid rate limiting.
        proxy_url: Proxy URL (e.g., http://user:pass@host:port).
        kebab: Use kebab-case filenames without video-ID suffix (default True).
        prune: Remove URLs from urls.txt after successful fetch (default False).
        max_retries: Retry attempts per video for transient errors (default 3).
        force: Overwrite existing transcript files (default False — skip them).
    """
    video_data = get_video_urls_from_file()
    if not video_data:
        print("No video URLs found in urls.txt")
        return

    video_count = len(video_data)

    # Proxy
    proxy_config = None
    if proxy_url:
        proxy_config = GenericProxyConfig(http_url=proxy_url, https_url=proxy_url)
        host = proxy_url.split('@')[1] if '@' in proxy_url else proxy_url
        label = 'DataImpulse residential proxy' if 'gw.dataimpulse.com' in proxy_url else 'proxy'
        print(f"✓ Using {label} ({host})")
    else:
        print("⚠ No proxy configured — YouTube may block your IP. "
              "Set DATAIMPULSE_LOGIN/PASSWORD/HOST/PORT in .env or pass --proxy.")

    # Output dir
    output_dir = _resolve_output_dir(output_subdir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Pacing
    if friendly:
        delay_between_videos = 5
        batch_size = 5
        delay_between_batches = 30
        print(f"🐢 Friendly mode: {video_count} videos in batches of {batch_size}")
    else:
        delay_between_videos = 2
        batch_size = video_count
        delay_between_batches = 0
        print(f"Processing {video_count} videos...")
    print(f"Output directory: {output_dir}")
    print(f"Filename style: {'kebab-case' if kebab else 'sanitized + video ID'}")
    print(f"Per-video retries: {max_retries}  |  Prune urls.txt: {prune}  |  Force overwrite: {force}")

    saved = []
    skipped_exists = []
    permanent_fails = []  # (title, url, reason)
    transient_fails = []  # (title, url, reason)
    consecutive_transient = 0
    CIRCUIT_BREAKER = 5  # abort if this many transient fails in a row

    for i, video_info in enumerate(video_data, 1):
        url = video_info['url']
        title = video_info['title']
        date_str = video_info['date']

        print(f"\nProcessing {i}/{video_count}: {title or url}")

        # Inter-video delay
        if i > 1:
            time.sleep(delay_between_videos)
        if friendly and i > 1 and (i - 1) % batch_size == 0:
            print(f"⏸️  Batch break: waiting {delay_between_batches}s...")
            time.sleep(delay_between_batches)

        video_id = extract_video_id(url)
        if not video_id:
            print(f"  ⏭️  Skipping (could not extract video ID): {url}")
            permanent_fails.append((title, url, 'Could not extract video ID'))
            continue

        # Decide filename early (lets us skip already-done work)
        if kebab:
            base = kebab_filename(title) if title and title != 'Unknown Title' else video_id
            filename = f"{base}.md"
        else:
            safe_title = sanitize_filename(title) if title else video_id
            filename = f"{safe_title}_{video_id}.md"
        filepath = output_dir / filename

        if filepath.exists() and not force:
            print(f"  ⏭️  Skipping (already exists): {filename}")
            skipped_exists.append((title, url))
            if prune:
                remove_url_from_file(url)
            continue

        text, status, err = fetch_with_retries(video_id, proxy_config, max_retries=max_retries)

        if status == 'ok':
            content = _build_markdown(title, date_str, url, text)
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            saved.append((title, url, len(text)))
            consecutive_transient = 0
            print(f"  ✓ Saved: {filename} ({len(text)} chars)")
            if prune:
                remove_url_from_file(url)
                print(f"     ✓ Removed from urls.txt")
            sys.stdout.flush()
        elif status == 'permanent_fail':
            consecutive_transient = 0
            permanent_fails.append((title, url, err))
            print(f"  ⏭️  No transcript: {err[:120]}")
        else:  # transient_fail
            consecutive_transient += 1
            transient_fails.append((title, url, err))
            print(f"  ✗ Failed after {max_retries} retries: {err[:120]}")
            if consecutive_transient >= CIRCUIT_BREAKER:
                print(f"\n❌ Circuit breaker: {consecutive_transient} consecutive transient "
                      f"failures. Aborting. Check proxy / network.")
                break

    # Combined file
    _rebuild_combined(output_dir)

    # Summary
    print("\n" + "=" * 60)
    print("Summary")
    print("=" * 60)
    print(f"  ✓ Saved:                {len(saved)}")
    print(f"  ⏭ Skipped (existing):   {len(skipped_exists)}")
    print(f"  ⏭ Skipped (no captions):{len(permanent_fails)}")
    print(f"  ✗ Failed (transient):   {len(transient_fails)}")
    if permanent_fails:
        print("\nVideos with no usable captions (will not retry on re-run):")
        for title, url, reason in permanent_fails:
            lines = [l.strip() for l in (reason or '').splitlines() if l.strip()]
            short = next((l for l in lines if 'most likely' not in l.lower()
                          and 'could not retrieve' not in l.lower()), None) or (lines[0] if lines else 'unknown')
            print(f"  - {title or url}\n      reason: {short[:120]}")
    if transient_fails:
        print("\nVideos that failed transient retries (re-run to retry these):")
        for title, url, reason in transient_fails:
            print(f"  - {title or url}")
    print(f"\nOutput: {output_dir}")
    # Non-zero exit if there are recoverable failures, useful for CI/scripts
    if transient_fails:
        sys.exit(2)


def print_help():
    print("YouTube Transcript Scraper")
    print("=" * 26)
    print("\nUsage: python scrape.py <command> [args...]")
    print("\nCommands:")
    print("  expand   Expand playlist/channel URLs into individual videos in urls.txt")
    print("           Usage: python scrape.py expand [date_filter]")
    print("  fetch    Fetch transcripts for the videos listed in urls.txt")
    print("           Usage: python scrape.py fetch [output_dir] [flags]")
    print("\nSupported URL formats in urls.txt:")
    print("  Playlist: https://www.youtube.com/playlist?list=PLAYLIST_ID")
    print("  Channel:  https://www.youtube.com/@channelname/videos")
    print("  Video:    https://www.youtube.com/watch?v=ID")
    print("            https://youtu.be/ID")
    print("            https://www.youtube.com/embed/ID")
    print("            https://www.youtube.com/shorts/ID")
    print("\nDate Filter (expand only):")
    print("  YYYY-MM-DD              Videos from this date onwards")
    print("  YYYY-MM-DD:YYYY-MM-DD   Videos within date range")
    print("\nOutput dir (fetch only):")
    print("  Relative name (placed under ./output/) OR absolute path.")
    print("  Default: timestamped subdir under ./output/")
    print("\nFlags (fetch):")
    print("  --friendly, -f      Longer delays + smaller batches (anti-rate-limit)")
    print("  --proxy URL         Override proxy URL")
    print("  --no-kebab          Use original 'sanitized_title_VIDEOID.md' filenames")
    print("                      (default: kebab-case explanatory names)")
    print("  --prune             Remove URLs from urls.txt after successful fetch")
    print("                      (default: leave urls.txt untouched — re-run safely)")
    print("  --force             Re-fetch and overwrite existing transcript files")
    print("  --retries N         Per-video transient-error retry count (default: 3)")
    print("\nProxy configuration:")
    print("  Preferred: set in .env (next to scrape.py):")
    print("    DATAIMPULSE_LOGIN=...")
    print("    DATAIMPULSE_PASSWORD=...")
    print("    DATAIMPULSE_HOST=gw.dataimpulse.com")
    print("    DATAIMPULSE_PORT=823")
    print("    DATAIMPULSE_COUNTRY=us           # optional, blank = global rotation")
    print("  Or set DATAIMPULSE_PROXY_URL env var, or pass --proxy URL on the CLI.")
    print("\nExamples:")
    print("  python scrape.py expand")
    print("  python scrape.py expand 2025-01-01")
    print("  python scrape.py fetch")
    print("  python scrape.py fetch starter-story --friendly")
    print("  python scrape.py fetch /abs/path/to/dir --no-kebab --prune")
    print("  python scrape.py fetch out --retries 5 --force")


def main():
    """Main entry point."""
    if len(sys.argv) < 2 or sys.argv[1] in ('-h', '--help', 'help'):
        print_help()
        sys.exit(0 if len(sys.argv) > 1 else 1)

    command = sys.argv[1].lower()

    if command == 'expand':
        date_filter = sys.argv[2] if len(sys.argv) >= 3 else None
        expand_playlists(date_filter)
    elif command == 'fetch':
        output_subdir = None
        friendly = False
        proxy_url = build_dataimpulse_url() or os.environ.get('DATAIMPULSE_PROXY_URL')
        kebab = True
        prune = False
        force = False
        max_retries = 3

        args = sys.argv[2:]
        i = 0
        while i < len(args):
            arg = args[i]
            if arg in ('--friendly', '-f'):
                friendly = True
            elif arg == '--proxy' and i + 1 < len(args):
                proxy_url = args[i + 1]
                i += 1
            elif arg == '--no-kebab':
                kebab = False
            elif arg == '--prune':
                prune = True
            elif arg == '--force':
                force = True
            elif arg == '--retries' and i + 1 < len(args):
                try:
                    max_retries = int(args[i + 1])
                except ValueError:
                    print(f"Invalid --retries value: {args[i + 1]}")
                    sys.exit(1)
                i += 1
            elif not arg.startswith('-'):
                output_subdir = arg
            else:
                print(f"Unknown flag: {arg}")
                sys.exit(1)
            i += 1

        fetch_transcripts(
            output_subdir=output_subdir,
            friendly=friendly,
            proxy_url=proxy_url,
            kebab=kebab,
            prune=prune,
            max_retries=max_retries,
            force=force,
        )
    else:
        print(f"Unknown command: {command}")
        print("Use 'expand' or 'fetch' (or --help)")
        sys.exit(1)


if __name__ == '__main__':
    main()