"""
Make the synthetic demand history the lending-risk model learns from.

Two years of daily parts demand (units fitted per day) for every part number at the three stores,
written to demand_history.csv (only days with demand; a missing row means 0 that day).

What is built into it, so the model has something real to find:
  * each part has its own everyday rate (oil filters often, alternators rarely), and popular
    cars (Toyota) need parts more often than rare ones (Subaru)
  * stores differ in size (Downtown busiest, Westside quietest)
  * seasons: batteries and cooling parts in the Indian summer, brakes and struts in the monsoon,
    oil changes before the festive months
  * weekdays: Saturday busiest, Sunday nearly shut
  * a slow growth of about 6% a year
  * a Ford taxi fleet that started servicing at Westside (Store C) in March 2025: from then on
    Ford parts sell twice as fast there, and Ford brake parts (taxis wear brakes) twelve times
  * day-to-day noise wider than a plain Poisson (a gamma-Poisson day effect), as real demand is

Run from backend/:  python -m lend_risk.make_data
It is seeded, so the same file comes out every time.
"""
import csv
import math
import random
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).with_name("demand_history.csv")
START, DAYS = date(2024, 12, 1), 730  # 1 Dec 2024 .. 30 Nov 2026
SEED = 7

# Per part number, at the busiest store, on an average weekday (units a day)
BASE = {
    "oil filter": 0.30, "engine oil": 0.30, "brake pads": 0.18, "brake rotors": 0.09,
    "battery": 0.10, "strut assembly": 0.05, "water pump": 0.035, "alternator": 0.03,
}
MAKE = {"TOY": 1.3, "HON": 1.0, "FRD": 0.7, "CAM": 0.9, "SUB": 0.5}
STORE = {1: 1.0, 2: 0.85, 3: 0.7}
WEEKDAY = [1.1, 1.0, 1.0, 1.0, 1.05, 1.25, 0.35]  # Monday .. Sunday
SUMMER, MONSOON = {4, 5, 6}, {6, 7, 8, 9}
FLEET_STORE, FLEET_MAKE, FLEET_FROM, FLEET_X, FLEET_BRAKES_X = 3, "FRD", date(2025, 3, 1), 2.0, 12.0
DAY_SHAPE = 1.5  # gamma day effect: smaller = burstier

PARTS = {
    "TOY-WP-2021": "water pump", "TOY-BP-2021": "brake pads", "TOY-BR-2021": "brake rotors",
    "TOY-OF-2021": "oil filter", "TOY-EO-2021": "engine oil", "TOY-ALT-2021": "alternator",
    "TOY-BAT-2021": "battery", "TOY-STR-2021": "strut assembly",
    "TOY-WP-2015": "water pump", "TOY-BP-2015": "brake pads", "TOY-BR-2015": "brake rotors",
    "HON-WP-2020": "water pump", "HON-BP-2020": "brake pads", "HON-BR-2020": "brake rotors",
    "HON-OF-2020": "oil filter", "HON-EO-2020": "engine oil", "HON-ALT-2020": "alternator",
    "FRD-WP-2020": "water pump", "FRD-BP-2020": "brake pads", "FRD-BR-2020": "brake rotors",
    "FRD-OF-2020": "oil filter", "FRD-EO-2020": "engine oil", "FRD-BAT-2020": "battery",
    "CAM-WP-2021": "water pump", "CAM-BP-2021": "brake pads", "CAM-BR-2021": "brake rotors",
    "CAM-OF-2021": "oil filter",
    "SUB-WP-2021": "water pump", "SUB-BP-2021": "brake pads", "SUB-STR-2021": "strut assembly",
    "SUB-ALT-2021": "alternator",
}


def season(category: str, month: int) -> float:
    if category == "battery":
        return 1.4 if month in SUMMER else 1.2 if month in (12, 1) else 0.9
    if category in ("water pump", "alternator"):
        return 1.35 if month in SUMMER else 0.9
    if category in ("brake pads", "brake rotors", "strut assembly"):
        return 1.3 if month in MONSOON else 0.88
    if category in ("oil filter", "engine oil"):
        return 1.25 if month in (10, 11) else 0.95
    return 1.0


def rate(store: int, part_no: str, day: date) -> float:
    category = PARTS[part_no]
    r = BASE[category] * MAKE[part_no[:3]] * STORE[store]
    if part_no.endswith("2015"):
        r *= 0.8  # older cars: fewer still on the road
    if store == FLEET_STORE and part_no.startswith(FLEET_MAKE) and day >= FLEET_FROM:
        r *= FLEET_BRAKES_X if category in ("brake pads", "brake rotors") else FLEET_X
    r *= season(category, day.month) * WEEKDAY[day.weekday()]
    return r * (1.06 ** ((day - START).days / 365))


def poisson(rng: random.Random, lam: float) -> int:
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def main() -> None:
    rng = random.Random(SEED)
    rows = 0
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "store_id", "part_no", "category", "units"])
        for d in range(DAYS):
            day = START + timedelta(days=d)
            for store in STORE:
                for part_no, category in PARTS.items():
                    lam = rate(store, part_no, day) * rng.gammavariate(DAY_SHAPE, 1 / DAY_SHAPE)
                    units = poisson(rng, lam)
                    if units:
                        w.writerow([day.isoformat(), store, part_no, category, units])
                        rows += 1
    print(f"wrote {rows} rows to {OUT.name} ({START} .. {START + timedelta(days=DAYS - 1)})")


if __name__ == "__main__":
    main()
