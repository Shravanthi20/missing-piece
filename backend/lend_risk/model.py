"""
Lending risk: if a sister store lends us a part, how likely is it to run short itself before its
next delivery?

Learned from two years of daily demand (demand_history.csv, see make_data.py). Plain Python, no
extra packages, trained in well under a second the first time it is needed.

The model (a negative-binomial demand forecast):
  * weekday pattern, learned across all stores and parts
  * season per part category and month, learned from the history and pulled towards "no season"
    where there is little data
  * each store's own rate for each part, recent days counting more (half-life 120 days) so a new
    pattern, like a fleet customer, is picked up; a part rarely sold there borrows strength from
    the same kind of part at that store (30 days' worth of prior)
  * how bursty demand is per category, fitted on real 3-day windows (method of moments), so a
    "1.2 expected" can still mean 3 in a bad week

    risk = P(demand before the next delivery > units left after lending)

Next to it, the plain record: in how many of the last 365 such windows would the units left after
lending not have been enough. The manager sees both.
"""
import csv
import math
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

HISTORY = Path(__file__).with_name("demand_history.csv")
HALF_LIFE_DAYS = 120
PRIOR_DAYS = 30
SEASON_PRIOR_UNITS = 20
FIT_WINDOW_DAYS = 3

Key = Tuple[int, str]  # (store_id, part_no)


@dataclass
class History:
    start: date
    days: int
    series: Dict[Key, List[int]]
    category: Dict[str, str]

    def day(self, i: int) -> date:
        return self.start + timedelta(days=i)


@dataclass
class Model:
    start: date
    days: int  # days trained on
    weekday: List[float]
    season: Dict[Tuple[str, int], float]
    rate: Dict[Key, float]  # units a day with weekday and season taken out
    shape: Dict[str, float]  # negative-binomial shape for a FIT_WINDOW_DAYS window, per category
    category: Dict[str, str]
    meta: Dict[str, float] = field(default_factory=dict)

    def mean(self, key: Key, first: date, days: int) -> float:
        cat = self.category[key[1]]
        return sum(self.rate[key] * self.weekday[d.weekday()] * self.season.get((cat, d.month), 1.0)
                   for d in (first + timedelta(days=i) for i in range(days)))

    def p_at_least(self, key: Key, n: int, first: date, days: int) -> float:
        """P(demand over `days` days from `first` >= n)."""
        if n <= 0:
            return 1.0
        mu = self.mean(key, first, days)
        k = self.shape[self.category[key[1]]] * days / FIT_WINDOW_DAYS
        return 1.0 - sum(nb_pmf(y, mu, k) for y in range(n))


def nb_pmf(y: int, mu: float, k: float) -> float:
    """Negative binomial with mean mu and shape k (variance mu + mu^2 / k)."""
    if mu <= 0:
        return 1.0 if y == 0 else 0.0
    return math.exp(math.lgamma(y + k) - math.lgamma(k) - math.lgamma(y + 1)
                    + k * math.log(k / (k + mu)) + y * math.log(mu / (k + mu)))


def load(path: Path = HISTORY) -> History:
    rows = []
    with path.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append((date.fromisoformat(r["date"]), int(r["store_id"]), r["part_no"], r["category"], int(r["units"])))
    start = min(r[0] for r in rows)
    days = (max(r[0] for r in rows) - start).days + 1
    from lend_risk.make_data import PARTS, STORE

    category = dict(PARTS)
    series: Dict[Key, List[int]] = {(s, p): [0] * days for s in STORE for p in PARTS}
    for d, s, p, c, u in rows:
        category[p] = c
        series.setdefault((s, p), [0] * days)[(d - start).days] += u
    return History(start, days, series, category)


def fit(h: History, train_days: Optional[int] = None) -> Model:
    n = train_days or h.days
    keys = list(h.series)
    dates = [h.day(i) for i in range(n)]

    # 1. Weekday pattern, all stores and parts together
    by_wd, count_wd = [0.0] * 7, [0] * 7
    for i, d in enumerate(dates):
        by_wd[d.weekday()] += sum(h.series[k][i] for k in keys)
        count_wd[d.weekday()] += 1
    per_day = [by_wd[w] / max(1, count_wd[w]) for w in range(7)]
    avg = sum(per_day) / 7 or 1.0
    weekday = [v / avg for v in per_day]

    # 2. Season per category and month, pulled towards 1 where the data is thin
    season: Dict[Tuple[str, int], float] = {}
    for cat in set(h.category.values()):
        ks = [k for k in keys if h.category[k[1]] == cat]
        daily = [sum(h.series[k][i] for k in ks) for i in range(n)]
        level = sum(daily[i] / weekday[d.weekday()] for i, d in enumerate(dates)) / n
        for m in range(1, 13):
            idx = [i for i, d in enumerate(dates) if d.month == m]
            seen = sum(daily[i] for i in idx)
            expected = sum(level * weekday[dates[i].weekday()] for i in idx)
            season[(cat, m)] = (seen + SEASON_PRIOR_UNITS) / (expected + SEASON_PRIOR_UNITS)

    def f(key: Key, i: int) -> float:
        return weekday[dates[i].weekday()] * season[(h.category[key[1]], dates[i].month)]

    # 3. Each store's rate for each part: recent days count more, thin series borrow from their category
    weight = [0.5 ** ((n - 1 - i) / HALF_LIFE_DAYS) for i in range(n)]
    raw: Dict[Key, Tuple[float, float]] = {}
    for k in keys:
        raw[k] = (sum(weight[i] * h.series[k][i] for i in range(n)), sum(weight[i] * f(k, i) for i in range(n)))
    pooled: Dict[Tuple[int, str], float] = {}
    for (s, p), (num, den) in raw.items():
        a = pooled.setdefault((s, h.category[p]), [0.0, 0.0])
        a[0] += num
        a[1] += den
    rate = {}
    for (s, p), (num, den) in raw.items():
        a = pooled[(s, h.category[p])]
        prior = a[0] / a[1] if a[1] else 0.0
        rate[(s, p)] = (num + PRIOR_DAYS * prior) / (den + PRIOR_DAYS)

    # 4. How bursty each category is, on real 3-day windows of the last year
    shape: Dict[str, float] = {}
    first = max(0, n - 365)
    for cat in set(h.category.values()):
        a = b = 0.0
        for k in (k for k in keys if h.category[k[1]] == cat):
            for i in range(first, n - FIT_WINDOW_DAYS + 1, FIT_WINDOW_DAYS):
                mu = sum(rate[k] * f(k, j) for j in range(i, i + FIT_WINDOW_DAYS))
                y = sum(h.series[k][i:i + FIT_WINDOW_DAYS])
                a += mu * mu
                b += (y - mu) ** 2 - mu
        shape[cat] = min(50.0, max(0.2, a / b)) if b > 0 else 50.0

    return Model(h.start, n, weekday, season, rate, shape, dict(h.category))


def past_record(h: History, key: Key, need: int, days: int, last: int = 365, end: Optional[int] = None) -> Tuple[int, int]:
    """In how many of the last `last` windows of `days` days demand reached `need` (would have left them short)."""
    end = h.days if end is None else end
    s = h.series.get(key)
    if not s:
        return 0, 0
    starts = range(max(0, end - last - days + 1), end - days + 1)
    short = sum(1 for i in starts if sum(s[i:i + days]) >= need)
    return short, len(starts)


def evaluate(h: History, holdout: int = 90, days: int = FIT_WINDOW_DAYS) -> Dict[str, float]:
    """
    Train on everything but the last `holdout` days, then forecast every store and part for every
    window in the held-out days. Compared, by Brier score (lower is better), with the plain record
    of the year before ("how often were they short in the past"), for leaving 0, 1 or 2 units.
    """
    n = h.days - holdout
    m = fit(h, n)
    sq_model = sq_past = 0.0
    cases = shorts = 0
    buckets: Dict[int, List[float]] = {}
    for key, s in h.series.items():
        for left in (0, 1, 2):
            need = left + 1
            short_before, windows = past_record(h, key, need, days, end=n)
            p_past = short_before / windows if windows else 0.0
            for i in range(n, h.days - days + 1):
                y = sum(s[i:i + days]) >= need
                p = m.p_at_least(key, need, h.day(i), days)
                sq_model += (p - y) ** 2
                sq_past += (p_past - y) ** 2
                cases += 1
                shorts += y
                b = buckets.setdefault(min(9, int(p * 10)), [0, 0, 0.0])
                b[0] += 1
                b[1] += y
                b[2] += p
    return {
        "cases": cases,
        "short_share": round(shorts / cases, 4),
        "brier_model": round(sq_model / cases, 4),
        "brier_past_record": round(sq_past / cases, 4),
        "calibration": [
            {"band": f"{k * 10}-{k * 10 + 10}%", "cases": v[0], "forecast": round(v[2] / v[0], 3), "happened": round(v[1] / v[0], 3)}
            for k, v in sorted(buckets.items())
        ],
    }


_LOCK = threading.Lock()
_CACHE: Dict[str, object] = {}


def trained() -> Tuple[History, Model]:
    with _LOCK:
        if "model" not in _CACHE:
            h = load()
            _CACHE["history"], _CACHE["model"] = h, fit(h)
        return _CACHE["history"], _CACHE["model"]  # type: ignore[return-value]


def assess(store_id: int, store_name: str, part_no: str, free: int, now: datetime,
           days: int, unsafe_at: float) -> Optional[Dict[str, object]]:
    """
    The risk a store takes by lending one of its `free` units of `part_no`. None when the part has
    no demand history at that store.
    """
    try:
        h, m = trained()
    except FileNotFoundError:
        return None
    key = (store_id, part_no)
    if key not in m.rate:
        return None
    left = max(0, free - 1)
    need = left + 1  # demand that would leave them short
    p = m.p_at_least(key, need, now.date(), days)
    short, windows = past_record(h, key, need, days)
    expected = m.mean(key, now.date(), days)
    who = store_name.split(" - ")[0]
    unsafe = p >= unsafe_at
    if left == 0:
        what = f"it would have none left, and expects {expected:.1f} sold in the next {days} days"
    else:
        what = f"{left} left would have to cover about {expected:.1f} sold in the next {days} days"
    # Two numbers, each labelled: the model's chance for this season and weekday, and last year's plain count
    text = (f"Model: {round(p * 100)}% chance {who} runs short before its next delivery ({what}). "
            f"Last year: {short} of {windows} {days}-day spells ran short.")
    return {"p": round(p, 3), "unsafe": unsafe, "left": left, "days": days, "expected": round(expected, 2),
            "past_short": short, "past_windows": windows, "text": text}
