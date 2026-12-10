"""Company rules every normal row follows. The tests check the output against these."""

from .config import ADAEZE, APPROVAL_LIMIT, DANIEL, MARCUS, OPS_CATEGORIES, OPS_LIMIT, SPLIT_BAND


def approvers(category: str, cents: int) -> tuple[str, ...]:
    """FIN-01 approvers for money going out. Payroll: Adaeze reviews, Daniel approves (FIN-07)."""
    if category == "Payroll" or cents > APPROVAL_LIMIT:
        return (ADAEZE, DANIEL)
    if category in OPS_CATEGORIES and cents <= OPS_LIMIT:
        return (MARCUS,)
    return (ADAEZE,)


def is_round(cents: int) -> bool:
    """A round amount is a whole multiple of $100."""
    return cents % 10_000 == 0


def in_split_band(cents: int) -> bool:
    return SPLIT_BAND[0] <= cents < SPLIT_BAND[1]
