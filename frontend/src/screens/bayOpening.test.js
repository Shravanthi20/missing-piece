// Run with: npm test   (Node's own test runner, nothing to install)
import test from "node:test";
import assert from "node:assert/strict";
import { bayOpening, bayWords } from "./bayOpening.js";

const NOW = new Date("2026-12-08T10:18:00").getTime();
const iso = (hhmm) => `2026-12-08T${hhmm}:00`;
const t = (text, vars = {}) => text.replace(/\{(\w+)\}/g, (_, k) => String(vars[k]));
const fmt = (v) => v.slice(11, 16);
const job = (bay_id, start, end, extra = {}) => ({ ro_id: 4524, customer: "Emma", label: "Brake pads", bay_id, start: iso(start), end: iso(end), ...extra });

test("a job starting within 60 minutes: that car is drawn pulling in, with a countdown", () => {
  const o = bayOpening([job(1, "11:00", "12:00"), job(1, "13:00", "14:00", { customer: "Liam" })], 1, NOW);
  assert.equal(o.kind, "next");
  assert.equal(o.job.customer, "Emma");
  assert.equal(o.minutes, 42);
  assert.deepEqual(bayWords(o, { t, fmt }), { main: "Next: Emma · Brake pads · pulls in 11:00", sub: "in 42 min" });
  assert.deepEqual(bayWords(o, { t, fmt }, true), { main: "Next: Emma · 11:00", sub: "in 42 min" });
});

test("a gap of 60 minutes or more: open until the next job, ready for a walk-in", () => {
  const o = bayOpening([job(1, "11:18", "12:00"), job(2, "10:30", "11:00")], 1, NOW);
  assert.deepEqual(o, { kind: "open", until: iso("11:18") });
  assert.equal(bayWords(o, { t, fmt }).main, "Open until 11:18 · ready for a walk-in");
  assert.equal(bayWords(o, { t, fmt }, true).main, "Open until 11:18 · walk-in");
});

test("nothing planned in the bay (finished or other bays' jobs only): open, ready for a walk-in", () => {
  const jobs = [job(1, "08:00", "09:00"), job(1, "10:30", "11:00", { done_at: iso("10:10") }), job(2, "10:30", "11:00")];
  const o = bayOpening(jobs, 1, NOW);
  assert.deepEqual(o, { kind: "open", until: null });
  assert.equal(bayWords(o, { t, fmt }).main, "Open · ready for a walk-in");
  assert.equal(bayWords(o, { t, fmt }, true).main, "Open · walk-in");
});

test("a job due now but not in yet: still the next car, pulling in now", () => {
  const o = bayOpening([job(1, "10:15", "11:15")], 1, NOW);
  assert.equal(o.kind, "next");
  assert.equal(o.minutes, 0);
  assert.equal(bayWords(o, { t, fmt }).sub, "now");
});
