"""
test_gamble.py - the Gamble.io pipeline's offline parts: name matching against the
site's review slugs, link validation, exact site matching for bonus rows, review-mode
selection, and native-heading formatting. No network and no model calls.
"""

from datetime import datetime

import casino_data
import gamble_site
import gdocs
import writeReviewGambleAgent as agent

ALLOWED = {
    "https://www.gamble.io/betting": "crypto sportsbooks",
    "https://www.gamble.io/bonus": "bonus roundup",
    "https://www.gamble.io/casino/stake": "our review of Stake",
}


def test_sheet_names_match_site_slugs():
    """Real pairs from the sheet's brand names and gamble.io's review slugs."""
    pairs = [("Wolf Casino", "wolf-io"), ("Rollion Bet", "rollion"), ("mBit", "mbitcasino"),
             ("Jack.com", "jack"), ("Crypto.Games", "crypto-games"), ("BC.Game", "bc-game"),
             ("Sportsbet.io", "sportsbet"), ("7Bit", "7bit-casino"), ("Slot Neo", "slotneo")]
    for name, slug in pairs:
        assert gamble_site.name_key(name) == gamble_site.name_key(slug), (name, slug)
    assert gamble_site.name_key("Stake") != gamble_site.name_key("Sportsbet.io")


def test_gamble_bonus_rows_exclude_gamblineers_only_rows():
    """'Gamble' is a substring of 'Gamblineers'; a substring match would hand Gamble
    every Gamblineers-only bonus."""
    assert casino_data.on_site("Gamblineers, BCK, Gamble", "Gamble")
    assert casino_data.on_site("Gamblineers,Gamble", "Gamble")
    assert not casino_data.on_site("Gamblineers", "Gamble")
    assert not casino_data.on_site("Gamblineers, BCK", "Gamble")
    assert casino_data.on_site("Gamblineers, BCK", "BCK")


def test_links_to_unknown_pages_are_unwrapped_not_deleted():
    text = ("Bet at a [crypto sportsbook](https://www.gamble.io/betting) or read "
            "[our poker guide](https://www.gamble.io/made-up-page) and "
            "[this site](https://example.com/x).")
    out, report = gamble_site.validate_links(text, ALLOWED)
    assert "[crypto sportsbook](https://www.gamble.io/betting)" in out
    assert "our poker guide" in out and "made-up-page" not in out
    assert "this site" in out and "example.com" not in out
    assert len(report["kept"]) == 1 and len(report["removed"]) == 2


def test_relative_and_non_www_urls_are_normalised():
    text = "See [bonuses](/bonus) and [Stake](https://gamble.io/casino/stake/)."
    out, report = gamble_site.validate_links(text, ALLOWED)
    assert "[bonuses](https://www.gamble.io/bonus)" in out
    assert "[Stake](https://www.gamble.io/casino/stake)" in out
    assert not report["removed"]


def test_one_link_per_page_and_none_in_headings():
    text = ("## Our [bonus](https://www.gamble.io/bonus) section\n"
            "First [bonus roundup](https://www.gamble.io/bonus) link.\n"
            "Second [bonus list](https://www.gamble.io/bonus) link.")
    out, report = gamble_site.validate_links(text, ALLOWED)
    assert out.split("\n")[0] == "## Our bonus section"
    assert out.count("](https://www.gamble.io/bonus)") == 1
    assert "Second bonus list link." in out
    assert {why for _, _, why in report["removed"]} == {
        "inside a heading", "second link to the same page"}


def test_no_allowed_list_removes_every_link():
    out, _ = gamble_site.validate_links("A [link](https://www.gamble.io/bonus).", {})
    assert out == "A link."


def test_casino_under_review_is_not_a_link_target():
    reviews = {"stake": "https://www.gamble.io/casino/stake",
               "roobet": "https://www.gamble.io/casino/roobet"}
    topics = {"https://www.gamble.io/bonus": "bonus roundup",
              "https://www.gamble.io/vave-no-deposit-code":
                  gamble_site.BONUS_CODE_PAGE + "vave no deposit code"}
    _, allowed = gamble_site.build_link_targets("Stake", ["Stake", "Roobet", "Vave"],
                                                reviews=reviews, topics=topics)
    assert "https://www.gamble.io/casino/stake" not in allowed
    assert "https://www.gamble.io/casino/roobet" in allowed
    assert "https://www.gamble.io/vave-no-deposit-code" not in allowed  # another casino's page
    _, allowed = gamble_site.build_link_targets("Vave", ["Stake", "Vave"],
                                                reviews=reviews, topics=topics)
    assert "https://www.gamble.io/vave-no-deposit-code" in allowed


def _page(published: datetime) -> dict:
    today = datetime(2026, 12, 10)
    months = gamble_site._months_between(published, today)
    return {"published": published, "modified": today, "months_since_published": months,
            "update_mode": months >= gamble_site.UPDATE_MODE_MIN_MONTHS,
            "top_box": "Pros:\n- Over 7000 games", "body": "## Old Casino Review\nOld text."}


def test_long_covered_casino_is_an_update_and_recent_one_is_fresh():
    old = agent.build_mode_block("Stake", _page(datetime(2022, 7, 11)))
    assert old.startswith("REVIEW MODE: UPDATE") and "Old text." in old
    new = agent.build_mode_block("Winbolt", _page(datetime(2026, 9, 15)))
    assert new.startswith("REVIEW MODE: FRESH") and "Old text." not in new
    assert agent.build_mode_block("Nowhere", None).startswith("REVIEW MODE: FRESH")


def test_top_box_text_is_shown_to_the_writer_when_the_page_exists():
    assert "Over 7000 games" in agent.build_top_box_block(_page(datetime(2022, 7, 11)))
    assert "ALREADY ON THE PAGE" in agent.build_top_box_block(None)


REVIEW = """# Stake Review

## Stake Casino Review
Intro with a [crypto sportsbook](https://www.gamble.io/betting) link.

## Bonuses and Promotions
### **Welcome** Bonus
- **Match**: 100%
- **Wagering**: 40x

## Available Games and Sportsbook
Text.

## Design, Experience, and Mobile Compatibility
Text.

## Customer Service and Support
Text.

## Deposits, Withdrawals, and Security
Text.

## Verdict
**Pros**
- **Fast** payouts

## FAQ
### Is Stake licensed?
Yes.
"""


def test_required_sections_are_detected():
    assert agent.missing_sections(REVIEW) == []
    assert agent.missing_sections(REVIEW.replace("## Verdict", "## Summary")) == ["Verdict"]


def test_headings_become_native_doc_headings():
    levels = gdocs.heading_levels(REVIEW)
    plain, styles, bullets = gdocs.parse_markdown(REVIEW, native_headings=True)
    lines = plain.split("\n")
    assert len(lines) == len(levels)
    assert "#" not in plain
    headed = {lines[i]: lv for i, lv in enumerate(levels) if lv}
    assert headed["Bonuses and Promotions"] == 2
    assert headed["Welcome Bonus"] == 3  # bold markers inside a heading are dropped
    assert headed["FAQ"] == 2 and headed["Is Stake licensed?"] == 3

    para, bullet_reqs = gdocs._structure_requests(plain, bullets, levels=levels)
    named = [r["updateParagraphStyle"]["paragraphStyle"]["namedStyleType"] for r in para]
    assert named[0] == "TITLE"
    assert named.count("HEADING_2") == 8 and named.count("HEADING_3") == 2
    assert len(bullet_reqs) == 2
    assert any("link" in r["updateTextStyle"]["textStyle"] for r in styles)


def test_other_sites_formatting_is_unchanged_by_the_heading_option():
    text = "# X review\n\n**General**\nBody.\n\n### Bonus Name\n- **A**: b\n"
    plain, _, flags = gdocs.parse_markdown(text)
    assert plain.split("\n")[5] == "Bonus Name"
    para, _ = gdocs._structure_requests(plain, flags, gdocs.extract_h3_headers(text))
    assert not any(r.get("updateParagraphStyle", {}).get("paragraphStyle", {})
                   .get("namedStyleType", "").startswith("HEADING") for r in para)
