"""The two statistics checks (docs/detection.md, batch 3b). Like the rules, they read
only the cached transactions, never the answer key.

- **Amount spike:** a charge far above the vendor's usual amount. The usual amount is
  the median of the vendor's other charges, and the spread their median absolute
  deviation, so the spike itself (or a second one) doesn't hide in the average.
- **Unusual combination:** an Isolation Forest over every charge, on three features:
  the amount against the vendor's usual one, how rare the transaction's type is for
  the vendor (a card expense from a vendor that sends bills), and how rare a weekend
  is for it. Fixed seed, so the same cache always gives the same flags."""

import math
import statistics
from collections.abc import Iterator
from dataclasses import dataclass

from app.detection.catalog import Limits
from app.detection.rows import Book, Hit, Row
from app.detection.rules.checks import money

# The median absolute deviation times this estimates the standard deviation.
MAD_TO_SD = 1.4826


@dataclass(frozen=True)
class Usual:
    """A vendor's usual charge, from its other charges."""

    count: int
    median: float
    spread: float  # robust standard deviation; 0 when the amounts never vary
    other_kind: float  # share of the other charges of another type (Bill or Expense)
    weekend: float  # share of the other charges at weekends


def usual(book: Book, row: Row) -> Usual | None:
    others = book.others(row)
    if not others:
        return None
    amounts = [float(r.amount) for r in others]
    median = statistics.median(amounts)
    mad = statistics.median(abs(a - median) for a in amounts)
    return Usual(
        count=len(others),
        median=median,
        spread=mad * MAD_TO_SD,
        other_kind=sum(r.kind != row.kind for r in others) / len(others),
        weekend=sum(r.weekend for r in others) / len(others),
    )


def _times(amount: float, median: float) -> str:
    return f"{amount / median:.1f} times"


def amount_spike(book: Book, limits: Limits) -> Iterator[Hit]:
    """A charge at least 3 times the vendor's usual amount and well outside its spread
    (z-score). Both are needed: payroll hardly varies, so the December bonus has a
    high z-score at only 1.4 times the usual run."""
    for row in book.charges:
        u = usual(book, row)
        if u is None or u.count < limits.stats_min_history or u.median <= 0:
            continue
        amount = float(row.amount)
        ratio = amount / u.median
        z = (amount - u.median) / u.spread if u.spread else math.inf
        if ratio >= limits.spike_ratio and z >= limits.spike_z:
            yield Hit(
                "amount_spike",
                row,
                f"{money(row.amount)} is {_times(amount, u.median)} {row.party}'s usual "
                f"{money(u.median)} (the median of its other {u.count} charges).",
                details={
                    "usual": f"{u.median:.2f}",
                    "ratio": round(ratio, 2),
                    "z_score": round(z, 1) if math.isfinite(z) else None,
                    "history": u.count,
                },
            )


def features(u: Usual, row: Row) -> list[float]:
    return [
        math.log(float(row.amount) / u.median),
        u.other_kind,
        (1 - u.weekend) if row.weekend else 0.0,
    ]


def _describe(u: Usual, row: Row) -> str:
    if row.kind == "Bill":
        what, usual_kind = "a bill", "expenses"
    else:
        what = "a card expense" if row.method == "Card" else "an expense"
        usual_kind = "bills"
    parts = []
    if u.other_kind >= 0.5:
        parts.append(
            f"{what} from {row.party}, which otherwise sends {usual_kind} "
            f"({u.other_kind:.0%} of its other {u.count} charges)"
        )
    else:
        parts.append(f"{what} from {row.party}")
    ratio = float(row.amount) / u.median
    if ratio >= 1.5 or ratio <= 0.5:
        parts.append(f"at {_times(float(row.amount), u.median)} its usual {money(u.median)}")
    if row.weekend and u.weekend <= 0.5:
        parts.append("on a weekend")
    text = ", ".join(parts)
    return text[0].upper() + text[1:] + ". An unusual mix for this vendor: check it with them."


def unusual_combination(book: Book, limits: Limits) -> Iterator[Hit]:
    """The charges an Isolation Forest finds easiest to separate from the rest."""
    from sklearn.ensemble import IsolationForest  # loaded only when a scan runs

    rows, usuals, x = [], [], []
    for row in book.charges:
        u = usual(book, row)
        if u is None or u.count < limits.stats_min_history or u.median <= 0:
            continue
        rows.append(row)
        usuals.append(u)
        x.append(features(u, row))
    if len(x) < limits.forest_min_rows:
        return
    forest = IsolationForest(n_estimators=limits.forest_trees, random_state=limits.forest_seed)
    scores = forest.fit(x).score_samples(x)
    for row, u, score in zip(rows, usuals, scores, strict=True):
        if score <= limits.forest_cutoff:
            yield Hit(
                "unusual_combination",
                row,
                _describe(u, row),
                details={
                    "score": round(float(score), 3),
                    "usual": f"{u.median:.2f}",
                    "other_type_share": round(u.other_kind, 2),
                    "history": u.count,
                },
            )


STATS = {
    "amount_spike": amount_spike,
    "unusual_combination": unusual_combination,
}
