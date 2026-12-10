#!/usr/bin/env python3
"""
writeReviewGambleAgent.py - single-call Gamble.io review generator.

Third site in the app, after Gamblineers/Adam (writeReviewAgent.py) and BCK/Jakob
(writeReviewJacobAgent.py). Same spreadsheet, same data layer (casino_data.py, with
CasinoDB(site="Gamble")), same generation plumbing as BCK. What differs is the content:

  * Narrative sections with real H2/H3 headings, in Gamble's fixed house order, in an
    editorial "we" voice with no named persona. Structure and voice were taken from
    the 56 reviews live on gamble.io on 2026-12-10; eight of them are the few-shot
    voice reference in examples_gamble.txt.
  * Two modes, chosen from the live site (see gamble_site.py): a casino Gamble has
    covered for a year or more is written as an UPDATE against its previous review, a
    newer or unlisted casino is written FRESH.
  * The writer places its own internal links, from a closed list of live Gamble.io
    URLs, and gamble_site.validate_links() strips anything not on that list afterward.
  * No past reviews in the writing prompt, same as BCK and for the same measured
    reason (the writer copied their sentences). app.py runs repetition_check on the
    finished review instead.
  * No player-feedback scraping: none of the live Gamble reviews use it.
"""

from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import casino_data as cd
import gamble_site
from casino_data import cell, CasinoDB as _BaseCasinoDB, COL
# Pure API plumbing with no content logic in it; shared so the three sites cannot drift
# apart on streaming, error handling or the cost rates tied to MODEL.
from writeReviewJacobAgent import MODEL, generate, cost_of, _drain_with_progress  # noqa: F401

SITE = "Gamble"

REQUIRED_SECTIONS = [
    "Bonuses and Promotions",
    "Available Games",
    "Design, Experience, and Mobile Compatibility",
    "Customer Service and Support",
    "Deposits, Withdrawals, and Security",
    "Verdict",
    "FAQ",
]


class CasinoDB(_BaseCasinoDB):
    """The shared casino sheet, read as Gamble: Gamble's Live list and bonus rows."""

    def __init__(self):
        super().__init__(site=SITE)


# ----------------------------------------------------------------------------
# VOICE
# ----------------------------------------------------------------------------

VOICE = """\
You write casino reviews for Gamble.io, a crypto casino review site.

Gamble.io reviews are written by the editorial team, in the first person plural: \
"we", "our", "us". There is no named reviewer and no "I". The reader is "you". The \
team is direct and practical: it tells a player what a casino gives them, what it \
costs them, and what to watch for before they deposit. It praises what earns praise \
and names the catch plainly, usually in the same breath.

How the house style reads (the published reviews below are the real reference; these \
notes only point at what to notice in them):
- Short paragraphs. One or two sentences is normal, three is the ceiling. Readers are \
on phones.
- Short, plain sentences, and plenty of contractions. Sentences often open on "And", \
"But", "So", "Plus" or "Still" to keep the pace conversational.
- Facts as bullets, judgment as prose. Bonus terms, promo lists, support channels and \
game categories go in "- " bullets with the label or key figure in bold; the \
paragraphs around them say what the numbers mean for the player.
- Worked examples where money is involved: what a $100 deposit becomes, how much \
turnover a wagering requirement really is, what a fee costs on a small cashout.
- **Bold** the figure or feature a skimming reader needs (a bonus amount, a wagering \
multiple, a game count, a limit, a restriction). Bold a phrase, never a whole \
paragraph.
- Honest about gaps. Sections such as "What's Missing?" exist because the team says \
what a casino lacks and who that matters to.
- Exclusive offers are "our exclusive", "through us", "the Gamble.io exclusive". Use \
that framing only for a bonus the data marks as exclusive.

Hard rules:
- First person plural only. Never "I", "my" or "me".
- No em dash and no en dash anywhere. No hyphen used as a clause connector; hyphens \
are for compound words and number ranges.
- Numbers over 999 take thousands commas ($1,500, 7,500 games).
- Say "Originals" for a casino's in-house games, and "Evolution", not "Evolution \
Gaming".
- Never claim hands-on testing you have no record of. Lines such as "we asked live \
chat", "an agent answered in two minutes", "we deposited" or "our withdrawal landed \
in" are allowed only when the MANUAL RESEARCH NOTES or the casino data record that \
exact thing. Reading the terms, the cashier page or the promotions page is fine to \
describe, because the data you are given comes from them.
- Never invent a feature, promotion, game title, provider, number or name. Every fact \
in the review traces to the dossier you are given.
- The reader never sees where your facts come from. Never mention data, a database, \
records, files, notes, "our books", what we "have on file", or a research team. What \
the research notes record, the team did: write it as "we". What you were not given \
does not exist for this review: leave the topic out in silence. Never write a \
sentence about what is unknown, unlisted or not recorded, and never guess at it \
("expect the usual...", "the layout adapts to..."). The one exception is a bonus \
term a player must know before playing, such as a max bet: there you may tell the \
reader to check it on the casino's bonus page.
- Mobile apps, mobile layout, payment fees, game titles and anything else the dossier \
is silent on stay out of the review, even when a section heading names them.
- Never state how many major studios we check ("12 of the 13 major studios"). Name \
the notable studios that are present or missing and say what that means.
- Never state a star rating or a score out of 5 or 10. The rating is set elsewhere.
- Never state a rank or position ("27th of 49") and never show the reader the \
thresholds you judge by. Call something one of the highest or lowest we track only \
when the dossier says that tier is earned.
- Never list more than 6 cryptocurrencies, game providers, countries or languages by \
name in one place. Give the count, name a few that matter, and say what the count \
means.
- No tables. Limits and fees go in bullets.
- A comparison names a real casino from THE FIELD with its real figure from THE \
FIELD, or it is left out. No unnamed strawmen ("most casinos", "some sites").

You are writing for readers about to spend money. Be useful or be quiet."""

VOICE_SAMPLES_FILE = "examples_gamble.txt"


def load_voice_samples() -> Optional[str]:
    """Eight reviews as published on gamble.io, the voice and structure reference.

    Rebuilt from the live site, not hand-edited: see README. Their links are kept on
    purpose, so the writer sees how and where the house style links.
    """
    path = Path(__file__).with_name(VOICE_SAMPLES_FILE)
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8", errors="replace").strip()
    if not text:
        return None
    return (
        "PUBLISHED GAMBLE.IO REVIEWS - VOICE AND STRUCTURE REFERENCE\n\n"
        "Everything below this line is live on Gamble.io. Match its rhythm, its "
        "paragraph length, its mix of bullets and prose, and the way it moves from a "
        "fact to what that fact means for the player. Do not reuse its sentences, its "
        "facts or its link anchors: those belong to other casinos and other dates. "
        "Some of these reviews state a star rating, quote a live-chat conversation or "
        "use a table; the hard rules above override them on all three.\n\n"
        "----- BEGIN PUBLISHED REVIEWS -----\n"
        f"{text}\n"
        "----- END PUBLISHED REVIEWS -----"
    )


# ----------------------------------------------------------------------------
# CRITERIA - same research rubric the other two sites judge by
# ----------------------------------------------------------------------------

CRITERIA = """\
EDITORIAL CRITERIA - REFERENCE TABLE

Calibration data, not a script. It keeps verdicts consistent across the site. Consult \
it, apply judgment, and never recite it or mention a threshold to the reader.

Games:        >7,000 a lot | <5,000 low | between = average
Providers:    >70 a lot | <40 not many | between = average
Major studios (13): BetSoft, BGaming, Evolution, Microgaming, NetEnt, Novomatic,
              Play'n Go, Playtech, Pragmatic Play, QuickSpin, Red Tiger, Spinomenal, Yggdrasil
              0 missing = rare, exceptional | 1-2 = strong | 3-4 = could do better | 5+ = behind
Cryptos:      >15 above average | 5-15 average | <5 barely qualifies as a crypto casino
Withdrawal limits: daily >$3,000 good, <$2,000 poor | weekly >$12,000 good, <$8,000 poor
              | monthly >$24,000 good, <$16,000 poor | "unlimited"/blank = no cap, a real plus
Time buckets: <12h fast | 12-24h same-day | 24-72h a few days | >72h slow
KYC = 0 hours: means NO identity verification at all (not "none up to a threshold").
              Some such casinos still do soft checks (email/phone). Say what it means for the reader.
Restricted countries: >40 is worth a warning so the reader checks eligibility first
Casino age:   older than 5 years is a positive signal. Under 5 years: say nothing about
              age beyond the launch year.
Buy crypto on site: present = a convenience, usually at a markup. Absent = a real
              limitation worth naming.
Convert crypto in the casino: uncommon and worth crediting when present. Absent is the norm.
RG tools (besides self-exclusion): 3-4 above average | 1-2 average | 0 needs to step up
              Tools that need a support ticket are worse than self-serve, better than nothing.
Bonuses:      first-deposit match 100-125% average, below low, above generous
              first-deposit value <$500 low, >1.5 BTC or >$10k very generous
              first-deposit free spins ~100 average, below low, above generous
              min deposit $10-30 average, below very player-friendly, above high
              wagering 40x average, <40x player-friendly, >40x high.
              Wagering on bonus+deposit is materially worse - say so.
              no-deposit free spins 20-30 average, below low, above generous"""


# ----------------------------------------------------------------------------
# PER-REVIEW PROMPT BLOCKS
# ----------------------------------------------------------------------------

TOP_BOX_NOTE = """\
ALREADY ON THE PAGE, ABOVE YOUR REVIEW

The site prints a box above every review, filled from the casino data by a separate \
process: a summary paragraph of 50 to 130 words, four headline bullets, the exclusive \
bonus terms, and a Pros and Cons list. Its bullets come from a fixed phrase bank, for \
example "VPN friendly: Yes", "12 accepted cryptocurrencies", "High withdrawal \
limits", "Only email required to register and play", "Over 7000 games", "Original \
games", "Buy crypto in the casino", "Decent bonus wagering requirements", \
"Responsible gambling tools available only through support".

Your review covers the same casino, so the same facts will come up. That is expected. \
What must not happen is the review repeating the box: do not reuse its sentences or \
its bullet wording, and write the Verdict's Pros and Cons as specific points with \
this casino's own figures, never as those stock phrases."""


def build_top_box_block(page: Optional[Dict[str, object]]) -> str:
    if page and page.get("top_box"):
        return (TOP_BOX_NOTE + "\n\nThe box currently on this casino's page:\n\n"
                + str(page["top_box"]))
    return TOP_BOX_NOTE


def build_mode_block(casino: str, page: Optional[Dict[str, object]]) -> str:
    """FRESH or UPDATE instructions, plus the previous review in update mode."""
    if not page or not page.get("update_mode"):
        why = ("Gamble.io has no review of this casino yet" if not page else
               "Gamble.io first reviewed this casino recently")
        return (
            f"REVIEW MODE: FRESH. {why}, so write this as a first look. Do not refer "
            "to a previous review, a last visit or an update."
        )
    published = page["published"].strftime("%B %Y")
    modified = page["modified"].strftime("%B %Y") if page.get("modified") else "unknown"
    return (
        f"REVIEW MODE: UPDATE. Gamble.io has reviewed {casino} since {published} "
        f"(page last edited {modified}). This review replaces that page, and readers "
        "expect to be told what changed. The review it replaces is below.\n\n"
        "How to use the previous review:\n"
        "- Compare it with the current dossier and state real changes plainly: a "
        "library that grew, a coin list that widened, a rule that tightened, a bonus "
        "that was upgraded or removed. Say when something we criticised last time has "
        "been fixed, and when it has not.\n"
        "- The current dossier is the truth today. The previous review is only a "
        "record of what we wrote then. A detail that appears only in the previous "
        "review (a promotion, a VIP tier, a game title, a support test, a design "
        "note) is not confirmed for today: do not present it as current.\n"
        "- If a figure differs only slightly and could be a recount, use the current "
        "figure without making a story of it.\n"
        "- Parts of the previous review may be more recent than parts of the dossier. "
        "Casinos rarely go backwards: if the dossier shows fewer games, fewer "
        "providers or fewer coins than the previous review, or says a studio is "
        "missing that the previous review saw on the site, do not report a decline "
        "and do not call the studio missing. Use the dossier figure with no "
        "comparison, leave the disputed studio out, and add a line at the very end of "
        "your output starting with 'DATA FLAG:' naming the disagreement so the data "
        "team can check it.\n"
        "- Open the first section by placing the reader: this is an update, here is "
        "what is new. Carry the update angle through the review where there is a real "
        "change to report, not in every paragraph.\n"
        "- A bonus, exclusive or promotion that the previous review describes and the "
        "current bonus data does not include is unconfirmed, not cancelled. Never "
        "tell the reader it has ended, been removed or been downgraded. Leave it out "
        "of the review and name it in a 'DATA FLAG:' line.\n"
        "- Write new sentences. Do not carry sentences over from the previous review.\n\n"
        f"----- BEGIN PREVIOUS GAMBLE.IO REVIEW OF {casino.upper()} -----\n"
        f"{page['body']}\n"
        "----- END PREVIOUS REVIEW -----"
    )


LINK_RULES = """\
How to link:
- Write a link as [anchor text](URL) with the URL copied exactly from the list above.
- Link where a reader would want the page at that moment: the casino has no \
sportsbook, so point to where they can bet; you have just explained a wagering \
requirement, so point to the guide on bonus terms; you compare with another casino, \
so link its review.
- The anchor is a phrase of your own sentence, 2 to 6 words, and it grows out of the \
point that sentence makes about this casino: its speed, its gap, its bonus, its \
rule. The notes beside each URL say what the page is for; they are not anchor text, \
so do not copy their wording. Written this way, two reviews seldom end up with the \
same anchor for the same page, which is what we want. Never "here", "this page" or a \
bare URL. A link to another casino's review uses the casino's name or a phrase \
containing it.
- 6 to 12 links in the whole review, spread across the sections. At most one link to \
any one page, at most one link in a paragraph or bullet, none in a heading.
- If no sentence leads naturally to a page, do not link it. A forced link is worse \
than no link."""


def build_output_spec(casino: str, keyword: str, update_mode: bool) -> str:
    intro = (
        "Place the reader first: we have covered this casino before, and this is "
        "what has changed. Then 3 bullets of the biggest changes or current "
        "highlights, then the main catch in a short paragraph of its own."
        if update_mode else
        "Open on what this casino is and what stands out about it. Then 3 bullets "
        "of what jumped out, then the main catch in a short paragraph of its own."
    )
    return f"""\
OUTPUT FORMAT - follow exactly.

Plain markdown. Nothing before the title, no commentary about your work.

# {casino} Review

## {casino} Casino Review
The introduction, 80 to 160 words. {intro} The exact phrase "{keyword}" must appear \
verbatim in this section, once, reading naturally (the heading counts if it matches).

Then these sections, in this order, each as a "## " heading with exactly this text:

## Bonuses and Promotions
## Available Games
## Design, Experience, and Mobile Compatibility
## Customer Service and Support
## Deposits, Withdrawals, and Security
## Verdict
## FAQ

If the casino has a sportsbook, the games heading may be "## Available Games and \
Sportsbook" instead.

Sub-headings are "### " and you choose them from what the data supports. What each \
section is for:

Bonuses and Promotions: a short lead-in, then one "### " per bonus or group of \
bonuses. An exclusive Gamble.io offer always comes first, then the standard welcome \
offer, then anything ongoing. For each bonus: a sentence or two on what it is, then \
its terms as bullets with a bold label (match, maximum, minimum deposit, wagering, \
max bet, code, validity; only the ones the data gives), then your read of it in \
short paragraphs, with a worked example where the numbers allow one. If a bonus \
needs a code, state the code exactly as the data gives it. If there is no welcome \
bonus, say so plainly.

Available Games: the size and make-up of the library and who supplies it, with \
sub-headings for the categories the data actually covers (Originals, slots, live \
casino, sportsbook and so on). Close with a "### What's Missing?" sub-heading when \
there are real gaps (missing major studios, a missing product, broken or missing \
filters); leave it out when there are none.

Design, Experience, and Mobile Compatibility: what the site is like to use, from the \
look, navigation, filters, languages and pop-up or broken-image notes in the data.

Customer Service and Support: the support channels as bullets, then what the data \
says about availability, plus the responsible gambling tools and how a player \
reaches them.

Deposits, Withdrawals, and Security: coins, on-site crypto purchase and conversion, \
limits and speed, then verification (KYC), VPN policy, the licence, and restricted \
countries.

Verdict: two short paragraphs weighing the casino up, then a line reading exactly \
**Pros** followed by 3 to 5 bullets, a line reading exactly **Cons** followed by 2 \
to 4 bullets, then one or two closing lines on who this casino suits.

FAQ: 6 to 8 questions a player would search for, each as a "### " heading ending in a \
question mark, each answered in 2 or 3 sentences starting with the direct answer. \
Every number in an answer matches the body.

Length: 1,600 to 2,300 words, set by how much the data gives you. A thin dossier \
makes a shorter review; never pad to reach a length.

Formatting: "#", "##" and "###" headings as above, **bold**, "- " bullets and \
[anchor](URL) links. Nothing else: no tables, no numbered lists, no italics."""


TASK = """\
Write the review.

Before you write, think it through:

1. Read the whole dossier: casino data, bonus data, manual research notes, where the \
casino stands in the field, and the previous review if there is one. Decide what a \
player most needs to know about this casino, good and bad. That is the spine of the \
introduction and the Verdict.
2. Check every figure against the dossier before you commit to it. Use the DERIVED \
counts as given; never count a list yourself.
3. Judge with the criteria table, then say it the way the team would say it to a \
player. A number with no judgment attached is half a sentence.
4. Choose comparisons for relevance. Not every section needs one. Any casino you name \
and any figure you give for it comes from THE FIELD.
5. Place the internal links as you write, following the link rules.
6. Reread the top-box note and make sure the review does not echo the box.

Two failure modes to avoid, in tension with each other:
  - The checklist: every paragraph a data point with a stock reaction bolted on.
  - Trying too hard: jokes, asides, hype. The published reviews are confident and \
plain; match that.

Output only the review."""


# ----------------------------------------------------------------------------
# ASSEMBLY
# ----------------------------------------------------------------------------

def assemble(db: CasinoDB, row: List[str], keyword: str, focus: str,
             page: Optional[Dict[str, object]], link_block: str) -> Tuple[list, str]:
    """(system_blocks, user_text). Stable content (voice, samples, criteria, the
    field) sits in `system` behind a 1h cache breakpoint; everything about this one
    casino goes in the user message."""
    system_blocks = [{"type": "text", "text": VOICE}]
    samples = load_voice_samples()
    if samples:
        system_blocks.append({"type": "text", "text": samples})
    else:
        print(f"NOTE: no voice samples found at {VOICE_SAMPLES_FILE} - running on the "
              "written rules alone, which measurably weakens the voice.", file=sys.stderr)
    system_blocks.append({"type": "text", "text": CRITERIA})
    system_blocks.append({
        "type": "text",
        "text": cd.build_landscape(db, focus),
        "cache_control": {"type": "ephemeral", "ttl": "1h"},
    })

    # The shared dossier builders phrase their field-standing hints in Adam's "I".
    # The sheet's "Review URL" column is the Gamblineers review, which is not ours.
    dossier = cd.build_dossier(db, row).replace(" I track", " we track")
    dossier = "\n".join(ln for ln in dossier.split("\n")
                        if not ln.startswith("- Review URL:"))
    parts = [
        dossier, "",
        cd.build_bonuses(db, focus), "",
        cd.build_comments(db, focus), "",
        build_mode_block(focus, page), "",
        build_top_box_block(page), "",
    ]
    if link_block:
        parts += [link_block, "", LINK_RULES, ""]
    else:
        parts += ["INTERNAL LINKS: the list of live pages could not be loaded for this "
                  "run. Write no links at all.", ""]
    parts += [build_output_spec(focus, keyword, bool(page and page.get("update_mode"))),
              "", TASK]
    return system_blocks, "\n".join(parts)


def missing_sections(review: str) -> List[str]:
    """Required H2 headings absent from the review (the games heading may carry an
    "and Sportsbook"-style suffix)."""
    h2 = [m.strip() for m in re.findall(r"^##\s+(.+)$", review, re.MULTILINE)]
    missing = []
    for want in REQUIRED_SECTIONS:
        if not any(h == want or (want == "Available Games" and h.startswith(want))
                   for h in h2):
            missing.append(want)
    return missing


# ----------------------------------------------------------------------------
# PROGRAMMATIC ENTRY POINT
# ----------------------------------------------------------------------------

def generate_review(
    db: CasinoDB,
    casino: str,
    keyword: Optional[str] = None,
    effort: str = "high",
    max_tokens: int = 32000,
    compare_previous: bool = True,
    add_links: bool = True,
    progress=None,
    dry_run: bool = False,
) -> Dict[str, object]:
    """Write one Gamble.io review and return it plus metadata. Raises LookupError for
    an unknown casino.

    The returned review still contains every link the writer produced; call
    finalize_links() on the final text (after any repetition rewrite) to validate them.
    """
    row = db.find(casino)
    focus = cell(row, COL["name"])
    keyword = keyword or f"{focus} Casino Review"

    reviews = gamble_site.casino_review_map()
    page = None
    url = gamble_site.review_url_for(focus, reviews)
    if url:
        page = gamble_site.fetch_review_page(url)
    if page and not compare_previous:
        page = dict(page, update_mode=False)
    if page and page["update_mode"]:
        mode = "update (first published %s)" % page["published"].strftime("%b %Y")
    elif page:
        mode = "fresh (on the site since %s)" % (
            page["published"].strftime("%b %Y") if page.get("published") else "recently")
    else:
        mode = "fresh (no review on gamble.io yet)"

    link_block, allowed = "", {}
    if add_links:
        # Live casinos only: a closed casino's review may still be on the site, but
        # it is not somewhere to send a reader.
        link_block, allowed = gamble_site.build_link_targets(
            focus, db.live_casino_names(), reviews=reviews)

    system_blocks, user_text = assemble(db, row, keyword, focus, page, link_block)
    if dry_run:
        return {"casino": focus, "keyword": keyword, "mode": mode,
                "system_blocks": system_blocks, "user_text": user_text,
                "allowed_links": allowed}

    review, usage = generate(system_blocks, user_text, effort, max_tokens,
                             progress=progress, tools=[])
    return {
        "casino": focus,
        "keyword": keyword,
        "review": review,
        "cost": cost_of(usage),
        "usage": usage,
        "mode": mode,
        "allowed_links": allowed,
        "data_flags": [ln for ln in review.splitlines() if ln.strip().startswith("DATA FLAG:")],
        "missing_sections": missing_sections(review),
        "keyword_present": keyword.lower() in review.lower(),
        "history_titles": [],
        "chars": len(review),
        "words": len(review.split()),
    }


def finalize_links(review: str, allowed: Dict[str, str]) -> Tuple[str, Dict[str, object]]:
    """Validate the writer's links against the live-page list. With an empty list
    (links switched off or the sitemap unreachable) every link is unwrapped."""
    return gamble_site.validate_links(review, allowed)


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------

def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Generate one Gamble.io casino review.")
    ap.add_argument("casino")
    ap.add_argument("--keyword")
    ap.add_argument("--effort", default="high")
    ap.add_argument("--dry-run", action="store_true",
                    help="Assemble and print the prompt without calling the model")
    ap.add_argument("--fresh", action="store_true",
                    help="Ignore the previous review even if the casino qualifies for an update")
    ap.add_argument("--no-links", action="store_true")
    ap.add_argument("--out-dir", default="reviews_gamble")
    args = ap.parse_args()

    db = CasinoDB()
    result = generate_review(db, args.casino, keyword=args.keyword, effort=args.effort,
                             compare_previous=not args.fresh, add_links=not args.no_links,
                             dry_run=args.dry_run)
    if args.dry_run:
        system = "\n\n".join(b["text"] for b in result["system_blocks"])
        print(system + "\n\n===== USER =====\n\n" + result["user_text"])
        print(f"\n[mode: {result['mode']}; system {len(system):,} chars, "
              f"user {len(result['user_text']):,} chars]", file=sys.stderr)
        return

    review, report = finalize_links(result["review"], result["allowed_links"])
    review = "\n".join(ln for ln in review.splitlines()
                       if not ln.strip().startswith("DATA FLAG:")).rstrip() + "\n"
    out_dir = Path(args.out_dir)
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    path = out_dir / f"{result['casino']} Review (gamble {stamp}).md"
    path.write_text(review, encoding="utf-8")

    print(f"\nSaved: {path}", file=sys.stderr)
    print(f"Mode: {result['mode']} | {len(review.split()):,} words | "
          f"${result['cost']:.2f} | links kept {len(report['kept'])}, "
          f"removed {len(report['removed'])}", file=sys.stderr)
    for anchor, url, why in report["removed"]:
        print(f"  removed link [{anchor}]({url}): {why}", file=sys.stderr)
    if result["missing_sections"]:
        print("Missing sections: " + ", ".join(result["missing_sections"]), file=sys.stderr)
    if not result["keyword_present"]:
        print(f"WARNING: keyword {result['keyword']!r} not found verbatim.", file=sys.stderr)
    for flag in result["data_flags"]:
        print(flag, file=sys.stderr)


if __name__ == "__main__":
    main()
