import argparse
import json
import os
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API_URL = "https://api.opensubtitles.com/api/v1"
API_KEY = os.environ.get("OPENSUBTITLES_API_KEY")
USERNAME = os.environ.get("OPENSUBTITLES_USERNAME")
PASSWORD = os.environ.get("OPENSUBTITLES_PASSWORD")
USER_AGENT = "MySubtitleCLI v1.0"
VIDEO_EXTENSIONS = (".avi", ".m4v", ".mkv", ".mov", ".mp4", ".wmv")
CHUNK_SIZE = 65536  # the moviehash reads 64 KB from each end of the file


def compute_moviehash(path):
    """Return the 16-character OpenSubtitles moviehash of a file, or None if it is too small."""
    filesize = os.path.getsize(path)
    if filesize < 2 * CHUNK_SIZE:
        return None
    hash_value = filesize
    with open(path, "rb") as f:
        for offset in (0, filesize - CHUNK_SIZE):
            f.seek(offset)
            for (value,) in struct.iter_unpack("<Q", f.read(CHUNK_SIZE)):
                hash_value = (hash_value + value) & 0xFFFFFFFFFFFFFFFF
    return f"{hash_value:016x}"


def name_from_filename(filename):
    """Turn 'The.Matrix.1999.1080p.mkv' into 'the matrix 1999 1080p'."""
    stem = os.path.splitext(filename)[0]
    return " ".join(stem.replace(".", " ").replace("_", " ").split()).lower()


def api_request(path, params=None, body=None, token=None, retries=1):
    """Call the API: a GET with canonical query parameters, or a POST with a JSON body."""
    url = API_URL + path
    if params:
        canonical = {key: str(value).lower() for key, value in params.items() if value}
        url += "?" + urllib.parse.urlencode(sorted(canonical.items()))
    headers = {"Accept": "application/json", "Api-Key": API_KEY, "User-Agent": USER_AGENT}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers)  # a POST when data is set
    try:
        with urllib.request.urlopen(request) as response:  # follows redirects
            remaining = response.headers.get("x-ratelimit-remaining-second")
            result = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 429 and retries > 0:
            print("  rate limited (HTTP 429), retrying in 2 seconds")
            time.sleep(2)
            return api_request(path, params, body, token, retries - 1)
        raise
    if remaining is not None and int(remaining) <= 1:
        time.sleep(1)  # last request of this second: wait before the next one
    return result


def search_subtitles(filename, moviehash, language):
    """Search by fingerprint and by name at once. Exact hash matches come first."""
    result = api_request("/subtitles", params={
        "languages": language,
        "moviehash": moviehash,
        "query": name_from_filename(filename),
    })
    return result.get("data", [])


def log_in():
    """Return a user token, or None to download anonymously with a smaller daily quota."""
    if not (USERNAME and PASSWORD):
        return None
    result = api_request("/login", body={"username": USERNAME, "password": PASSWORD})
    print(f"Logged in as {USERNAME}\n")
    return result["token"]


def download_subtitle(subtitle, video_path, token):
    """Save a subtitle next to its video as movie.en.srt and return the downloads left today."""
    attributes = subtitle["attributes"]
    target = f"{os.path.splitext(video_path)[0]}.{attributes['language']}.srt"
    if os.path.exists(target):
        print(f"  already have {os.path.basename(target)}")
        return None

    file_id = attributes["files"][0]["file_id"]
    result = api_request("/download", body={"file_id": file_id, "sub_format": "srt"}, token=token)
    request = urllib.request.Request(result["link"], headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request) as response, open(target, "wb") as f:
        f.write(response.read())

    note = "" if attributes.get("moviehash_match") else ", name match: check the timing"
    print(f"  saved {os.path.basename(target)} ({result['remaining']} downloads left today{note})")
    return result["remaining"]


def describe(subtitle):
    attributes = subtitle["attributes"]
    kind = "[exact]" if attributes.get("moviehash_match") else "[name] "
    return (f"  {kind}  #{attributes['subtitle_id']}  {attributes['language']}  "
            f"{attributes.get('release', '')}  ({attributes.get('download_count', 0)} downloads)")


def find_subtitles(folder, language, limit, download, token):
    print(f"Scanning {folder}\n")
    for root, _, files in os.walk(folder):
        for filename in sorted(files):
            if not filename.lower().endswith(VIDEO_EXTENSIONS):
                continue
            path = os.path.join(root, filename)
            moviehash = compute_moviehash(path)
            print(filename)
            try:
                results = search_subtitles(filename, moviehash, language)
                print(f"  moviehash {moviehash or 'n/a (file under 128 KB)'}, {len(results)} result(s)")
                for subtitle in results[:limit]:
                    print(describe(subtitle))
                if download and results and download_subtitle(results[0], path, token) == 0:
                    print("\nNo downloads left today, stopping.")
                    return
            except urllib.error.HTTPError as error:
                print(f"  API error {error.code}: {error.read().decode(errors='replace')}")
                if error.code in (401, 403):
                    sys.exit("Check your OPENSUBTITLES_API_KEY and User-Agent.")
            print()


def main():
    parser = argparse.ArgumentParser(description="Find and download subtitles using the OpenSubtitles API")
    parser.add_argument("folder", help="folder containing video files")
    parser.add_argument("--lang", default="en", help="subtitle language code, e.g. en, fr, pt-br (default: en)")
    parser.add_argument("--limit", type=int, default=3, help="results to show per video (default: 3)")
    parser.add_argument("--download", action="store_true", help="download the best subtitle for each video")
    args = parser.parse_args()

    if not API_KEY:
        sys.exit("Set the OPENSUBTITLES_API_KEY environment variable first.")
    if not os.path.isdir(args.folder):
        sys.exit(f"Not a folder: {args.folder}")

    token = None
    if args.download:
        try:
            token = log_in()
        except urllib.error.HTTPError as error:
            sys.exit(f"Login failed: {error.read().decode(errors='replace')}")
    find_subtitles(args.folder, args.lang, args.limit, args.download, token)


if __name__ == "__main__":
    main()