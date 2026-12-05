"""Money as shown anywhere in the app: rupees, Indian digit grouping, no paise (₹8,375; ₹1,25,000)."""


def inr(v: float) -> str:
    n = int(round(float(v or 0)))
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
