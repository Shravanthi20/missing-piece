/**
 * What an empty bay on the floor shows, read only from the plan: never a bare "Free".
 *
 *   - its next planned job starts within SOON_MIN minutes: that car, faded, pulling in ("next")
 *   - the gap to its next job is SOON_MIN minutes or more, or nothing is planned: open for a walk-in ("open")
 *
 * Plain JavaScript (no JSX) so it can be tested with Node's own test runner: npm test (node --test src/screens/bayOpening.test.js)
 */
export const SOON_MIN = 60;

const ms = (iso) => (iso ? new Date(iso).getTime() : NaN);

/** { kind: "next", job, minutes } | { kind: "open", until: iso | null } */
export function bayOpening(jobs, bayId, now) {
  const ahead = (jobs || [])
    .filter((j) => j.bay_id === bayId && !j.done_at && j.start && ms(j.end) > now)
    .sort((a, b) => ms(a.start) - ms(b.start));
  const next = ahead[0];
  if (!next) return { kind: "open", until: null };
  const minutes = Math.max(0, Math.ceil((ms(next.start) - now) / 60000));
  return minutes < SOON_MIN ? { kind: "next", job: next, minutes } : { kind: "open", until: next.start };
}

/**
 * The words for it. `t` translates ("{name}"-style placeholders), `fmt` formats a time, `jobName`
 * names a job type. `short` is the one-line form for the narrow Live-view pane.
 */
export function bayWords(o, { t, fmt, jobName = (x) => x }, short = false) {
  if (o.kind === "next") {
    const name = o.job.customer || `RO ${o.job.ro_id}`;
    const work = o.job.label || jobName(o.job.job_type || "");
    const time = fmt(o.job.start);
    const count = o.minutes > 0 ? t("in {n} min", { n: o.minutes }) : t("now");
    return short
      ? { main: t("Next: {name} · {time}", { name, time }), sub: count }
      : { main: t("Next: {name} · {job} · pulls in {time}", { name, job: work, time }), sub: count };
  }
  if (short) return { main: o.until ? t("Open until {time} · walk-in", { time: fmt(o.until) }) : t("Open · walk-in"), sub: "" };
  return { main: o.until ? t("Open until {time} · ready for a walk-in", { time: fmt(o.until) }) : t("Open · ready for a walk-in"), sub: "" };
}
