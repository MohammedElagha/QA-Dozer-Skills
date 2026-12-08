"""Money helpers. All amounts are integer cents."""


def percent_of(cents: int, percent: int) -> int:
    """percent% of cents, rounded down to the cent."""
    return cents * percent // 100


def fmt(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}${cents // 100}.{cents % 100:02d}"
