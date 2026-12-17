#!/usr/bin/env python3
"""Cache the existing Google fonts for a bounded, offline local Docker build."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import urllib.request

urls = [
    "https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@100..800&display=swap",
    "https://fonts.googleapis.com/css2?family=Inter:ital,opsz,wght@0,14..32,100..900;1,14..32,100..900&display=swap",
    "https://fonts.googleapis.com/css2?family=Geist+Mono:wght@100..900&display=swap",
    "https://fonts.googleapis.com/css2?family=Source+Serif+4:ital,wght@0,200..900;1,200..900&display=swap",
]
parser = argparse.ArgumentParser()
parser.add_argument("--host", action="store_true", help="emit absolute paths for a Mac host build")
options = parser.parse_args()
cache = Path(__file__).resolve().parent.parent / ".font-cache"
cache.mkdir(exist_ok=True)
agent = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/104.0.0.0 Safari/537.36"


def get(url):
    request = urllib.request.Request(url, headers={"User-Agent": agent})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


manifest = {}
responses = {}
for url in urls:
    css = get(url).decode()
    for font_url in set(re.findall(r"url\((https://[^)]+)\)", css)):
        assert urllib.parse.urlsplit(font_url).hostname == "fonts.gstatic.com"
        name = hashlib.sha256(font_url.encode()).hexdigest() + ".woff2"
        target = cache / name
        if not target.exists():
            target.write_bytes(get(font_url))
        manifest[font_url] = hashlib.sha256(target.read_bytes()).hexdigest()
        css = css.replace(font_url, str(cache / name) if options.host else "/font-cache/" + name)
    responses[url] = css
(cache / ("host-responses.cjs" if options.host else "responses.cjs")).write_text("module.exports = " + json.dumps(responses) + ";\n")
(cache / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
print(f"Cached {len(responses)} official font stylesheets and {len(manifest)} font files; no user data used")
