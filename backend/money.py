"""Money as shown anywhere in the app: rupees, Indian digit grouping, no paise (₹8,375; ₹1,25,000)."""


def whole_rupees(v: float) -> int:
    """Whole rupees, half a rupee or more rounding up (Python's round() would round 0.5 to even)."""
    x = float(v or 0)
    n = int(abs(x) + 0.5 + 1e-9)
    return -n if x < 0 else n


def inr(v: float) -> str:
    n = whole_rupees(v)
    sign, n = ("-" if n < 0 else ""), abs(n)
    s = str(n)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups) + "," + tail
    return f"{sign}₹{s}"
