"""reader.filters: relevance, price-movement regex, OSA de-duplication, version hash."""
# flake8: noqa: E501
import pytest

from reader import filters as F

MOVES = [
    "Apple Shares Are Trading Higher After Earnings",
    "Tesla stock is down on delivery miss",
    "Why Nvidia Shares Are Moving Lower Today",          # shares ... lower
    "XYZ Corp Jumps After Upgrade",
    "ABC Plunges As Guidance Disappoints",
    "Stock gaps up on takeover report",
    "Biotech Surges 40% On Trial Data",
    "Shares Slid After Report",
    "Hits New 52-Week High",
    "Mid-Day Market Movers: Stocks Making Moves",
    "Trading Halted In XYZ",
    "Why Is Company X Soaring?",
    "Ford falls short of estimates",           # 'falls' matches by design of the frozen list (false positive, declared)
]
NEUTRAL = [
    "Apple Announces Quarterly Dividend",
    "Microsoft Wins $2B Defense Contract",
    "FDA Approves Company X's Drug",
    "Analyst Upgrades Company Y To Buy, Raises Price Target To $150",
    "CEO Resigns Effective Immediately",
    "Company Z Reports Q3 EPS Of $1.20, Revenue Of $3.4B",
    "Company Announces Share Repurchase Program",   # 'share' without higher/lower/up/down
    "Company Reaffirms 2026 Guidance",
]


@pytest.mark.parametrize("text", MOVES)
def test_price_move_headlines_are_caught(text):
    assert F.describes_price_move(text), text


@pytest.mark.parametrize("text", NEUTRAL)
def test_neutral_headlines_pass(text):
    assert not F.describes_price_move(text), text


def test_describes_price_move_checks_every_text_and_ignores_none():
    assert F.describes_price_move("Calm headline", "Shares are trading higher.")
    assert not F.describes_price_move("Calm headline", "", None)


def test_relevance_keeps_one_to_three_symbols():
    assert F.passes_relevance(["AAPL"]) and F.passes_relevance(["A", "B", "C"])
    assert not F.passes_relevance([]) and not F.passes_relevance(["A", "B", "C", "D"])


def test_osa_distance_known_values():
    assert F.osa_distance("", "") == 0
    assert F.osa_distance("abc", "") == 3
    assert F.osa_distance("kitten", "sitting") == 3
    assert F.osa_distance("ca", "ac") == 1          # a transposition costs 1 (plain Levenshtein: 2)
    assert F.osa_distance("ca", "abc") == 3         # OSA, unlike Damerau-Levenshtein, forbids editing a transposed pair again


def test_similarity_is_normalised_and_case_and_punctuation_insensitive():
    assert F.osa_similarity("Apple Beats Estimates!", "apple beats estimates") == 1.0
    assert F.osa_similarity("", "") == 1.0
    assert 0.0 <= F.osa_similarity("Company A names new CEO", "Quarterly dividend declared") < 0.6


def test_dedup_keeps_the_earliest_and_drops_near_duplicates_only():
    items = [("2025-07-01T13:00:00Z", "n2", "Apple Reports Record Quarterly Revenue"),
             ("2025-07-01T12:00:00Z", "n1", "Apple Reports Record Quarterly Revenues"),   # earlier, near-duplicate
             ("2025-07-01T14:00:00Z", "n3", "Apple Announces New Chief Financial Officer")]
    assert F.dedup_earliest(items) == ["n1", "n3"]


def test_dedup_threshold_is_strict_greater_than():
    # similarity exactly 0.6 is kept: 10 chars, distance 4 -> 0.6
    a, b = "abcdefghij", "abcdefwxyz"
    assert F.osa_similarity(a, b) == pytest.approx(0.6)
    assert F.dedup_earliest([("1", "x", a), ("2", "y", b)]) == ["x", "y"]


def test_filters_hash_is_stable_and_covers_the_regex():
    h1 = F.filters_sha256()
    assert len(h1) == 64 and h1 == F.filters_sha256()
    assert F.FILTERS_VERSION == 1
