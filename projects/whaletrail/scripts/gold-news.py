#!/usr/bin/env python3
"""Deterministic gold news watcher — RSS keywords, no LLM.

Fetches a stable investing.com market-news RSS feed, keeps items whose title
matches gold/macro keywords, deduplicates by link, and stores the latest items
in ``results/gold_news.json`` for the dashboard and Telegram digest.

Usage:
  python scripts/gold-news.py          # fetch, store, print new items
  python scripts/gold-news.py --push   # also send new items to Telegram
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

RSS_URL = "https://www.investing.com/rss/news_25.rss"
OUT_PATH = ROOT / "results" / "gold_news.json"
KEEP = 100
PATTERNS = (
    r"\bgold\b", r"\bbullion\b", r"\bsilver\b", r"\bminers?\b", r"\bprecious\b",
    r"\bfed\b", r"\bfomc\b", r"\binflation\b", r"\bcpi\b", r"\bnfp\b",
    r"\bpayrolls?\b", r"\brate cut\b", r"\brate hike\b", r"\bpce\b",
    r"\btreasur(?:y|ies)\b", r"\byields?\b", r"\bdollar index\b",
    r"\bu\.s\. dollar\b", r"\busd\b", r"\bcentral bank\b",
)
PROXY = os.environ.get("WT_PROXY_URL") or os.environ.get("HTTPS_PROXY") or "http://127.0.0.1:7892"


def _fetch() -> bytes:
    req = Request(RSS_URL, headers={"User-Agent": "WhaleTrail/0.1 (+local gold research)"})
    try:
        with urlopen(req, timeout=25) as resp:
            return resp.read()
    except Exception:
        pass
    import urllib.request as ur

    proxy = ur.ProxyHandler({"http": PROXY, "https": PROXY})
    opener = ur.build_opener(proxy)
    req = Request(RSS_URL, headers={"User-Agent": "WhaleTrail/0.1 (+local gold research)"})
    with opener.open(req, timeout=25) as resp:
        return resp.read()


def _parse(xml_bytes: bytes) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    items = []
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub = (item.findtext("pubDate") or "").strip()
        if not title or not link:
            continue
        low = title.lower()
        matched = [p for p in PATTERNS if re.search(p, low)]
        if matched:
            items.append(
                {
                    "title": title,
                    "link": link,
                    "pub": pub,
                    "matched": matched,
                    "captured": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            )
    return items


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--push", action="store_true", help="send new items to Telegram")
    parser.add_argument("--out", default=str(OUT_PATH))
    args = parser.parse_args()

    out_path = Path(args.out)
    existing: list[dict] = []
    if out_path.exists():
        try:
            existing = json.loads(out_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            existing = []

    known = {item.get("link") for item in existing}
    fetched = _parse(_fetch())
    fresh = [item for item in fetched if item["link"] not in known]
    merged = fresh + existing
    merged = merged[:KEEP]
    out_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"gold-news: fetched={len(fetched)} new={len(fresh)} kept={len(merged)}")
    for item in fresh[:10]:
        print("  -", item["title"], "·", item["link"])

    if args.push and fresh:
        from whaletrail.reporting.telegram import send as tg_send

        lines = ["📰 黄金关键资讯", ""]
        lines.extend(f"• {i['title']}  {i['link']}" for i in fresh[:10])
        tg_send("\n".join(lines), quiet=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
