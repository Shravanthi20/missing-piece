/**
 * Short notification chimes made with the Web Audio API (no audio files). "ping" is a soft
 * two-note rise for good news and updates; "alert" is a brighter three-note rise for things that
 * need someone. Muted when localStorage "mp-sound" is "off" (shared by the Live view's frames).
 * Browsers only allow sound after the person has clicked somewhere on the page.
 */
let ctx = null;

export function soundOn() {
  try {
    return localStorage.getItem("mp-sound") !== "off";
  } catch {
    return true;
  }
}

export function setSound(on) {
  try {
    localStorage.setItem("mp-sound", on ? "on" : "off");
  } catch {
    /* private mode: stays on for this page */
  }
}

const NOTES = {
  ping: [880, 1318.5],
  alert: [659.3, 987.8, 1318.5],
};

export function chime(kind = "ping") {
  if (!soundOn()) return;
  try {
    ctx = ctx || new (window.AudioContext || window.webkitAudioContext)();
    if (ctx.state === "suspended") ctx.resume();
    const start = ctx.currentTime + 0.01;
    const loud = kind === "alert" ? 0.12 : 0.08;
    (NOTES[kind] || NOTES.ping).forEach((freq, i) => {
      const t0 = start + i * 0.11;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.0001, t0);
      gain.gain.exponentialRampToValueAtTime(loud, t0 + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.32);
      osc.connect(gain).connect(ctx.destination);
      osc.start(t0);
      osc.stop(t0 + 0.34);
    });
  } catch {
    /* no audio available: the toast still shows */
  }
}
