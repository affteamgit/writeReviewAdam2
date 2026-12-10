"""
gamble_site.py - everything the Gamble.io pipeline reads from, or checks against, the
live gamble.io website.

Three jobs, all fed by the public pages and Yoast sitemaps (no WordPress DB access
needed, unlike BCK's Evolution system):

1. LINK TARGETS. The writer places its own internal links (Gamble's house style links
   topic pages with descriptive anchors, which a name-matching pass like linking.py
   cannot do). To keep a fabricated link structurally impossible anyway, the writer is
   only shown URLs that exist in the live sitemap right now, and validate_links()
   removes any link whose URL is not in that set after the review comes back.

2. THE PREVIOUS REVIEW. Gamble rewrites long-covered casinos as updates ("since our
   last update", "that fixes our biggest complaint from last time") and writes casinos
   it only recently added as fresh reviews. Measured across all 56 live reviews on
   2026-12-10: every review first published before 2026 uses the update framing, none
   first published in 2026 does. fetch_review_page() returns the page's publish date
   and body so the generator can pick the mode and state real changes.

3. THE TOP BOX. Above each review the CMS renders a summary paragraph, four headline
   bullets and a Pros/Cons list, filled from casino data by a separate process. The
   review must not repeat that text word for word, so it is extracted here and shown
   to the writer as "already on the page".

Everything fails open: no sitemap means no links, no page means a fresh review.
"""

from __future__ import annotations

import html as html_mod
import json
import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import requests

BASE = "https://www.gamble.io"
CASINO_SITEMAP = f"{BASE}/casino-sitemap.xml"
PAGE_SITEMAP = f"{BASE}/page-sitemap.xml"
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# A review first published at least this long ago is rewritten as an update.
UPDATE_MODE_MIN_MONTHS = 12

# What each topic page is for, so the writer can judge whether a sentence really leads
# there. Written as plain statements of purpose, on purpose: the first version used
# ready-made noun phrases ("casinos with the fastest withdrawals") and the writer
# lifted them as anchor text, giving three test reviews the same anchors (2026-12-10).
# Only pages listed here AND present in the live sitemap are offered; a page removed
# from the site drops out on its own, a brand-new page needs a line here.
TOPIC_PAGES: Dict[str, str] = {
    "/casinos": "The main ranking. Use when a reader should look at alternatives overall.",
    "/new-casinos": "Covers casinos that launched recently.",
    "/anonymous-casinos": "Covers playing without KYC or identity documents.",
    "/instant-payout-casinos": "Covers which casinos pay out quickest.",
    "/bonus": "Compares bonus offers across casinos.",
    "/free-spins": "Compares free spins offers across casinos.",
    "/how-to-understand-bonus-terms-and-conditions":
        "A guide that explains wagering, max bet, cashout caps and expiry.",
    "/how-to-buy-and-gamble-with-crypto":
        "A guide to getting crypto and depositing it at a casino.",
    "/rtp-and-variance": "A guide that explains RTP and volatility.",
    "/provably-fair-gaming":
        "A guide that explains provably fair games and how to verify a round.",
    "/bitcoin-gambling-is-it-legal": "A guide to the legality of gambling with Bitcoin.",
    "/problem-gambling-and-how-to-get-help":
        "Help for problem gambling: helplines and how to use limit tools.",
    "/betting": "Where to bet on sports with crypto.",
    "/betting/e-sports": "Where to bet on esports with crypto.",
    "/slots": "Where to play slots with crypto.",
    "/live-dealer": "Where to play live dealer games with crypto.",
    "/blackjack": "Where to play blackjack with crypto.",
    "/roulette": "Where to play roulette with crypto.",
    "/baccarat": "Where to play baccarat with crypto.",
    "/poker": "Where to play poker with crypto.",
    "/video-poker": "Where to play video poker with crypto.",
    "/dice": "Where to play dice games with crypto.",
    "/crash": "Where to play crash games.",
    "/lottery": "Where to play lottery games with crypto.",
    "/ethereum": "Casinos to use if you pay in Ethereum.",
    "/tether": "Casinos to use if you pay in Tether (USDT).",
    "/usdc": "Casinos to use if you pay in USDC.",
    "/litecoin": "Casinos to use if you pay in Litecoin.",
    "/dogecoin": "Casinos to use if you pay in Dogecoin.",
    "/ripple": "Casinos to use if you pay in XRP.",
    "/bitcoin-cash": "Casinos to use if you pay in Bitcoin Cash.",
    "/tron": "Casinos to use if you pay in Tron.",
    "/solana": "Casinos to use if you pay in Solana.",
    "/cardano": "Casinos to use if you pay in Cardano.",
    "/monero": "Casinos to use if you pay in Monero.",
    "/dash": "Casinos to use if you pay in Dash.",
    "/zcash": "Casinos to use if you pay in Zcash.",
}

BONUS_CODE_PAGE = "Bonus-code page: "

_NAME_NOISE = {"casino", "io", "com", "bet"}


def _get(url: str, timeout: int = 15) -> str:
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    resp.raise_for_status()
    return resp.text


def _locs(xml: str) -> List[str]:
    return [u.rstrip("/") for u in re.findall(r"<loc>([^<]+)</loc>", xml)]


def name_key(name: str) -> str:
    """Brand name or URL slug -> comparison key. "Wolf Casino" and "wolf-io" both give
    "wolf"; "Rollion Bet" and "rollion" both give "rollion". Only whole tokens are
    dropped, so "Sportsbet.io" keeps its "sportsbet"."""
    tokens = [t for t in re.split(r"[^a-z0-9]+", name.lower()) if t]
    kept = [t for t in tokens if t not in _NAME_NOISE] or tokens
    key = "".join(kept)
    # "mbitcasino" is one token in the site's slug; the sheet calls the brand "mBit".
    if key.endswith("casino") and len(key) > len("casino") + 2:
        key = key[: -len("casino")]
    return key


# ----------------------------------------------------------------------------
# SITEMAPS
# ----------------------------------------------------------------------------

def casino_review_map() -> Dict[str, str]:
    """name_key(slug) -> review URL for every casino review live on gamble.io.
    {} if the sitemap can't be read."""
    try:
        urls = _locs(_get(CASINO_SITEMAP))
    except Exception as e:  # noqa: BLE001 - fail open by design
        print(f"Gamble casino sitemap fetch failed: {e}")
        return {}
    out = {}
    for url in urls:
        m = re.search(r"/casino/([^/]+)$", url)
        if m:
            out[name_key(m.group(1))] = url
    return out


def live_topic_pages() -> Dict[str, str]:
    """URL -> description for the TOPIC_PAGES that are live right now, plus any
    dedicated bonus-code pages (described by their slug). {} on fetch failure."""
    try:
        urls = _locs(_get(PAGE_SITEMAP))
    except Exception as e:  # noqa: BLE001
        print(f"Gamble page sitemap fetch failed: {e}")
        return {}
    out = {}
    for url in urls:
        path = url[len(BASE):] if url.startswith(BASE) else ""
        if path in TOPIC_PAGES:
            out[url] = TOPIC_PAGES[path]
        elif re.search(r"-(no-deposit(-code)?|promo-code)$", path):
            out[url] = BONUS_CODE_PAGE + path.strip("/").replace("-", " ")
    return out


def review_url_for(casino: str, reviews: Dict[str, str]) -> Optional[str]:
    return reviews.get(name_key(casino))


def build_link_targets(casino: str, casino_names: List[str],
                       reviews: Optional[Dict[str, str]] = None,
                       topics: Optional[Dict[str, str]] = None) -> Tuple[str, Dict[str, str]]:
    """(prompt block, allowed {url: description}) for one review.

    Other casinos' reviews are listed under the spreadsheet's brand name so the writer
    recognises them; the casino under review is left out so it can't link to itself.
    A bonus-code page is only offered if it belongs to the casino under review.
    """
    reviews = casino_review_map() if reviews is None else reviews
    topics = live_topic_pages() if topics is None else topics
    own = name_key(casino)

    allowed: Dict[str, str] = {}
    topic_lines, casino_lines = [], []
    for url, desc in topics.items():
        if desc.startswith(BONUS_CODE_PAGE):
            if own not in name_key(url.rsplit("/", 1)[-1]):
                continue
            desc = f"The page for {casino}'s bonus code and how to claim it."
        allowed[url] = desc
        topic_lines.append(f"- {url} : {desc}")
    for name in sorted(casino_names):
        key = name_key(name)
        if key == own or key not in reviews or reviews[key] in allowed:
            continue
        allowed[reviews[key]] = f"review of {name}"
        casino_lines.append(f"- {reviews[key]} : {name}")

    if not allowed:
        return "", {}
    block = (
        "INTERNAL LINK TARGETS - the only URLs you may link to. Each one is a real "
        "page on Gamble.io right now.\n\n"
        "Topic pages:\n" + "\n".join(topic_lines) + "\n\n"
        "Reviews of other casinos:\n" + "\n".join(casino_lines)
    )
    return block, allowed


# ----------------------------------------------------------------------------
# LINK VALIDATION
# ----------------------------------------------------------------------------

_LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\s]+)\)")


def _canon(url: str) -> str:
    url = url.strip().split("#")[0].split("?")[0].rstrip("/")
    if url.startswith("/"):
        url = BASE + url
    return re.sub(r"^https?://(www\.)?gamble\.io", BASE, url)


def validate_links(review: str, allowed: Dict[str, str]) -> Tuple[str, Dict[str, object]]:
    """Keep only links to allowed URLs, one per target, none in headings.

    A link that fails is unwrapped to its anchor text, never deleted, so the sentence
    still reads. Returns (review, report) where report lists what was kept and why
    anything was removed - computed from the text, not self-reported by the model.
    """
    seen = set()
    kept: List[Tuple[str, str]] = []
    removed: List[Tuple[str, str, str]] = []

    out_lines = []
    for line in review.split("\n"):
        in_heading = line.lstrip().startswith("#")

        def fix(m: "re.Match") -> str:
            anchor, url = m.group(1), _canon(m.group(2))
            plain_anchor = anchor.replace("**", "").strip()
            if url not in allowed:
                removed.append((plain_anchor, m.group(2), "not a live Gamble.io page"))
            elif in_heading:
                removed.append((plain_anchor, url, "inside a heading"))
            elif url in seen:
                removed.append((plain_anchor, url, "second link to the same page"))
            elif not plain_anchor:
                removed.append((plain_anchor, url, "empty anchor"))
            else:
                seen.add(url)
                kept.append((plain_anchor, url))
                return f"[{anchor}]({url})"
            return anchor

        out_lines.append(_LINK.sub(fix, line))
    return "\n".join(out_lines), {"kept": kept, "removed": removed}


# ----------------------------------------------------------------------------
# PAGE RENDERING - live review page -> markdown
# ----------------------------------------------------------------------------

def render_page(page_html: str, keep_links: bool = True) -> str:
    """The article part of a gamble.io review page as light markdown (#/##/### headings,
    "- " bullets, **bold**, optional [anchor](url) links)."""
    a = page_html.find("<h1")
    b = page_html.rfind("<footer")
    body = page_html[a if a >= 0 else 0: b if b > a else None]
    body = re.sub(r"(?s)<(script|style|svg|noscript)[^>]*>.*?</\1>", "", body)

    def link(m: "re.Match") -> str:
        text = " ".join(re.sub(r"<[^>]+>", "", m.group(2)).split())
        if not keep_links or not text:
            return text
        return f"[{text}]({_canon(m.group(1))})"

    body = re.sub(r'(?s)<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', link, body)
    body = re.sub(r"(?i)</?(strong|b)>", "**", body)
    body = re.sub(r"(?i)<h([1-4])[^>]*>", lambda m: "\n" + "#" * int(m.group(1)) + " ", body)
    body = re.sub(r"(?i)</h[1-4]>", "\n", body)
    body = re.sub(r"(?i)<li[^>]*>", "\n- ", body)
    body = re.sub(r"(?i)</t[dh]>", " | ", body)  # table cells stay on one row
    body = re.sub(r"(?i)</?(p|tr|div|br|ul|ol|section|summary|details)[^>]*>", "\n", body)
    text = html_mod.unescape(re.sub(r"<[^>]+>", "", body)).replace("\xa0", " ")
    text = text.replace("’", "'").replace("‘", "'")
    text = text.replace("“", '"').replace("”", '"')
    text = re.sub(r"[ \t]+", " ", text)
    # "** bold **" -> "**bold**", keeping the spaces outside the markers.
    text = re.sub(r"\*\*(\s*)([^*\n]+?)(\s*)\*\*", r"\1**\2**\3", text)
    text = re.sub(r"\[\*\*([^\]]+?)\*\*\]", r"[\1]", text)       # [**a**](u) -> [a](u)
    text = re.sub(r"\*\*(\[[^\]]+\]\([^)]+\))\*\*", r"\1", text)  # **[a](u)** -> [a](u)
    text = re.sub(r" +([.,;:!?])", r"\1", text)
    lines = [ln.strip().rstrip("|").strip() for ln in text.split("\n")]
    lines = [ln for ln in lines if ln and ln != "-"]
    return "\n".join(lines)


def split_page(markdown: str) -> Tuple[str, str]:
    """(top box, review body). The body starts at the first H2 and ends before the
    page's table-of-contents/related-content tail."""
    i = markdown.find("\n## ")
    if i < 0:
        return markdown, ""
    top, body = markdown[:i].strip(), markdown[i:].strip()
    body = re.split(r"\n(?:Contents|Table of Contents)\n", body)[0].strip()
    return top, body


def _faq_as_headings(body: str) -> str:
    """Inside the FAQ, put each question on a "### " line (the page renders them as
    accordion titles with no heading tag)."""
    m = re.search(r"^## FAQ.*$", body, re.MULTILINE)
    if not m:
        return body
    head, faq = body[:m.end()], body[m.end():]
    faq = re.sub(r"^(?!#|- )([^\n]{8,160}\?)$", r"### \1", faq, flags=re.MULTILINE)
    return head + faq


def extract_top_box(top: str) -> str:
    """Summary paragraph, headline bullets and Pros/Cons from the top box, without the
    currency list, bonus table and buttons around them."""
    lines = top.split("\n")
    out: List[str] = []
    mode = None
    for i, ln in enumerate(lines):
        if re.search(r"\bSummary$", ln) and len(ln.split()) <= 6:
            mode = "summary"
            out.append("Summary paragraph:")
            continue
        if ln in ("Accepted Currencies", "Bonus Info"):
            mode = None
            continue
        if ln in ("Pros", "Cons"):
            mode = "list"
            out.append(f"{ln}:")
            continue
        if mode == "summary":
            if ln.startswith("- "):
                if not out or out[-1] != "Headline bullets:":
                    if not any(o == "Headline bullets:" for o in out):
                        out.append("Headline bullets:")
                out.append(ln)
            else:
                out.append(ln)
        elif mode == "list" and ln.startswith("- "):
            out.append(ln)
    return "\n".join(out).strip()


def _months_between(earlier: datetime, later: datetime) -> int:
    return (later.year - earlier.year) * 12 + (later.month - earlier.month)


def fetch_review_page(url: str, today: Optional[datetime] = None) -> Optional[Dict[str, object]]:
    """The live review at `url`, or None if it can't be read.

    Keys: url, published/modified (datetime or None), months_since_published,
    update_mode (bool), top_box, body (markdown, links removed, FAQ questions as ###).
    """
    try:
        page = _get(url, timeout=20)
    except Exception as e:  # noqa: BLE001
        print(f"Could not read the live Gamble review at {url}: {e}")
        return None
    today = today or datetime.now()

    def date(field: str) -> Optional[datetime]:
        m = re.search(rf'"{field}":"(\d{{4}}-\d{{2}}-\d{{2}})', page)
        return datetime.strptime(m.group(1), "%Y-%m-%d") if m else None

    published, modified = date("datePublished"), date("dateModified")
    months = _months_between(published, today) if published else None
    top, body = split_page(render_page(page, keep_links=False))
    if len(body.split()) < 300:
        return None  # not a real review page
    return {
        "url": url,
        "published": published,
        "modified": modified,
        "months_since_published": months,
        "update_mode": months is not None and months >= UPDATE_MODE_MIN_MONTHS,
        "top_box": extract_top_box(top),
        "body": _faq_as_headings(body),
    }


if __name__ == "__main__":
    import sys

    reviews = casino_review_map()
    target = review_url_for(sys.argv[1], reviews) if len(sys.argv) > 1 else None
    if not target:
        print(json.dumps(reviews, indent=1))
        sys.exit(0)
    info = fetch_review_page(target)
    print({k: v for k, v in info.items() if k not in ("top_box", "body")})
    print("\n--- TOP BOX ---\n" + info["top_box"])
    print("\n--- BODY ---\n" + info["body"])
