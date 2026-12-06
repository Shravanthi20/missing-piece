/**
 * Shop words for what the plan already says. An op code is a short code for the job type
 * ("brake job" -> BRK), the way a repair-order line shows it.
 */
const OPS = {
  "brake job": "BRK",
  "oil change": "LOF",
  "battery replacement": "BAT",
  "suspension repair": "SUS",
  "water pump": "WPR",
  "water pump replacement": "WPR",
  alternator: "ALT",
  "alternator replacement": "ALT",
  battery: "BAT",
  "brake pads": "PAD",
  "brake rotors": "ROT",
  strut: "STR",
  "front strut": "STR",
  "strut assembly": "STR",
};

export function opCode(label = "") {
  const k = String(label).toLowerCase().trim();
  return OPS[k] || k.replace(/[^a-z]/g, "").slice(0, 3).toUpperCase() || "GEN";
}

/** A pickup against its promise: "15 min early", "1 h 20 min late" or "on time", with the minutes (+ = late). */
export function slack(pickupIso, promisedIso) {
  if (!pickupIso || !promisedIso) return { text: "", tone: "", minutes: 0 };
  const m = Math.round((new Date(pickupIso) - new Date(promisedIso)) / 60000);
  if (Math.abs(m) < 5) return { text: "on time", tone: "ok", minutes: 0 };
  const a = Math.abs(m);
  const h = Math.floor(a / 60);
  const r = a % 60;
  const span = h ? `${h} h${r ? ` ${r} min` : ""}` : `${r} min`;
  return m > 0 ? { text: `${span} late`, tone: "late", minutes: m } : { text: `${span} early`, tone: "early", minutes: m };
}
