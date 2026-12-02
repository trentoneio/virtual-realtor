from collections.abc import Iterator
from dataclasses import dataclass, field

from realtor.domain.criteria import (
    CRITERION_LABELS,
    Criteria,
    Direction,
    Mode,
    NumericCriterion,
)
from realtor.domain.listing import Listing
from realtor.domain.payment import PaymentEstimate

_NUMERIC_FIELDS = (
    "price",
    "monthly_payment",
    "beds",
    "baths",
    "sqft",
    "lot_sqft",
    "year_built",
    "stories",
    "parking_spaces",
    "max_hoa",
)


# Equal homes: the cheaper one gets a slight edge on top of the fit.
# When an edge can apply, the fit is scaled to FIT_SHARE of 100.
FIT_SHARE = 0.98
PRICE_EDGE_POINTS = 2.0
PRICE_EDGE_SPAN = 0.20  # full edge at this fraction under the reference
PRICE_EDGE_KEY = "price_edge"


@dataclass
class BreakdownItem:
    key: str
    label: str
    value: float | str | None
    sub_score: float | None
    weight: int
    ignored: bool
    mode: str = Mode.preference.value  # or "bonus" for the price edge
    failed: bool = False  # known value violating a dealbreaker


@dataclass
class ScoreResult:
    passed: bool
    score: float | None
    breakdown: list[BreakdownItem] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def sub_score(value: float, ideal: float, still_ok: float, direction: Direction) -> float:
    """1.0 at or beyond ideal, linear down to 0.0 at still_ok, 0.0 beyond."""
    good_side = value <= ideal if direction == Direction.lower else value >= ideal
    if good_side:
        return 1.0
    if ideal == still_ok:
        return 0.0
    if direction == Direction.lower:
        s = (still_ok - value) / (still_ok - ideal)
    else:
        s = (value - still_ok) / (ideal - still_ok)
    return min(max(s, 0.0), 1.0)


@dataclass
class _Check:
    key: str
    label: str
    mode: Mode
    importance: int
    value: float | str | None  # None when unknown
    score: float | None  # sub-score when known
    failed: bool  # known value violating a dealbreaker
    commute: bool = False


def _numeric_value(
    name: str, listing: Listing, payment: PaymentEstimate | None
) -> float | None:
    if name == "price":
        return listing.price if listing.price and listing.price > 0 else None
    if name == "monthly_payment":
        return payment.total if payment is not None else None
    if name == "max_hoa":
        return listing.hoa_monthly
    return getattr(listing, name)


def _numeric_check(
    key: str, label: str, c: NumericCriterion, value: float | None, commute: bool = False
) -> _Check:
    score = failed = None
    if value is not None:
        if c.mode == Mode.preference:
            score = sub_score(value, c.ideal, c.still_ok, c.direction)
        elif c.mode == Mode.dealbreaker:
            if c.direction == Direction.lower:
                failed = value > c.still_ok
            else:
                failed = value < c.still_ok
    return _Check(key, label, c.mode, c.importance, value, score, bool(failed), commute)


def _binary_check(
    key: str, label: str, mode: Mode, importance: int, satisfied: bool | None
) -> _Check:
    value = None if satisfied is None else ("yes" if satisfied else "no")
    score = None
    if satisfied is not None and mode == Mode.preference:
        score = 1.0 if satisfied else 0.0
    failed = satisfied is False and mode == Mode.dealbreaker
    return _Check(key, label, mode, importance, value, score, failed)


def _checks(
    listing: Listing,
    criteria: Criteria,
    payment: PaymentEstimate | None,
    commute_minutes: dict[str, float | None],
) -> Iterator[_Check]:
    for name in _NUMERIC_FIELDS:
        c: NumericCriterion = getattr(criteria, name)
        if c.mode != Mode.ignore:
            yield _numeric_check(
                name, CRITERION_LABELS[name], c, _numeric_value(name, listing, payment)
            )

    ht = criteria.home_type
    if ht.mode != Mode.ignore and ht.accepted:
        satisfied = None if listing.home_type is None else listing.home_type in ht.accepted
        check = _binary_check("home_type", CRITERION_LABELS["home_type"], ht.mode, ht.importance, satisfied)
        if listing.home_type is not None:
            check.value = listing.home_type.value
        yield check

    for cm in criteria.commutes:
        if cm.criterion.mode != Mode.ignore:
            yield _numeric_check(
                f"commute:{cm.label}",
                f"Commute ({cm.label})",
                cm.criterion,
                commute_minutes.get(cm.label),
                commute=True,
            )

    description = (listing.description or "").lower()
    for kw in criteria.keywords:
        satisfied = (kw.keyword.lower() in description) if description else None
        yield _binary_check(
            f"keyword:{kw.keyword}", f"Feature: {kw.keyword}", kw.mode, kw.importance, satisfied
        )


def price_edge(listing: Listing, criteria: Criteria) -> float | None:
    """Bonus points (0-2) for a price under the reference.

    The reference is `ideal` for a price preference and `still_ok` for a
    price dealbreaker; the full edge applies at PRICE_EDGE_SPAN or more
    under it. None when the search's price criterion allows no edge
    (price ignored); 0 when the listing's price is unknown, so such a
    home is scaled like the others but never outranks a priced one.
    """
    c = criteria.price
    if c.mode == Mode.ignore or c.direction != Direction.lower:
        return None
    reference = c.ideal if c.mode == Mode.preference else c.still_ok
    if reference is None or reference <= 0:
        return None
    price = _numeric_value("price", listing, None)
    if price is None:
        return 0.0
    share = (reference - price) / (PRICE_EDGE_SPAN * reference)
    return PRICE_EDGE_POINTS * min(max(share, 0.0), 1.0)


def passes_known_dealbreakers(
    listing: Listing, criteria: Criteria, payment: PaymentEstimate | None
) -> bool:
    """True unless a non-commute dealbreaker with a known value fails."""
    return not any(
        chk.failed
        for chk in _checks(listing, criteria, payment, {})
        if not chk.commute
    )


def score_listing(
    listing: Listing,
    criteria: Criteria,
    payment: PaymentEstimate | None,
    commute_minutes: dict[str, float | None],
) -> ScoreResult:
    passed = True
    breakdown: list[BreakdownItem] = []
    notes: list[str] = []
    weighted = total_weight = 0.0

    for chk in _checks(listing, criteria, payment, commute_minutes):
        missing = chk.value is None
        if chk.mode == Mode.dealbreaker:
            if chk.failed:
                passed = False
            if missing:
                notes.append(f"⚠ Couldn't verify dealbreaker: {chk.label}")
            breakdown.append(
                BreakdownItem(
                    chk.key,
                    chk.label,
                    chk.value,
                    None,
                    0,
                    missing,
                    mode=Mode.dealbreaker.value,
                    failed=chk.failed,
                )
            )
            continue

        if missing:
            notes.append(f"⚠ {chk.label} not listed: ignored in this score")
        else:
            weighted += chk.importance * chk.score
            total_weight += chk.importance
        breakdown.append(
            BreakdownItem(chk.key, chk.label, chk.value, chk.score, chk.importance, missing)
        )

    score = None
    if total_weight:
        edge = price_edge(listing, criteria)
        if edge is None:
            # No edge can apply (price ignored): fit alone.
            score = 100 * weighted / total_weight
        else:
            # 98 * x / w rather than 0.98 * (100 * x / w): fewer float
            # errors.
            score = 100 * FIT_SHARE * weighted / total_weight + edge
            shown = round(edge, 1)
            if shown > 0:  # no "+0.0" row at or above the reference
                breakdown.append(
                    BreakdownItem(
                        PRICE_EDGE_KEY,
                        "Price edge",
                        shown,
                        None,
                        0,
                        False,
                        mode="bonus",
                    )
                )
        score = round(score, 1)
    return ScoreResult(passed, score, breakdown, list(dict.fromkeys(notes)))
