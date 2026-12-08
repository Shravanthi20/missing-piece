import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { AppSetup, RoleBar, SignInError, useMedia, usePwa, useSignedIn, useToast } from "./shell.jsx";
import { LANGS, useT } from "./i18n.jsx";
import { AnimatePresence, motion } from "motion/react";
import { AllInPlace, PartIcon } from "../components/Art.jsx";
import { useBanners, useShopOffset } from "../components/Phone.jsx";
import { shopNowMs } from "../shopClock.js";
import BayDisplay, { AT_BAY, BayCar, FitTick, StatePill, finished, noticeText, pickNow, workOf } from "./TechBay.jsx";

// What the manager chose when no store or supplier has the part
const NO_SOURCE_SUB = {
  send_home: "Car goes home, rebooked when it's found · update by {time}",
  loaner: "Car stays, customer has a loaner · update by {time}",
  call_supplier: "{by} is calling the suppliers · update by {time}",
  escalate: "Asked the manufacturer · update by {time}",
  self: "{by} is getting it another way · update by {time}",
};

function PartRow({ p, onFit }) {
  const { t, part } = useT();
  const [busy, setBusy] = useState(false);
  let sub = "";
  if (p.state === "coming")
    sub = t("From {source}", { source: p.source }) + (p.arrives_at ? ` · ${t("arrives {time}", { time: fmtTime(p.arrives_at) })}` : ` · ${t("time to confirm")}`);
  if (p.state === "waiting_approval" && p.waiting)
    sub =
      p.waiting.kind === "last_unit"
        ? t("{store} has its last one: asking {who}", { store: p.waiting.store, who: p.waiting.who })
        : t("{who} is deciding", { who: p.waiting.who });
  if (p.state === "delivered") sub = t("Delivered to {bay} · {time}", { bay: p.delivered_to, time: fmtTime(p.arrived_at) });
  if (p.fitted) sub = t("Fitted by {name} · {time}", { name: p.fitted_by, time: fmtTime(p.fitted_at) });
  if (p.state === "finding") sub = t("Searching sister stores and suppliers");
  if (p.state === "held")
    sub = t("At {source}, not shipped · {n} min", { source: p.source, n: p.waiting_minutes ?? 0 });

  if (p.state === "ask") sub = t("On our shelf · don't fit it until {customer} says yes", { customer: p.waiting_for });
  if (p.state === "stuck") sub = t("Nobody is getting it yet: tell your manager");
  if ((p.state === "no_source" || p.state === "manager") && p.follow_up)
    sub = t(NO_SOURCE_SUB[p.follow_up.choice] || "No store or supplier has it", { by: p.follow_up.by, time: fmtTime(p.follow_up.due_at) });
  return (
    <li className={`tpart ${p.fitted ? "fitted" : ""}`}>
      <FitTick p={p} busy={busy || !onFit} onFit={async (x, v) => { setBusy(true); await onFit?.(x, v); setBusy(false); }} />
      <span className="tpart-text">
        <strong>
          <PartIcon part={p.category || p.name} size={15} /> {part(p.category || p.name)} {p.part_no && <code className="pno">{p.part_no}</code>}
        </strong>
        {sub && <small>{sub}</small>}
      </span>
      <StatePill p={p} />
    </li>
  );
}


/** "Brake pads are on the way", "Water pump is on the way": sentence case, and the verb agrees. */
export const onTheWay = (name, t) => {
  const text = name ? name.charAt(0).toUpperCase() + name.slice(1).toLowerCase() : "";
  return /s$/i.test(name) ? t("{part} are on the way", { part: text }) : t("{part} is on the way", { part: text });
};
/** What happened to the reported parts: on the shelf here (set aside), or being found. */
function reportMessage(res, cats, t, part) {
  const onShelf = new Set((res?.parts || []).filter((p) => p.state === "on_shelf").map((p) => p.category));
  const inHand = new Set(res?.already_in_hand || []);
  const shelf = cats.filter((c) => onShelf.has(c) && !inHand.has(c));
  const finding = cats.filter((c) => !onShelf.has(c) && !inHand.has(c));
  const msgs = [...inHand].map((c) => t("{part}: Missing Piece is already on it", { part: part(c) }));
  msgs.push(...shelf.map((c) => t("{part} is on the shelf: set aside for this job", { part: part(c) })));
  if (finding.length === 1) msgs.push(t("{part} logged. Missing Piece is finding it", { part: part(finding[0]) }));
  if (finding.length > 1) msgs.push(t("{n} parts logged. Missing Piece is finding them", { n: finding.length }));
  return msgs.join(" · ");
}

/* ------------------------------------------------------------------ voice */

const MAX_SECONDS = 30;

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",")[1] || "");
    r.onerror = () => reject(new Error("Couldn't read the recording"));
    r.readAsDataURL(blob);
  });
}

/** Record from the mic: start() → stop() resolves with { blob, mime }. Stops itself after 30 s. */
function useRecorder(onAutoStop) {
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const rec = useRef(null);
  const timer = useRef(null);
  const analyser = useRef(null); // the live level of the mic, for the waveform
  const audio = useRef(null);

  const cleanup = () => {
    clearInterval(timer.current);
    rec.current?.stream.getTracks().forEach((tr) => tr.stop());
    audio.current?.close().catch(() => {});
    audio.current = null;
    analyser.current = null;
  };
  useEffect(() => cleanup, []);

  async function start() {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("This browser can't record audio");
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"].find(
      (m) => window.MediaRecorder?.isTypeSupported?.(m),
    );
    try {
      const ac = new (window.AudioContext || window.webkitAudioContext)();
      const an = ac.createAnalyser();
      an.fftSize = 256; // bins of about 190 Hz: the bars cover the voice range
      an.smoothingTimeConstant = 0.6;
      ac.createMediaStreamSource(stream).connect(an);
      ac.resume?.(); // created after the mic prompt, so it may start suspended
      audio.current = ac;
      analyser.current = an;
    } catch {
      /* no waveform, the recording still works */
    }
    const mr = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    const chunks = [];
    mr.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    mr.done = new Promise((resolve) => {
      mr.onstop = () => resolve({ blob: new Blob(chunks, { type: mr.mimeType || mime || "audio/webm" }), mime: mr.mimeType || mime || "audio/webm" });
    });
    mr.start();
    rec.current = mr;
    setSeconds(0);
    setRecording(true);
    const t0 = Date.now();
    timer.current = setInterval(() => {
      const s = Math.floor((Date.now() - t0) / 1000);
      setSeconds(s);
      if (s >= MAX_SECONDS) onAutoStop?.();
    }, 250);
  }

  async function stop() {
    const mr = rec.current;
    if (!mr || mr.state === "inactive") return null;
    mr.stop();
    const out = await mr.done;
    cleanup();
    setRecording(false);
    return out;
  }

  return { recording, seconds, start, stop, analyser };
}

/** Bars that follow the voice while recording, and shimmer while the words are being read. */
function Waveform({ analyser, active, thinking }) {
  const ref = useRef(null);
  useEffect(() => {
    if (!active || !ref.current) return undefined;
    const bars = [...ref.current.children];
    const data = new Uint8Array(128);
    const mid = (bars.length - 1) / 2;
    let raf;
    const draw = () => {
      const an = analyser.current;
      if (an) {
        an.getByteFrequencyData(data);
        bars.forEach((b, i) => {
          const v = data[1 + Math.round(Math.abs(i - mid))] / 255;
          b.style.transform = `scaleY(${0.1 + v * 0.9})`;
        });
      }
      raf = requestAnimationFrame(draw);
    };
    draw();
    return () => {
      cancelAnimationFrame(raf);
      bars.forEach((b) => (b.style.transform = ""));
    };
  }, [active, analyser]);
  return (
    <div className={`vwave ${active ? "on" : ""} ${thinking ? "thinking" : ""}`} ref={ref} aria-hidden="true">
      {Array.from({ length: 23 }, (_, i) => <i key={i} style={{ animationDelay: `${(i % 6) * 0.08}s` }} />)}
    </div>
  );
}

const SPEECH_LANGS = [{ code: "unknown", label: "Auto" }, ...LANGS.map((l) => ({ code: l.speech, label: l.label }))];

/**
 * Speak the missing parts. Sarvam turns the clip into text (as said, and in English); the parts
 * named come back as a list. Each part can be approved or re-recorded on its own, or all at once.
 * Approved parts are logged through the same report as a picked part.
 */
function VoicePanel({ job, enabled, hold = false, clip = null, onLogged, notify }) {
  const { t, part, speech } = useT();
  const [lang, setLang] = useState(clip?.lang || speech);
  const [phase, setPhase] = useState("idle"); // idle | recording | thinking | review
  const [heard, setHeard] = useState(null); // { transcript, english, language_code, read_by }
  const [items, setItems] = useState([]); // { key, category, heard, fits, already, status: new|logging|logged }
  const [retryKey, setRetryKey] = useState(null); // re-record one part (null = the whole list)
  const [typed, setTyped] = useState("");
  const noteSent = useRef(false);
  const stopRef = useRef(null);
  const recorder = useRecorder(() => stopRef.current?.());

  const apply = useCallback(
    (res) => {
      const fresh = res.parts.map((p, i) => ({ ...p, key: `${Date.now()}-${i}`, status: "new" }));
      setHeard(res);
      setItems((cur) => {
        if (retryKey == null) return [...cur.filter((x) => x.status === "logged"), ...fresh];
        const at = cur.findIndex((x) => x.key === retryKey);
        if (at < 0) return [...cur, ...fresh];
        const known = new Set(cur.filter((x, i) => i !== at).map((x) => x.category).filter(Boolean));
        return [...cur.slice(0, at), ...fresh.filter((x) => !x.category || !known.has(x.category)), ...cur.slice(at + 1)];
      });
      setRetryKey(null);
      setPhase("review");
      if (!res.parts.length) notify(t("No part heard. Try again and name the part, e.g. “water pump”."), "warn");
    },
    [retryKey, notify, t],
  );

  async function begin(key = null) {
    setRetryKey(key);
    try {
      await recorder.start();
      setPhase("recording");
    } catch (err) {
      notify(err.name === "NotAllowedError" ? t("Allow the microphone to use voice") : err.message, "error");
      setPhase(items.length ? "review" : "idle");
    }
  }

  async function finish() {
    const clip = await recorder.stop();
    if (!clip) return;
    setPhase("thinking");
    try {
      const audio_b64 = await blobToBase64(clip.blob);
      apply(await api.techVoice({ ro_id: job.ro_id, audio_b64, mime: clip.mime, language: lang }));
    } catch (err) {
      notify(err.message, "error");
      setRetryKey(null);
      setPhase(items.length ? "review" : "idle");
    }
  }
  stopRef.current = finish;

  // Hold to speak: recording starts as the sheet opens and stops when the finger lifts
  const held = useRef(hold);
  useEffect(() => {
    if (!hold || !enabled) return undefined;
    const up = () => {
      if (!held.current) return;
      held.current = false;
      stopRef.current?.();
    };
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    begin().then(() => !held.current && stopRef.current?.());
    return () => {
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // A stored recording (the Live view's demo plays one): heard and read exactly like a spoken one
  const clipSent = useRef(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  useEffect(() => {
    if (!clip?.url || clipSent.current === clip.url) return;
    clipSent.current = clip.url; // once per clip, even when an effect runs twice
    (async () => {
      setPhase("thinking");
      try {
        new Audio(clip.url).play().catch(() => {}); // the room hears what Ravi says, where the browser allows it
        const blob = await (await fetch(clip.url)).blob();
        const audio_b64 = await blobToBase64(blob);
        const mime = /^audio\/(webm|ogg|mp4)/.test(blob.type) ? blob.type : "audio/wav";
        const res = await api.techVoice({ ro_id: job.ro_id, audio_b64, mime, language: clip.lang || lang });
        if (alive.current) apply(res);
      } catch (err) {
        if (alive.current) {
          notify(err.message, "error");
          setPhase("idle");
        }
      }
    })();
  }, [clip?.url]); // eslint-disable-line react-hooks/exhaustive-deps

  async function sendTyped(e) {
    e.preventDefault();
    if (!typed.trim()) return;
    setPhase("thinking");
    try {
      apply(await api.techVoice({ ro_id: job.ro_id, text: typed.trim(), language: lang }));
      setTyped("");
    } catch (err) {
      notify(err.message, "error");
      setPhase(items.length ? "review" : "idle");
    }
  }

  const ready = items.filter((x) => x.status === "new" && x.fits && !x.already);

  async function log(list) {
    if (!list.length) return;
    const keys = new Set(list.map((x) => x.key));
    setItems((cur) => cur.map((x) => (keys.has(x.key) ? { ...x, status: "logging" } : x)));
    try {
      const note = noteSent.current ? "" : `${t("Voice note")}: “${heard?.transcript || ""}”`.slice(0, 500);
      const res = await api.techReport(job.ro_id, list.map((x) => x.category), note);
      noteSent.current = true;
      setItems((cur) => cur.map((x) => (keys.has(x.key) ? { ...x, status: "logged" } : x)));
      notify(reportMessage(res, list.map((x) => x.category), t, part), "success");
      onLogged();
    } catch (err) {
      setItems((cur) => cur.map((x) => (keys.has(x.key) ? { ...x, status: "new" } : x)));
      notify(err.message, "error");
    }
  }

  const drop = (key) => setItems((cur) => cur.filter((x) => x.key !== key));
  const allDone = items.length > 0 && items.every((x) => x.status === "logged" || !x.fits || x.already);

  return (
    <div className="voice">
      <div className="voice-langs" role="group" aria-label={t("Language you'll speak")}>
        {SPEECH_LANGS.map((l) => (
          <button key={l.code} className={`chip chip-sm ${lang === l.code ? "on" : ""}`} onClick={() => setLang(l.code)} aria-pressed={lang === l.code}>
            {l.code === "unknown" ? t("Auto-detect") : l.label}
          </button>
        ))}
      </div>

      {phase !== "review" && (
        <div className="voice-stage">
          <Waveform analyser={recorder.analyser} active={phase === "recording"} thinking={phase === "thinking"} />
          <button
            className={`mic ${phase === "recording" ? "on" : ""}`}
            onClick={() => (phase === "recording" ? finish() : begin(retryKey))}
            disabled={!enabled || phase === "thinking"}
            aria-label={phase === "recording" ? t("Stop and send") : t("Start speaking")}
          >
            {phase === "thinking" ? <span className="spinner" /> : phase === "recording" ? <span className="mic-stop" /> : <Icon.Mic width={30} height={30} />}
          </button>
          <p className="voice-hint">
            {!enabled
              ? t("Voice is off: add SARVAM_API_KEY to backend/.env. You can type below instead.")
              : phase === "recording"
                ? `${t(held.current ? "Listening… let go to send" : "Listening… tap to stop")} · 0:${String(recorder.seconds).padStart(2, "0")} / 0:${MAX_SECONDS}`
                : phase === "thinking"
                  ? t("Reading what you said…")
                  : retryKey
                    ? t("Say that part again")
                    : t("Tap and say the parts the car needs, e.g. “water pump is leaking and the battery is dead”")}
          </p>
        </div>
      )}

      {phase === "review" && heard && (
        <div className="voice-heard">
          <small>{t("You said")}</small>
          <p lang={heard.language_code?.slice(0, 2)}>“{heard.transcript}”</p>
          {heard.english && heard.english !== heard.transcript && (
            <p className="voice-en" translate="no">
              <Icon.Globe width={13} height={13} /> {heard.english}
            </p>
          )}
          <small className="voice-by">
            {heard.read_by === "AI"
              ? heard.reader ? t("Parts read by AI ({reader})", { reader: heard.reader }) : t("Parts read by AI")
              : t("Parts read by keyword rules")}
            {heard.language_code && heard.language_code !== "unknown" ? ` · ${heard.language_code}` : ""}
          </small>
          {heard.read_by !== "AI" && heard.why_not_ai && (
            <small className={`voice-why ${heard.guard ? "refused" : ""}`}>
              {t("Why not AI")}: {t(heard.why_not_ai)}
            </small>
          )}
        </div>
      )}

      {items.length > 0 && (
        <ul className="vparts">
          {items.map((x, i) => {
            const bad = !x.category ? t("Not a part we know") : !x.fits ? t("Doesn't fit this car") : x.already ? t("Already reported") : "";
            return (
              <motion.li key={x.key} className={`vpart ${x.status} ${bad ? "bad" : ""}`} initial={{ opacity: 0, scale: 0.7, y: 8 }}
                         animate={{ opacity: 1, scale: 1, y: 0 }} transition={{ type: "spring", stiffness: 480, damping: 22, delay: i * 0.12 }}>
                <span className="vpart-icon"><PartIcon part={x.category || x.heard} size={18} /></span>
                <span className="vpart-text">
                  <strong>{x.category ? part(x.category) : x.heard}</strong>
                  <small>{bad || (x.status === "logged" ? t("Logged") : `“${x.heard}”`)}</small>
                </span>
                {x.status === "logged" ? (
                  <span className="pill pill-ok">
                    <Icon.Check width={12} height={12} /> {t("Logged")}
                  </span>
                ) : (
                  <span className="vpart-actions">
                    <button className="icon-btn" onClick={() => (bad ? drop(x.key) : begin(x.key))} disabled={phase === "recording" || phase === "thinking" || x.status === "logging" || !enabled && !bad} aria-label={bad ? t("Remove") : t("Retry")} title={bad ? t("Remove") : t("Retry")}>
                      {bad ? <Icon.X width={16} height={16} /> : <Icon.Reset width={16} height={16} />}
                    </button>
                    {!bad && (
                      <button className="icon-btn ok" onClick={() => log([x])} disabled={x.status === "logging" || phase === "recording"} aria-label={t("Approve")} title={t("Approve")}>
                        {x.status === "logging" ? <span className="spinner" /> : <Icon.Check width={16} height={16} />}
                      </button>
                    )}
                  </span>
                )}
              </motion.li>
            );
          })}
        </ul>
      )}

      {phase === "review" && (
        <div className="voice-batch">
          {allDone ? (
            <button className="btn btn-secondary btn-block" onClick={() => begin(null)} disabled={!enabled}>
              <Icon.Mic width={16} height={16} /> {t("Add more")}
            </button>
          ) : (
            <>
              <button className="btn btn-secondary" onClick={() => begin(null)} disabled={!enabled}>
                <Icon.Reset width={16} height={16} /> {t("Retry all")}
              </button>
              <button className="btn btn-primary" onClick={() => log(ready)} disabled={!ready.length}>
                <Icon.Check width={16} height={16} /> {t("Approve all")} ({ready.length})
              </button>
            </>
          )}
        </div>
      )}

      <form className="voice-type" onSubmit={sendTyped}>
        <input className="field" placeholder={t("Or type it: “brake pads and oil filter”")} value={typed} onChange={(e) => setTyped(e.target.value)} disabled={phase === "recording" || phase === "thinking"} />
        <button className="btn btn-secondary" disabled={!typed.trim() || phase === "thinking"} aria-label={t("Read it")}>
          <Icon.Send width={16} height={16} />
        </button>
      </form>
    </div>
  );
}

/* ------------------------------------------------------------------ report sheet */

function ReportSheet({ job, startMode, hold, clip, voiceOn, onClose, onSent, notify }) {
  const { t, part, job: jobName } = useT();
  const [mode, setMode] = useState(startMode);
  const [picked, setPicked] = useState([]);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const esc = (e) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  const toggle = (c) => setPicked((p) => (p.includes(c) ? p.filter((x) => x !== c) : [...p, c]));

  async function send() {
    setBusy(true);
    try {
      const res = await api.techReport(job.ro_id, picked, note.trim());
      notify(picked.length ? reportMessage(res, picked, t, part) : t("Sent. Missing Piece is finding the part"), "success");
      onSent();
      onClose();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <div className="sheet tsheet" role="dialog" aria-modal="true" aria-labelledby="report-title" onClick={(e) => e.stopPropagation()}>
        <span className="eyebrow">
          {job.bay} · RO #{job.ro_id} · {jobName(job.job_type)}
        </span>
        <h2 id="report-title">{t("What does the car need?")}</h2>
        <div className="tabs tsheet-tabs" role="tablist">
          <button className={`tab ${mode === "voice" ? "active" : ""}`} onClick={() => setMode("voice")} role="tab" aria-selected={mode === "voice"}>
            <Icon.Mic width={14} height={14} /> {t("Speak")}
          </button>
          <button className={`tab ${mode === "pick" ? "active" : ""}`} onClick={() => setMode("pick")} role="tab" aria-selected={mode === "pick"}>
            <Icon.Wrench width={14} height={14} /> {t("Pick")}
          </button>
        </div>

        {mode === "voice" ? (
          <>
            <VoicePanel job={job} enabled={voiceOn} hold={hold} clip={clip} onLogged={onSent} notify={notify} />
            <div className="sheet-actions">
              <button className="btn btn-secondary" onClick={onClose}>
                {t("Done")}
              </button>
            </div>
          </>
        ) : (
          <>
            <p className="subtle">{t("Fits {vehicle}", { vehicle: job.vehicle })}</p>
            <div className="chips" role="group" aria-label={t("Parts")}>
              {job.catalogue.map((c) => (
                <button key={c} className={`chip ${picked.includes(c) ? "on" : ""}`} onClick={() => toggle(c)} aria-pressed={picked.includes(c)}>
                  {picked.includes(c) && <Icon.Check width={14} height={14} />} {part(c)}
                </button>
              ))}
            </div>
            <label className="field-label" htmlFor="tnote">
              {t("Note")}
            </label>
            <textarea
              id="tnote"
              className="field"
              rows={3}
              placeholder={t("e.g. Water pump leaking at the housing, needs replacing.")}
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
            <div className="sheet-actions">
              <button className="btn btn-secondary" onClick={onClose}>
                {t("Cancel")}
              </button>
              <button className="btn btn-primary" onClick={send} disabled={busy || (!picked.length && !note.trim())}>
                {busy ? <span className="spinner dark" /> : <Icon.Send width={16} height={16} />} {t("Send to Missing Piece")}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

const PROBLEM = {
  wrong: "{part} for {bay} was the wrong part. Don't fit it: Missing Piece is getting another one.",
  damaged: "{part} for {bay} arrived damaged. Don't fit it: Missing Piece is getting another one.",
};

/**
 * Banners for what happens to my jobs: a part on its way, a part reaching the bay ("Water pump
 * delivered to Bay 3"), a part that turned out wrong or damaged.
 */
function useDeliveryPing(data, banner, pwa) {
  // Starts once the jobs have loaded: what is there at first is the starting point, not news
  const loaded = data != null;
  const jobs = data || [];
  const { t, part } = useT();
  const seen = useRef(null);
  const problems = useRef(null);
  const coming = useRef(null);
  useEffect(() => {
    if (!loaded) return;
    const now = jobs.filter((j) => j.problem?.at).map((j) => ({ ...j.problem, bay: j.bay, key: `${j.ro_id}-${j.problem.at}` }));
    if (problems.current) {
      const fresh = now.filter((p) => !problems.current.has(p.key));
      fresh.forEach((p) => banner({ tone: "bad", title: t("Don't fit it"), body: t(PROBLEM[p.problem] || PROBLEM.wrong, { part: part(p.category || p.part_no), bay: p.bay }) }));
    }
    problems.current = new Set(now.map((p) => p.key));
  }, [jobs.map((j) => j.problem?.at || "").join("|"), loaded]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!loaded) return;
    const now = jobs.flatMap((j) => j.parts.filter((p) => p.state === "coming").map((p) => ({ ...p, ro: j.ro_id, key: `${j.ro_id}-${p.part_no}-${p.arrives_at}` })));
    if (coming.current) {
      now.filter((p) => !coming.current.has(p.key)).forEach((p) =>
        banner({ tone: "ok", title: onTheWay(part(p.category || p.name), t),
                 body: [`RO #${p.ro}`, t("From {source}", { source: (p.source || "").split(" - ")[0] }), p.arrives_at && t("arrives {time}", { time: fmtTime(p.arrives_at) })].filter(Boolean).join(" · ") }));
    }
    coming.current = new Set(now.map((p) => p.key));
  }, [jobs.map((j) => j.parts.map((p) => `${p.state}${p.arrives_at || ""}`).join()).join("|"), loaded]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!loaded) return;
    const delivered = jobs.flatMap((j) => j.parts.filter((p) => p.state === "delivered").map((p) => ({ ...p, ro: j.ro_id })));
    const keys = delivered.map((p) => `${p.ro}-${p.part_no}`);
    if (seen.current) {
      const fresh = delivered.filter((p) => !seen.current.has(`${p.ro}-${p.part_no}`));
      fresh.forEach((p) => {
        const msg = t("{part} delivered to {bay}", { part: part(p.category || p.name), bay: p.delivered_to });
        banner({ tone: "ok", title: msg, body: `RO #${p.ro} · ${t("Ready to fit")}` });
        pwa?.local(msg, `RO #${p.ro}`, `part-${p.ro}`);
      });
    }
    seen.current = new Set(keys);
  }, [jobs.map((j) => j.parts.map((p) => p.state).join()).join("|"), loaded]); // eslint-disable-line react-hooks/exhaustive-deps
}

/* ------------------------------------------------------------------ hand over a job */

const REASONS = [
  { code: "other_job", label: "Pulled onto other urgent work" },
  { code: "skill", label: "Needs a skill or tool I don't have" },
  { code: "unwell", label: "Unwell or must leave" },
  { code: "shift_end", label: "End of shift or a long break" },
  { code: "other", label: "Other" },
];

/**
 * Hand over this job or all of them, with a reason. The day is re-planned: each job goes to the
 * best free technician with the skill, who gets everything said and done on it so far. The
 * manager sees the reason. Handing over everything also stops new jobs coming (inactive).
 */
function DropSheet({ job, jobs, onClose, onDone, notify }) {
  const { t, job: jobName } = useT();
  const [scope, setScope] = useState(job ? "one" : "all");
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [inactive, setInactive] = useState(!job);
  const [busy, setBusy] = useState(false);
  const all = scope === "all";
  const needNote = reason === "other" && !note.trim();
  useEffect(() => {
    const esc = (e) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);

  async function send() {
    setBusy(true);
    try {
      const res = await api.techDrop({
        ro_ids: all ? [] : [job.ro_id],
        all,
        reason,
        note: note.trim(),
        go_inactive: all || inactive,
      });
      const names = [...new Set(res.handed_over.map((h) => h.to).filter(Boolean))];
      const nobody = res.handed_over.filter((h) => !h.to).length;
      notify(
        res.handed_over.length === 0
          ? t("You're inactive. No new jobs will come to you.")
          : (names.length ? t("Handed over to {names}", { names: names.join(", ") }) : t("Handed over")) +
              (nobody ? ` · ${t("{n} waiting for the manager to assign", { n: nobody })}` : ""),
        "success",
      );
      onDone(res);
      onClose();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <div className="sheet tsheet" role="dialog" aria-modal="true" aria-labelledby="drop-title" onClick={(e) => e.stopPropagation()}>
        <span className="eyebrow">{t("Hand over")}</span>
        <h2 id="drop-title">{t("Can't carry on?")}</h2>
        <div className="seg" role="radiogroup" aria-label={t("Which jobs")}>
          {job && (
            <button className={`seg-btn ${!all ? "on" : ""}`} role="radio" aria-checked={!all} onClick={() => setScope("one")}>
              {t("This job")}
              <small>
                RO #{job.ro_id} · {jobName(job.job_type)}
              </small>
            </button>
          )}
          <button className={`seg-btn ${all ? "on" : ""}`} role="radio" aria-checked={all} onClick={() => setScope("all")}>
            {t("All my jobs")}
            <small>{t(jobs.length === 1 ? "{n} job" : "{n} jobs", { n: jobs.length })} · {t("and go inactive")}</small>
          </button>
        </div>
        <span className="field-label">{t("Why?")}</span>
        <div className="reasons" role="radiogroup" aria-label={t("Why?")}>
          {REASONS.map((r) => (
            <button key={r.code} className={`chip ${reason === r.code ? "on" : ""}`} role="radio" aria-checked={reason === r.code} onClick={() => setReason(r.code)}>
              {reason === r.code && <Icon.Check width={14} height={14} />} {t(r.label)}
            </button>
          ))}
        </div>
        <label className="field-label" htmlFor="dropnote">
          {reason === "other" ? t("What happened? (needed)") : t("Anything the next technician should know? (optional)")}
        </label>
        <textarea id="dropnote" className="field" rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)}
          placeholder={t("e.g. Wheel is off, caliper bolts loosened, pads not fitted yet.")} />
        {!all && (
          <label className="toggle-row">
            <input type="checkbox" checked={inactive} onChange={(e) => setInactive(e.target.checked)} />
            <span>
              {t("Stop taking new jobs (go inactive)")}
              <small>{t("Switch back on when you're free again.")}</small>
            </span>
          </label>
        )}
        <p className="subtle">{t("The job goes to the best free technician with the skill, with all its notes, parts and messages. Your manager sees the reason.")}</p>
        <div className="sheet-actions">
          <button className="btn btn-secondary" onClick={onClose}>
            {t("Cancel")}
          </button>
          <button className="btn btn-primary" onClick={send} disabled={busy || !reason || needNote}>
            {busy ? <span className="spinner dark" /> : <Icon.Send width={16} height={16} />} {all ? t("Hand over all") : t("Hand over")}
          </button>
        </div>
      </div>
    </div>
  );
}

const KIND_ICON = { handover: "User", note: "Wrench", text: "Phone", chat: "Send", step: "Check" };

/** Everything said and done on a job so far: for the technician who took it over. */
function HistorySheet({ job, onClose }) {
  const { t, job: jobName } = useT();
  const q = usePolling(() => api.jobHistory(job.ro_id), 0, [job.ro_id]);
  useEffect(() => {
    const esc = (e) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  const items = q.data?.items || [];
  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <div className="sheet tsheet" role="dialog" aria-modal="true" aria-labelledby="hist-title" onClick={(e) => e.stopPropagation()}>
        <span className="eyebrow">
          RO #{job.ro_id} · {jobName(job.job_type)} · {job.customer}
        </span>
        <h2 id="hist-title">{t("What happened so far")}</h2>
        {q.loading && <div className="skeleton" style={{ height: 120, borderRadius: 12 }} />}
        {!q.loading && !items.length && <div className="empty">{t("Nothing logged on this job yet.")}</div>}
        <ol className="thist">
          {items.map((it, i) => {
            const I = Icon[KIND_ICON[it.kind]] || Icon.Check;
            return (
              <li key={i} className={`thist-${it.kind}`}>
                <span className="thist-icon" aria-hidden="true">
                  <I width={14} height={14} />
                </span>
                <span>
                  <small>
                    {it.who} · {it.time_text || fmtTime(it.at)}
                  </small>
                  <span>{it.text}</span>
                </span>
              </li>
            );
          })}
        </ol>
        <div className="sheet-actions">
          <button className="btn btn-secondary" onClick={onClose}>
            {t("Done")}
          </button>
        </div>
      </div>
    </div>
  );
}

function JobCard({ job, onReport, onProblem, onHere, onHandOver, onHistory, onFit, onDone }) {
  const { t, part, job: jobName } = useT();
  const [busy, setBusy] = useState(false);
  const piece = job.plan?.jobs?.find((x) => !x.done_at);
  const canFinish = !!(piece && onDone && job.parts.every((p) => p.fitted));
  const report = async (problem) => {
    setBusy(true);
    await onProblem(job, problem);
    setBusy(false);
  };
  const extra = job.parts.filter((p) => p.state !== "on_shelf");
  const stuck = ["finding", "waiting_approval", "stuck", "no_source"].includes(job.stage);
  // A part the manager is getting another way: Ravi says when it reaches the bay
  const gettingIt = job.parts.some((p) => p.state === "manager" || (p.state === "no_source" && p.follow_up && !["send_home", "loaner"].includes(p.follow_up.choice)));
  return (
    <article className={`tjob ${stuck ? "tjob-stuck" : job.stage === "coming" ? "tjob-coming" : ""}`}>
      <div className="tjob-head">
        <span className="tjob-bay">RO #{job.ro_id} · {job.bay}</span>
        <span className="tjob-time">
          <Icon.Clock width={14} height={14} /> {job.done_by_plan ? t("Planned to end {time} · tap Job done", { time: fmtTime(job.pickup_at) })
            : <>{job.delayed ? t("Now") : t("Due")} {fmtTime(job.pickup_at)}</>}
          {job.delayed && <s>{fmtTime(job.promised_at)}</s>}
        </span>
      </div>
      <h3>{workOf(job, { part, job: jobName })}</h3>
      <p className="tjob-car">
        {job.customer} · {job.vehicle}
        {job.vin && <code className="pno">VIN …{job.vin.slice(-8)}</code>}
      </p>
      {job.handover && (
        <button className="tjob-banner info tjob-handover" onClick={() => onHistory(job)}>
          <Icon.User width={16} height={16} />
          <span>
            {t("Handed over by {name} · {reason}", { name: job.handover.from, reason: t(job.handover.reason_label) })}
            {job.handover.note && <em> “{job.handover.note}”</em>}
            <u>{t("See what happened so far")}</u>
          </span>
          {!job.handover.seen && <span className="pill pill-wait">{t("New")}</span>}
        </button>
      )}
      {stuck && job.problem && (
        <div className="tjob-banner">
          <Icon.Alert width={16} height={16} />{" "}
          {t(PROBLEM[job.problem.problem] || PROBLEM.wrong, { part: part(job.problem.category || job.problem.part_no), bay: job.bay })}
        </div>
      )}
      {stuck && !job.problem && (
        <div className="tjob-banner">
          <Icon.Alert width={16} height={16} /> {t("Waiting on a part. Carry on with anything else you can.")}
        </div>
      )}
      {job.skipped && (
        <div className="tjob-banner info">
          <Icon.Alert width={16} height={16} />{" "}
          {t("{by} decided not to go ahead with the {part}. Don't fit it.", { by: job.skipped.by, part: part(job.skipped.parts[0]).toLowerCase() })}
        </div>
      )}
      {canFinish && (
        <button className="btn btn-primary tjob-done" disabled={busy} onClick={async () => { setBusy(true); await onDone(job, piece.idx, true); setBusy(false); }}>
          <Icon.Check width={18} height={18} /> {job.next_with ? t("Done · car goes to {name}", { name: job.next_with.tech }) : t("Job done")}
        </button>
      )}
      {gettingIt && (
        <div className="tjob-problem">
          <span className="subtle">{t("Did the part reach your bay?")}</span>
          <button className="btn btn-secondary" disabled={busy} onClick={async () => { setBusy(true); await onHere(job); setBusy(false); }}>
            {t("It's here")}
          </button>
        </div>
      )}
      {job.stage === "delivered" && extra[0] && !extra.every((p) => p.fitted) && (
        <>
          <div className="tjob-banner ok">
            <Icon.Check width={16} height={16} /> {t("{part} delivered to {bay}. Ready to fit.", { part: part(extra[0].category || extra[0].name), bay: extra[0].delivered_to })}
          </div>
          <div className="tjob-problem tjob-problem-choices">
            <span className="subtle">{t("Something wrong with it?")}</span>
            <div className="tjob-problem-btns">
              <button className="btn btn-secondary" disabled={busy} onClick={() => report("wrong")}>
                {t("Wrong part")}
              </button>
              <button className="btn btn-secondary" disabled={busy} onClick={() => report("damaged")}>
                {t("Damaged")}
              </button>
              <button className="btn btn-secondary" disabled={busy} onClick={() => report("wrong")}>
                {t("Doesn't fit")}
              </button>
            </div>
          </div>
        </>
      )}
      {job.stage === "waiting_customer" && extra[0] && (
        <div className="tjob-banner wait">
          <Icon.Clock width={16} height={16} />{" "}
          {t(extra[0].waiting_minutes == null ? "Waiting for {customer} to approve the {part}. Carry on with the {job}." : "Waiting for {customer} to approve the {part} · {n} min. Carry on with the {job}.", {
            customer: job.customer,
            part: part(extra[0].category || extra[0].name).toLowerCase(),
            n: extra[0].waiting_minutes ?? 0,
            job: jobName(job.job_type).toLowerCase(),
          })}
        </div>
      )}
      {job.stage === "coming" && extra[0] && (
        <div className="tjob-banner ok">
          <Icon.Truck width={16} height={16} /> {t("{part} arrives {time}", { part: part(extra[0].category || extra[0].name), time: extra[0].arrives_at ? fmtTime(extra[0].arrives_at) : t("soon") })}
        </div>
      )}
      {(job.deferred || []).map((d) => (
        <div key={d.category + d.declined_at} className="tjob-banner info">
          <Icon.Alert width={16} height={16} />{" "}
          {d.this_visit
            ? t("{customer} said not now to the {part}. Don't fit it.", { customer: job.customer, part: part(d.category).toLowerCase() })
            : t(d.by === "manager" ? "{part} still due: found on {date}, not done. Mention it to {customer}." : "{part} still due: declined on {date}. Mention it to {customer}.", {
                part: part(d.category),
                date: new Date(d.declined_at).toLocaleDateString(undefined, { day: "numeric", month: "short" }),
                customer: job.customer,
              })}
        </div>
      ))}
      {job.parts.length > 0 && <ul className="tparts">{job.parts.map((p) => <PartRow key={`${p.part_no}-${p.state}`} p={p} onFit={(x, v) => onFit(job, x, v)} />)}</ul>}
      {job.notes.length > 0 && (
        <p className="tjob-note">
          “{job.notes[job.notes.length - 1].text}” <small>{job.notes[job.notes.length - 1].at}</small>
        </p>
      )}
      <div className="tjob-actions">
        <button className="btn btn-secondary" onClick={() => onReport(job, "pick")}>
          <Icon.Wrench width={16} height={16} /> {t("Report a missing part")}
        </button>
        <button className="btn btn-primary mic-btn" onClick={() => onReport(job, "voice")} aria-label={t("Speak the missing parts")} title={t("Speak the missing parts")}>
          <Icon.Mic width={18} height={18} />
        </button>
      </div>
      <div className="tjob-more">
        <button className="btn btn-ghost" onClick={() => onHandOver(job)}>
          <Icon.Reset width={16} height={16} /> {t("Hand over")}
        </button>
      </div>
    </article>
  );
}

/** A job that just came over from another technician: a banner, and a phone notification if the app is in the background. */
function useHandoverPing(data, banner, pwa) {
  // Starts once the jobs have loaded: what is there at first is the starting point, not news
  const loaded = data != null;
  const jobs = data || [];
  const { t, job: jobName } = useT();
  const seen = useRef(null);
  const key = jobs.map((j) => (j.handover ? `${j.ro_id}:${j.handover.id}` : "")).join("|");
  useEffect(() => {
    if (!loaded) return;
    const now = jobs.filter((j) => j.handover).map((j) => ({ j, k: `${j.ro_id}:${j.handover.id}` }));
    if (seen.current) {
      const fresh = now.filter((x) => !seen.current.has(x.k));
      fresh.forEach(({ j }) => {
        const msg = t("New job from {name}: RO #{ro} · {job}", { name: j.handover.from, ro: j.ro_id, job: jobName(j.job_type) });
        banner({ tone: "ok", title: t("New job from {name}", { name: j.handover.from }), body: msg });
        pwa.local(t("New job from {name}", { name: j.handover.from }), msg, `handover-${j.ro_id}`);
      });
    }
    seen.current = new Set(now.map((x) => x.k));
  }, [key, loaded]); // eslint-disable-line react-hooks/exhaustive-deps
}

/**
 * A re-plan moved one of my jobs: the old and new bay and time, and "Got it". The manager sees
 * who hasn't confirmed yet. Shown until confirmed, oldest first.
 */
function PlanNotices({ items, onAck, jobs = [] }) {
  const tt = useT();
  const { t } = tt;
  if (!items.length) return null;
  return (
    <section className="tnotices" aria-label={t("Your plan changed")}>
      <div className="tnotices-head">
        <strong>
          <Icon.Bell width={16} height={16} /> {t("Your plan changed")}
        </strong>
        {items.length > 1 && (
          <button className="btn btn-primary" onClick={() => onAck(null)}>
            <Icon.Check width={16} height={16} /> {t("Got it, all {n}", { n: items.length })}
          </button>
        )}
      </div>
      <ul>
        {items.map((n) => {
          const x = noticeText(n, tt, jobs);
          return (
            <li key={n.id} className={`tnotice tnotice-${n.kind}`}>
              <span className="tnotice-text">
                <small>{x.what}</small>
                <strong>{x.change}</strong>
                {x.keep && <small className="tnotice-keep">{x.keep}</small>}
                {x.why && <small>{x.why}</small>}
              </span>
              <button className="btn btn-secondary" onClick={() => onAck([n.id])}>
                {t("Got it")}
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/**
 * A car has to move: out of its bay to the waiting area (the bay is needed, or the manager sent it out),
 * into a free bay, or over to another bay. "Done" once it's moved.
 */
function CarMoves({ items, onDone }) {
  const { t } = useT();
  if (!items?.length) return null;
  return (
    <section className="tnotices tmoves" aria-label={t("Move a car")}>
      <div className="tnotices-head">
        <strong>
          <Icon.Truck width={16} height={16} /> {t("Move a car")}
        </strong>
      </div>
      <ul>
        {items.map((m) => (
          <li key={m.id} className={`tnotice tnotice-${m.to_bay ? "added" : "removed"}`}>
            <span className="tnotice-text">
              <small>{t("{customer}'s car · RO #{ro}", { customer: m.customer, ro: m.ro_id })}</small>
              <strong>
                {m.to_bay == null
                  ? t("{bay} → waiting area", { bay: m.from_bay })
                  : m.from_bay == null
                    ? t("Waiting area → {bay}", { bay: m.to_bay })
                    : `${m.from_bay} → ${m.to_bay}`}
              </strong>
              <small>{m.reason}</small>
            </span>
            <button className="btn btn-secondary" onClick={() => onDone([m.id])}>
              {t("Done")}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

const DONE = ["on_shelf", "delivered"];

/** The car in my bay, seen from above, and what it needs as a checklist. */
function MyBay({ job }) {
  const { t, part, job: jobName } = useT();
  if (!job) return null;
  return (
    <section className="mybay" aria-label={t("My bay")}>
      <div className="mybay-floor">
        <span className="mybay-bay">{job.bay}</span>
        <span className="mybay-car"><BayCar vehicle={job.vehicle} parts={job.parts} labels={false} seed={job.ro_id} /></span>
      </div>
      <div className="mybay-info">
        <span className="eyebrow">{t("My bay")} · RO #{job.ro_id}</span>
        <strong>{workOf(job, { part, job: jobName })}</strong>
        <small>{job.customer} · {job.vehicle}</small>
        {job.parts.length > 0 ? (
          <span className="mybay-sum">
            {[
              [job.parts.filter((p) => p.fitted).length, "{n} fitted", "bay"],
              [job.parts.filter((p) => AT_BAY.includes(p.state) && !p.fitted).length, "{n} at the bay", "bay"],
              [job.parts.filter((p) => p.state === "coming").length, "{n} on the way", "move"],
              [job.parts.filter((p) => !AT_BAY.includes(p.state) && p.state !== "coming").length, "{n} waiting", "wait"],
            ].filter(([n]) => n).map(([n, label, tone]) => <span key={label} className={`pst pst-${tone}`}><i className="pst-dot" />{t(label, { n })}</span>)}
          </span>
        ) : (
          <small className="subtle">{t("Nothing missing so far")}</small>
        )}
      </div>
    </section>
  );
}

/** Every part across my jobs, as one checklist. */
function PartsTab({ jobs, onFit }) {
  const { t, job: jobName } = useT();
  const withParts = jobs.filter((j) => j.parts.length);
  if (!withParts.length) return <AllInPlace title={t("All parts in place")} sub={t("Nothing is missing on your jobs.")} />;
  return (
    <div className="tparts-tab">
      {withParts.map((j) => (
        <section key={j.ro_id} className="tparts-group">
          <h3>RO #{j.ro_id} · {jobName(j.job_type)} <small>{j.customer} · {j.bay}</small></h3>
          <ul className="tparts">{j.parts.map((p) => <PartRow key={`${p.part_no}-${p.state}`} p={p} onFit={(x, v) => onFit(j, x, v)} />)}</ul>
        </section>
      ))}
    </div>
  );
}

/** What the phone told me today, newest first. */
function MessagesTab({ log, notes, onAck, jobs }) {
  const { t } = useT();
  return (
    <div className="tmsgs">
      <PlanNotices items={notes} onAck={onAck} jobs={jobs} />
      {log.length ? (
        <ul className="tmsg-list">
          {log.map((m) => (
            <li key={m.id} className={`tmsg tmsg-${m.tone || "ok"}`}>
              <i className={`fdot fdot-${m.tone || "ok"}`} />
              <span><strong>{m.title}</strong>{m.body && <small>{m.body}</small>}</span>
              <time>{fmtTime(new Date(m.at))}</time>
            </li>
          ))}
        </ul>
      ) : (
        !notes.length && <p className="empty">{t("No messages yet. Deliveries and changes to your jobs show here.")}</p>
      )}
    </div>
  );
}

export default function TechApp({ id }) {
  const tt = useT();
  const { t } = tt;
  const { user, error } = useSignedIn(api, id, "technician");
  const [notify, toast] = useToast();
  const pwa = usePwa();
  const wide = useMedia("(min-width: 768px)");
  const jobsQ = usePolling(() => (user ? api.techJobs() : null), user ? 3000 : 0, [user?.id]);
  const noticesQ = usePolling(() => (user ? api.techNotices(true) : null), user ? 4000 : 0, [user?.id]);
  const movesQ = usePolling(() => (user ? api.carMoves() : null), user ? 4000 : 0, [user?.id]);
  const movesDone = async (ids) => {
    try {
      await api.carMovesDone(ids);
      movesQ.refresh?.();
    } catch (err) {
      notify(err.message, "error");
    }
  };
  const { data: voiceCfg } = usePolling(api.voiceConfig, 0);
  const [reporting, setReporting] = useState(null);
  const [dropping, setDropping] = useState(null); // { job } (null job = all of them)
  const [history, setHistory] = useState(null);
  const [away, setAway] = useState(null); // { available, away_reason, away_since } once known
  const [push, banners] = useBanners();
  const offset = useRef(0);
  offset.current = useShopOffset();
  const [log, setLog] = useState([]);
  const [unread, setUnread] = useState(0);
  const [view, setView] = useState("jobs");
  // The Live view's guided demo brings this phone to the screen that matters for the step
  useEffect(() => {
    const on = (e) => {
      if (e.origin !== window.location.origin) return;
      if (e.data?.type === "mp-screen" && ["jobs", "parts", "messages"].includes(e.data.screen)) setView(e.data.screen);
      // ...or plays a stored voice note into the report sheet, as if spoken into the phone
      if (e.data?.type === "mp-voice" && e.data.ro_id && e.data.url) {
        setView("jobs");
        setReporting({ job: { ro_id: e.data.ro_id }, mode: "voice", clip: { url: e.data.url, lang: e.data.lang } });
      }
    };
    window.addEventListener("message", on);
    return () => window.removeEventListener("message", on);
  }, []);
  const banner = useCallback((b) => {
    push(b);
    setLog((l) => [{ ...b, id: `${Date.now()}-${Math.random()}`, at: shopNowMs() }, ...l].slice(0, 40));
    setUnread((n) => n + 1);
  }, [push]);
  useDeliveryPing(jobsQ.data, banner, pwa);
  useHandoverPing(jobsQ.data, banner, pwa);
  // A re-plan moved one of my jobs: a banner too, not only the card
  const noteSeen = useRef(null);
  useEffect(() => {
    const list = noticesQ.data && noticesQ.data.filter((n) => !n.seen_at);
    if (!list) return;
    if (noteSeen.current) {
      // Several jobs moved by one re-plan: one banner, not a pile of them
      const fresh = list.filter((n) => !noteSeen.current.has(n.id));
      if (fresh.length) {
        const first = (({ what, change }) => `${what} · ${change}`)(noticeText(fresh[0], tt, jobsQ.data || []));
        banner({
          tone: "wait",
          title: t("Your plan changed"),
          body: fresh.length > 1 ? `${first} · ${t("{n} more", { n: fresh.length - 1 })}` : first,
          onOpen: () => setView("messages"),
        });
      }
    }
    noteSeen.current = new Set(list.map((n) => n.id));
  }, [noticesQ.data]); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <SignInError error={error} />;
  const jobs = jobsQ.data || [];
  const status = away || user || {};
  const inactive = status.available === false;
  const dayNotes = noticesQ.data || [];
  const notes = dayNotes.filter((n) => !n.seen_at);
  const ackNotices = async (ids) => {
    try {
      await api.ackNotices(ids);
      noticesQ.refresh();
    } catch (e) {
      notify(e.message, "error");
    }
  };
  const backAtWork = async () => {
    try {
      setAway(await api.techAvailable());
      notify(t("You're active again. New jobs can come to you."), "success");
      jobsQ.refresh();
    } catch (e) {
      notify(e.message, "error");
    }
  };
  const waiting = jobs.filter((j) => j.stage === "finding" || j.stage === "waiting_approval").length;
  const partHere = async (job) => {
    try {
      const r = await api.techPartHere(job.ro_id);
      notify(r.message, "success");
      jobsQ.refresh();
    } catch (e) {
      notify(e.message, "error");
    }
  };
  const fit = async (job, p, fitted) => {
    try {
      await api.techFitted(job.ro_id, p.part_no, fitted);
      jobsQ.refresh();
    } catch (e) {
      notify(e.message, "error");
    }
  };
  const done = async (job, idx, value = true) => {
    try {
      await api.techDone(job.ro_id, idx, value);
      jobsQ.refresh();
      noticesQ.refresh();
    } catch (e) {
      notify(e.message, "error");
    }
  };
  const partProblem = async (job, problem) => {
    try {
      await api.techPartProblem(job.ro_id, problem);
      jobsQ.refresh(); // the warning comes from the job itself, so it shows once
    } catch (e) {
      notify(e.message, "error");
    }
  };
  // Keep the open sheet's job fresh (its parts change while the sheet is open)
  const openJob = reporting && (jobs.find((j) => j.ro_id === reporting.job.ro_id) || reporting.job);
  const card = (j) => (
    <JobCard key={j.ro_id} job={j} onReport={(job, mode) => setReporting({ job, mode })} onProblem={partProblem} onHere={partHere}
      onHandOver={(job) => setDropping({ job })} onHistory={setHistory} onFit={fit} onDone={done} />
  );

  const hello = (
    <div className="tech-hello">
      <span className="eyebrow">
        {t("Today")} · {user?.title && t(user.title)}
      </span>
      <h2>
        {user ? t("Hi {name}", { name: user.name }) : "…"}
        <span className="h1-soft">
          {" · "}
          {jobs.length && jobs.every(finished)
            ? t(jobs.length === 1 ? "{n} job done" : "{n} jobs done", { n: jobs.length })
            : t(jobs.length === 1 ? "{n} job" : "{n} jobs", { n: jobs.length })}
        </span>
      </h2>
      {waiting > 0 && <p className="subtle">{t("{n} waiting on a part", { n: waiting })}</p>}
      {inactive ? (
        <div className="tjob-banner wait tech-away">
          <Icon.Clock width={16} height={16} />
          <span>
            {t("You're inactive: no new jobs come to you.")}
            {status.away_reason && <small> {t(status.away_reason.split(": ")[0])}{status.away_reason.includes(": ") ? `: ${status.away_reason.split(": ").slice(1).join(": ")}` : ""} · {fmtTime(status.away_since)}</small>}
          </span>
          <button className="btn btn-primary" onClick={backAtWork}>
            {t("I'm back")}
          </button>
        </div>
      ) : (
        user && (
          <button className="btn btn-ghost tech-handall" onClick={() => setDropping({ job: null })}>
            <Icon.Reset width={16} height={16} /> {jobs.length ? t("Hand over all & go inactive") : t("Go inactive")}
          </button>
        )
      )}
    </div>
  );
  const empty = !jobsQ.loading && !jobs.length && <div className="empty">{inactive ? t("You're inactive. Tap “I'm back” to take jobs again.") : t("No jobs for you today.")}</div>;

  return (
    <div className={`role-app phone-app tech-app ${wide ? "tech-wide" : ""}`}>
      {!wide && <RoleBar user={user} compact />}
      <AppSetup pwa={pwa} />
      {wide && <CarMoves items={movesQ.data} onDone={movesDone} />}
      {wide ? (
        <BayDisplay user={user} jobs={jobs} notes={notes} dayNotes={dayNotes} onDone={done} log={log} unread={unread} onSeen={() => setUnread(0)} onAck={ackNotices} inactive={inactive}
          onBack={backAtWork} onFit={fit} onReport={(job) => setReporting({ job, mode: "pick" })} onHold={(job) => setReporting({ job, mode: "voice", hold: true })}
          onHere={partHere} onProblem={partProblem} onHandOver={(job) => setDropping({ job })} onHandOverAll={() => setDropping({ job: null })}
          onHistory={setHistory} sheetOpen={!!(reporting || dropping || history)} loading={jobsQ.loading} />
      ) : (
        <main className="phone-main has-tabbar">
          {view === "jobs" && (
            <>
              {hello}
              <CarMoves items={movesQ.data} onDone={movesDone} />
              <PlanNotices items={notes} onAck={ackNotices} jobs={jobs} />
              <MyBay job={pickNow(jobs, shopNowMs())} />
              {jobsQ.loading && !jobs.length && <div className="skeleton" style={{ height: 160, borderRadius: 16 }} />}
              {empty}
              {jobs.filter((j) => !finished(j)).map(card)}
              {jobs.some(finished) && (
                <section className="tdone-list" aria-label={t("Finished today")}>
                  <span className="eyebrow">{t("Finished today")}</span>
                  {jobs.filter(finished).map((j) => (
                    <div key={j.ro_id} className="tdone-row">
                      <Icon.Check width={16} height={16} />
                      <span><strong>{j.customer} · {workOf(j, tt)}</strong><small>RO #{j.ro_id} · {j.bay}</small></span>
                      {j.status !== "completed" && !j.next_with && (
                        <button className="btn btn-primary btn-sm" onClick={() => done(j, j.plan.jobs[j.plan.jobs.length - 1].idx, true)}>{t("Car ready · tell {customer}", { customer: j.customer })}</button>
                      )}
                    </div>
                  ))}
                </section>
              )}
            </>
          )}
          {view === "parts" && <PartsTab jobs={jobs} onFit={fit} />}
          {view === "messages" && <MessagesTab log={log} notes={notes} onAck={ackNotices} jobs={jobs} />}
        </main>
      )}
      {!wide && (
        <nav className="ttabbar" aria-label={t("Sections")}>
          {[
            ["jobs", "Jobs", Icon.Wrench, jobs.length],
            ["parts", "Parts", Icon.Puzzle, jobs.reduce((n, j) => n + j.parts.filter((p) => !DONE.includes(p.state)).length, 0)],
            ["messages", "Messages", Icon.Bell, notes.length + unread],
          ].map(([id, label, I, n]) => (
            <button key={id} className={view === id ? "on" : ""} aria-current={view === id ? "page" : undefined}
                    onClick={() => { setView(id); if (id === "messages") setUnread(0); }}>
              <span className="ttab-icon">
                <I width={20} height={20} />
                <AnimatePresence>
                  {n > 0 && (
                    <motion.span key={n} className={`ttab-badge ${id === "jobs" ? "muted" : ""}`} initial={{ scale: 0.4 }} animate={{ scale: 1 }} exit={{ scale: 0 }}
                                 transition={{ type: "spring", stiffness: 600, damping: 20 }}>{n}</motion.span>
                  )}
                </AnimatePresence>
              </span>
              {t(label)}
            </button>
          ))}
        </nav>
      )}
      {banners}
      {dropping && (
        <DropSheet
          job={dropping.job}
          jobs={jobs}
          onClose={() => setDropping(null)}
          onDone={(res) => {
            setAway({ available: res.available, away_reason: res.away_reason, away_since: res.away_since });
            jobsQ.refresh();
          }}
          notify={notify}
        />
      )}
      {history && (
        <HistorySheet
          job={history}
          onClose={() => {
            setHistory(null);
            jobsQ.refresh();
          }}
        />
      )}
      {reporting && (
        <ReportSheet
          job={openJob}
          startMode={reporting.mode}
          hold={!!reporting.hold}
          clip={reporting.clip}
          voiceOn={!!voiceCfg?.enabled}
          onClose={() => setReporting(null)}
          onSent={jobsQ.refresh}
          notify={notify}
        />
      )}
      {toast}
    </div>
  );
}
