from datetime import datetime, timezone
import re
import requests

# Backup logo URL
BACKUP_LOGO = "https://github.com/starottbdofficial/Adult-/blob/main/18+live.png?raw=true"

# Source endpoints
PLAYLIST_1_URL = "http://adultiptv.net/chs.m3u"
PLAYLIST_2_URL = ""  # Optional second M3U source (valid http/https URL). Leave empty to skip.
JSON_URL = "http://plex.uskamlesh3.serv00.net/adult-movies.json"
JSON_BASE_URL = "https://plex.uskamlesh3.serv00.net/"

OUTPUT_FILE = "playlist.m3u"
REQUEST_TIMEOUT = 20
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; IBSTV-Playlist-Updater/1.0)"}


def is_valid_url(url):
    """Checks whether a string is a valid HTTP/HTTPS URL."""
    return isinstance(url, str) and url.strip().lower().startswith(("http://", "https://"))


def fetch_text(url, label="source"):
    """Fetches raw text from a URL with proper error handling and logging."""
    if not is_valid_url(url):
        print(f"Skipping {label}: invalid or empty URL ({url!r})")
        return None
    try:
        response = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        response.encoding = response.encoding or "utf-8"
        return response.text
    except requests.RequestException as exc:
        print(f"Error fetching {label} ({url}): {exc}")
        return None


def fetch_json(url, label="JSON source"):
    """Fetches and parses JSON from a URL with proper error handling and logging."""
    if not is_valid_url(url):
        print(f"Skipping {label}: invalid or empty URL ({url!r})")
        return None
    try:
        response = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        print(f"Error fetching {label} ({url}): {exc}")
        return None


def normalize_extinf(line):
    """Ensures #EXTINF prefix and inserts BACKUP_LOGO if tvg-logo is missing or empty."""
    line = line.strip()
    if line.upper().startswith("EXTINF"):
        line = "#" + line

    # Check existing tvg-logo attribute (supports double or single quotes)
    match = re.search(r'tvg-logo\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', line, re.IGNORECASE)
    if match:
        logo_val = (match.group(1) if match.group(1) is not None else match.group(2)).strip()
        if not logo_val:
            line = re.sub(
                r'tvg-logo\s*=\s*(?:"[^"]*"|\'[^\']*\')',
                f'tvg-logo="{BACKUP_LOGO}"',
                line,
                count=1,
                flags=re.IGNORECASE,
            )
    else:
        # Insert tvg-logo right after #EXTINF:<duration>
        line = re.sub(
            r'^(#EXTINF:[-\d.]+)',
            rf'\1 tvg-logo="{BACKUP_LOGO}"',
            line,
            count=1,
            flags=re.IGNORECASE,
        )

    return line


def parse_m3u_entries(m3u_text):
    """Parses M3U text into (extinf, extra_lines, stream_url) entries."""
    entries = []
    if not m3u_text:
        return entries

    current_extinf = None
    extra_lines = []

    for raw_line in m3u_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        upper = line.upper()
        if upper.startswith("#EXTINF:") or upper.startswith("EXTINF:"):
            current_extinf = normalize_extinf(line)
            extra_lines = []
        elif line.startswith("#"):
            if current_extinf is not None and (
                upper.startswith("#EXTVLCOPT:")
                or upper.startswith("#KODIPROP:")
                or upper.startswith("#EXTHTTP:")
            ):
                extra_lines.append(line)
        else:
            if current_extinf is not None:
                entries.append({
                    "extinf": current_extinf,
                    "extra_lines": extra_lines,
                    "url": line,
                })
                current_extinf = None
                extra_lines = []

    return entries


def parse_json_entries(data, base_url):
    """Converts JSON channel list into standardized playlist entries."""
    entries = []
    if not isinstance(data, list):
        if isinstance(data, dict):
            data = data.get("channels", data.get("data", []))
        else:
            return entries

    for item in data:
        if not isinstance(item, dict):
            continue

        name = (item.get("name") or item.get("title") or "Unknown").strip()
        logo = (item.get("logo") or "").strip() or BACKUP_LOGO

        raw_source = (item.get("direct_source") or item.get("url") or "").strip()
        if not raw_source:
            continue

        cleaned = raw_source.replace("[[SERVER_URL]]/", "").replace("[[SERVER_URL]]", "").strip()
        if cleaned.lower().startswith(("http://", "https://")):
            full_url = cleaned
        else:
            full_url = base_url.rstrip("/") + "/" + cleaned.lstrip("/")

        entries.append({
            "extinf": f'#EXTINF:-1 tvg-logo="{logo}",{name}',
            "extra_lines": [],
            "url": full_url,
        })

    return entries


def create_playlist():
    all_entries = []

    # 1. Primary M3U playlist
    p1_text = fetch_text(PLAYLIST_1_URL, label="Playlist 1")
    if p1_text:
        p1_entries = parse_m3u_entries(p1_text)
        print(f"Playlist 1: found {len(p1_entries)} channels.")
        all_entries.extend(p1_entries)

    # 2. Optional second M3U playlist (filter for "XXX")
    if is_valid_url(PLAYLIST_2_URL):
        p2_text = fetch_text(PLAYLIST_2_URL, label="Playlist 2")
        if p2_text:
            p2_entries = parse_m3u_entries(p2_text)
            xxx_entries = [e for e in p2_entries if "XXX" in e["extinf"].upper()]
            print(f"Playlist 2: found {len(xxx_entries)} XXX channels out of {len(p2_entries)}.")
            all_entries.extend(xxx_entries)
    else:
        print("Playlist 2: skipped (no valid URL configured).")

    # 3. JSON source
    json_data = fetch_json(JSON_URL, label="JSON Source")
    if json_data:
        json_entries = parse_json_entries(json_data, JSON_BASE_URL)
        print(f"JSON Source: found {len(json_entries)} items.")
        all_entries.extend(json_entries)

    # Deduplicate by stream URL while preserving order
    unique_entries = []
    seen_urls = set()
    for entry in all_entries:
        url = entry["url"].strip()
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        unique_entries.append(entry)

    # Never overwrite playlist.m3u if all sources failed
    if not unique_entries:
        print("ERROR: No channels fetched from any source. Existing playlist.m3u was NOT overwritten.")
        return False

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write("#EXTM3U\n")
        f.write(f"# Playlist update: {now}\n")
        f.write("# Playlist owner: STAR OTT BD\n")
        f.write("# Playlist Creator: MD shakib Hasan\n")
        f.write("# What's app: +8801610598422\n")
        f.write("# Telegram: https://t.me/ibstvbd\n")
        f.write("# Our official partner : IBS TV. STAR SHARE. OPPLEX.\n\n")

        for entry in unique_entries:
            f.write(entry["extinf"] + "\n")
            for opt in entry["extra_lines"]:
                f.write(opt + "\n")
            f.write(entry["url"] + "\n\n")

    print(f"Successfully updated {OUTPUT_FILE} with {len(unique_entries)} unique channels at {now}")
    return True


if __name__ == "__main__":
    create_playlist()
