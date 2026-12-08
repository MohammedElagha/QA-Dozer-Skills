"""Shipping rules (S1)."""

ZONE_RATES = {"domestic": 500, "international": 1500}


def shipping_cents(weight_g: int, zone: str) -> int:
    if zone not in ZONE_RATES:
        raise ValueError(f"unknown zone {zone}")
    started_kg = max(1, -(-weight_g // 1000))
    return started_kg * ZONE_RATES[zone]
