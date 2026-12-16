"""Indian stock watch for a Rs 1,000 budget, low-token by design.

Flow: read three Indian market news feeds -> keep only headlines
that name a listed company and carry a momentum word -> send the
LLM at most 8 short headlines with a tiny prompt and a hard
max_tokens cap -> save the shortlist to the companion state file.

It never buys or sells. It only writes a watch list the user can
check in a broker app. Nothing here is financial advice.

Run:  python3 market_watch.py           (one scan, prints the list)
      python3 market_watch.py --dry-run (no LLM call; feed check only)
"""

import argparse
import json
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config  # noqa: E402
import omniroute_brain  # noqa: E402

STATE_FILE = Path(__file__).resolve().parent / "state" / "market_watch.json"

FEEDS = [
    "https://www.moneycontrol.com/rss/MCtopnews.xml",
    "https://economictimes.indiatimes.com/rssfeeds/37456439.cms",
    "https://www.livemint.com/rss/markets",
]

# Momentum words that often precede a fast move.
MOMENTUM_WORDS = (
    "rally", "surge", "jump", "soar", "spike", "zoom", "hit record",
    "all-time high", "buyback", "dividend", "order win", "bagged",
    "contract", "expansion", "capacity", "profit", "results",
    "upgrade", "target raised", "multibagger", "breakout",
    "fundraising", "qip", "stake sale", "merger", "acquisition",
)

# A headline must name one of these Indian companies (or end in
# Ltd/Industries/Labs/Bank/etc.) to pass the first filter.
KNOWN_NAMES = (
    "reliance", "tcs", "hdfc", "icici", "infosys", "sbi", "kotak",
    "axis", "bajaj", "maruti", "mahindra", "tata", "adani", "hindalco",
    "vedanta", "sun pharma", "cipla", "dr reddy", "lupin", "divis",
    "asian paints", "pidilite", "berita", "dabur", "marico", "nestle",
    "hindustan unilever", "britannia", "godrej", "titan", "tanla",
    "paytm", "zomato", "nykaa", "policybazaar", "delhivery", "irctc",
    "suzlon", "waaree", "adani green", "adani ports", "ongc", "ntpc",
    "powergrid", "coal india", "indian oil", "bharat petroleum",
    "hcl", "tech mahindra", "wipro", "ltimindtree", "persistent",
    "coforge", "mastex", "rmcl", "jio", "airtel", "vodafone",
    "nhpc", "sjvn", "ireda", "irfc", "rvnl", "mazagon", "hal",
    "bharat electronics", "cochin shipyard", "garden reach",
    "l&t", "larsen", "ultratech", "jk cement", "dalmiabharat",
    "shree cement", "amara raja", "exide", "motherson", "bharat forge",
    "apollo", "max healthcare", "narayana", "fortis", "biocon",
    "stock", "shares", "nse", "sensex", "nifty",
)

BUDGET_RUPEES = 1000
MAX_HEADLINES = 8
MAX_TOKENS = 220


def fetch_headlines(feed_url: str) -> list:
    req = urllib.request.Request(feed_url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = resp.read()
    except Exception as exc:  # noqa: BLE001 - one bad feed must not kill the scan
        print(f"feed failed ({feed_url}): {exc}", file=sys.stderr)
        return []
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return []
    titles = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        if title:
            titles.append(title)
    return titles


def promising(headlines: list) -> list:
    """Keep headlines with a known name AND a momentum word."""
    picked = []
    seen = set()
    for title in headlines:
        low = title.lower()
        if low in seen:
            continue
        seen.add(low)
        if any(w in low for w in MOMENTUM_WORDS) and any(n in low for n in KNOWN_NAMES):
            picked.append(title)
        if len(picked) >= MAX_HEADLINES:
            break
    return picked


def session_context() -> str:
    ist = time.localtime(time.time() + 5.5 * 3600)  # UTC -> IST, no tz db needed
    hhmm = ist.tm_hour * 100 + ist.tm_min
    if ist.tm_wday >= 5:
        return "weekend, market closed"
    if hhmm < 915:
        return "pre-open (opens 9:15 IST)"
    if hhmm <= 1530:
        return "market open now (9:15-15:30 IST), momentum can form today"
    return "after close, plan for tomorrow open"


def analyse(headlines: list) -> str:
    """One tiny LLM call. Hard token cap keeps the cost low."""
    prompt = (
        f"Indian market context: {session_context()}. "
        f"Budget: Rs {BUDGET_RUPEES} total only. "
        "From these headlines pick at most 3 stocks that could move "
        "fast soon. Reply in max 60 words: ticker, why, entry idea, "
        "risk in one line each. No advice to buy. Headlines:\n"
        + "\n".join(f"- {h}" for h in headlines)
    )
    resp = omniroute_brain._post("/chat/completions", {
        "model": config.OMNIROUTE_MODEL or "auto/best-chat",
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": MAX_TOKENS,
        "temperature": 0.3,
    }, timeout=45)
    choice = (resp.get("choices") or [{}])[0]
    return ((choice.get("message") or {}).get("content") or "").strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true",
                    help="fetch + filter feeds only; no LLM call")
    args = ap.parse_args()

    all_headlines = []
    for feed in FEEDS:
        all_headlines.extend(fetch_headlines(feed))
    picked = promising(all_headlines)
    print(f"feeds: {len(all_headlines)} headlines, {len(picked)} passed the filter")
    for h in picked:
        print(f"- {h}")

    if args.dry_run:
        print("dry-run: no LLM call made.")
        return 0
    if not picked:
        print("no momentum headline today. nothing to analyse.")
        return 0

    note = analyse(picked)
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps({
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "session": session_context(),
        "budget_inr": BUDGET_RUPEES,
        "headlines": picked,
        "note": note,
    }, indent=2) + "\n")
    print("\nshortlist (saved, not advice):")
    print(note or "(empty reply from model)")
    print(f"\nsaved: {STATE_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
