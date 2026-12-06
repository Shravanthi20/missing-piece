import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { chime } from "../components/sound.js";
import { AppSetup, RoleBar, SignInError, useMedia, usePwa, useSignedIn, useToast } from "./shell.jsx";
import { LANGS, useT } from "./i18n.jsx";

const STATE = {
  on_shelf: { label: "On the shelf", tone: "ok" },
  finding: { label: "Finding it…", tone: "ai" },
  waiting_approval: { label: "Waiting for approval", tone: "wait" },
  coming: { label: "On the way", tone: "ok" },
  held: { label: "Held", tone: "wait" },
  no_source: { label: "No source yet", tone: "bad" },
  manager: { label: "Manager on it", tone: "wait" },
  ask: { label: "Waiting for the customer", tone: "wait" },
  stuck: { label: "Stuck", tone: "bad" },
  delivered: { label: "Delivered", tone: "ok" },
};

// What the manager chose when no store or supplier has the part
const NO_SOURCE_SUB = {
  send_home: "Car goes home, rebooked when it's found · update by {time}",
  loaner: "Car stays, customer has a loaner · update by {time}",
  call_supplier: "{by} is calling the suppliers · update by {time}",
  escalate: "Asked the manufacturer · update by {time}",
  self: "{by} is getting it another way · update by {time}",
};

function PartRow({ p }) {
  const { t, part } = useT();
  const s = STATE[p.state] || { label: p.state, tone: "" };
  let sub = "";
  if (p.state === "coming")
    sub = t("From {source}", { source: p.source }) + (p.arrives_at ? ` · ${t("arrives {time}", { time: fmtTime(p.arrives_at) })}` : ` · ${t("time to confirm")}`);
  if (p.state === "waiting_approval" && p.waiting)
    sub =
      p.waiting.kind === "last_unit"
        ? t("{store} has its last one: asking {who}", { store: p.waiting.store, who: p.waiting.who })
        : t("{who} is deciding", { who: p.waiting.who });
  if (p.state === "delivered") sub = t("Delivered to {bay} · {time}", { bay: p.delivered_to, time: fmtTime(p.arrived_at) });
  if (p.state === "finding") sub = t("Searching sister stores and suppliers");
  if (p.state === "held")
    sub = t("At {source}, not shipped · {n} min", { source: p.source, n: p.waiting_minutes ?? 0 });

  if (p.state === "ask") sub = t("On our shelf · don't fit it until {customer} says yes", { customer: p.waiting_for });
  if (p.state === "stuck") sub = t("Nobody is getting it yet: tell your manager");
  if ((p.state === "no_source" || p.state === "manager") && p.follow_up)
    sub = t(NO_SOURCE_SUB[p.follow_up.choice] || "No store or supplier has it", { by: p.follow_up.by, time: fmtTime(p.follow_up.due_at) });
  return (
    <li className={`tpart tpart-${s.tone}`}>
      <span className="tpart-dot" aria-hidden="true">
        {p.state === "finding" ? <span className="spinner" /> : ["waiting_approval", "held", "no_source", "manager", "stuck", "ask"].includes(p.state) ? <Icon.Clock width={14} height={14} /> : <Icon.Check width={14} height={14} />}
      </span>
      <span className="tpart-text">
        <strong>
          {part(p.category || p.name)} {p.part_no && <code className="pno">{p.part_no}</code>}
        </strong>
        {sub && <small>{sub}</small>}
      </span>
      <span className={`pill pill-${s.tone}`}>{t(s.label)}</span>
    </li>
  );
}

/** What happened to the reported parts: on the shelf here (set aside), or being found. */
function reportMessage(res, cats, t, part) {
  const onShelf = new Set((res?.parts || []).filter((p) => p.state === "on_shelf").map((p) => p.category));
  const shelf = cats.filter((c) => onShelf.has(c));
  const finding = cats.filter((c) => !onShelf.has(c));
  const msgs = shelf.map((c) => t("{part} is on the shelf: set aside for this job", { part: part(c) }));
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

  const cleanup = () => {
    clearInterval(timer.current);
    rec.current?.stream.getTracks().forEach((tr) => tr.stop());
  };
  useEffect(() => cleanup, []);

  async function start() {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("This browser can't record audio");
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"].find(
      (m) => window.MediaRecorder?.isTypeSupported?.(m),
    );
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

  return { recording, seconds, start, stop };
}

const SPEECH_LANGS = [{ code: "unknown", label: "Auto" }, ...LANGS.map((l) => ({ code: l.speech, label: l.label }))];

/**
 * Speak the missing parts. Sarvam turns the clip into text (as said, and in English); the parts
 * named come back as a list. Each part can be approved or re-recorded on its own, or all at once.
 * Approved parts are logged through the same report as a picked part.
 */
function VoicePanel({ job, enabled, onLogged, notify }) {
  const { t, part, speech } = useT();
  const [lang, setLang] = useState(speech);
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
                ? `${t("Listening… tap to stop")} · 0:${String(recorder.seconds).padStart(2, "0")} / 0:${MAX_SECONDS}`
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
            {heard.read_by === "AI" ? t("Parts read by AI") : t("Parts read by keyword rules")}
            {heard.language_code && heard.language_code !== "unknown" ? ` · ${heard.language_code}` : ""}
          </small>
        </div>
      )}

      {items.length > 0 && (
        <ul className="vparts">
          {items.map((x) => {
            const bad = !x.category ? t("Not a part we know") : !x.fits ? t("Doesn't fit this car") : x.already ? t("Already reported") : "";
            return (
              <li key={x.key} className={`vpart ${x.status} ${bad ? "bad" : ""}`}>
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
              </li>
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

function ReportSheet({ job, startMode, voiceOn, onClose, onSent, notify }) {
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
            <VoicePanel job={job} enabled={voiceOn} onLogged={onSent} notify={notify} />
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

/** "Water pump delivered to Bay 3" when a part reaches the bay; a warning when one turns out wrong or damaged. */
function useDeliveryPing(jobs, notify, pwa) {
  const { t, part } = useT();
  const seen = useRef(null);
  const problems = useRef(null);
  useEffect(() => {
    const now = jobs.filter((j) => j.problem?.at).map((j) => ({ ...j.problem, bay: j.bay, key: `${j.ro_id}-${j.problem.at}` }));
    if (problems.current) {
      const fresh = now.filter((p) => !problems.current.has(p.key));
      fresh.forEach((p) => notify(t(PROBLEM[p.problem] || PROBLEM.wrong, { part: part(p.category || p.part_no), bay: p.bay }), "error"));
      if (fresh.length) chime("alert");
    }
    problems.current = new Set(now.map((p) => p.key));
  }, [jobs.map((j) => j.problem?.at || "").join("|")]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const delivered = jobs.flatMap((j) => j.parts.filter((p) => p.state === "delivered").map((p) => ({ ...p, ro: j.ro_id })));
    const keys = delivered.map((p) => `${p.ro}-${p.part_no}`);
    if (seen.current) {
      const fresh = delivered.filter((p) => !seen.current.has(`${p.ro}-${p.part_no}`));
      fresh.forEach((p) => {
        const msg = t("{part} delivered to {bay}", { part: part(p.category || p.name), bay: p.delivered_to });
        notify(msg, "success");
        pwa?.local(msg, `RO #${p.ro}`, `part-${p.ro}`);
      });
      if (fresh.length) chime("ping");
    }
    seen.current = new Set(keys);
  }, [jobs.map((j) => j.parts.map((p) => p.state).join()).join("|")]); // eslint-disable-line react-hooks/exhaustive-deps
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

function JobCard({ job, onReport, onProblem, onHere, onHandOver, onHistory }) {
  const { t, part, job: jobName } = useT();
  const [busy, setBusy] = useState(false);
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
          <Icon.Clock width={14} height={14} /> {job.delayed ? t("Now") : t("Due")} {fmtTime(job.pickup_at)}
          {job.delayed && <s>{fmtTime(job.promised_at)}</s>}
        </span>
      </div>
      <h3>{jobName(job.job_type)}</h3>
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
      {gettingIt && (
        <div className="tjob-problem">
          <span className="subtle">{t("Did the part reach your bay?")}</span>
          <button className="btn btn-secondary" disabled={busy} onClick={async () => { setBusy(true); await onHere(job); setBusy(false); }}>
            {t("It's here")}
          </button>
        </div>
      )}
      {job.stage === "delivered" && extra[0] && (
        <>
          <div className="tjob-banner ok">
            <Icon.Check width={16} height={16} /> {t("{part} delivered to {bay}. Ready to fit.", { part: part(extra[0].category || extra[0].name), bay: extra[0].delivered_to })}
          </div>
          <div className="tjob-problem">
            <span className="subtle">{t("Something wrong with it?")}</span>
            <button className="btn btn-ghost" disabled={busy} onClick={() => report("wrong")}>
              {t("Wrong part")}
            </button>
            <button className="btn btn-ghost" disabled={busy} onClick={() => report("damaged")}>
              {t("Damaged")}
            </button>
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
      {job.parts.length > 0 && <ul className="tparts">{job.parts.map((p) => <PartRow key={`${p.part_no}-${p.state}`} p={p} />)}</ul>}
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
        <button className="btn btn-ghost" onClick={() => onHistory(job)}>
          <Icon.Clock width={16} height={16} /> {t("History")}
        </button>
        <button className="btn btn-ghost" onClick={() => onHandOver(job)}>
          <Icon.Reset width={16} height={16} /> {t("Hand over")}
        </button>
      </div>
    </article>
  );
}

/** A job that just came over from another technician: a toast, a chime, and a phone notification if the app is in the background. */
function useHandoverPing(jobs, notify, pwa) {
  const { t, job: jobName } = useT();
  const seen = useRef(null);
  const key = jobs.map((j) => (j.handover ? `${j.ro_id}:${j.handover.id}` : "")).join("|");
  useEffect(() => {
    const now = jobs.filter((j) => j.handover).map((j) => ({ j, k: `${j.ro_id}:${j.handover.id}` }));
    if (seen.current) {
      const fresh = now.filter((x) => !seen.current.has(x.k));
      fresh.forEach(({ j }) => {
        const msg = t("New job from {name}: RO #{ro} · {job}", { name: j.handover.from, ro: j.ro_id, job: jobName(j.job_type) });
        notify(msg, "info");
        pwa.local(t("New job from {name}", { name: j.handover.from }), msg, `handover-${j.ro_id}`);
      });
      if (fresh.length) chime("ping");
    }
    seen.current = new Set(now.map((x) => x.k));
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
}

const STAGE_PILL = {
  finding: ["Finding it…", "ai"],
  waiting_approval: ["Waiting for approval", "wait"],
  stuck: ["Stuck", "bad"],
  no_source: ["No source yet", "bad"],
  coming: ["On the way", "ok"],
  delivered: ["Delivered", "ok"],
  waiting_customer: ["Waiting for the customer", "wait"],
};

/**
 * A re-plan moved one of my jobs: the old and new bay and time, and "Got it". The manager sees
 * who hasn't confirmed yet. Shown until confirmed, oldest first.
 */
function PlanNotices({ items, onAck }) {
  const { t, job: jobName } = useT();
  if (!items.length) return null;
  const where = (bay, at) => `${bay} · ${fmtTime(at)}`;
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
        {items.map((n) => (
          <li key={n.id} className={`tnotice tnotice-${n.kind}`}>
            <span className="tnotice-text">
              <small>
                RO #{n.ro_id} · {n.customer} · {jobName(n.job_type)}
              </small>
              {n.kind === "moved" && (
                <strong>
                  <s>{where(n.old_bay, n.old_start)}</s> <span aria-hidden="true">→</span> {where(n.new_bay, n.new_start)}
                </strong>
              )}
              {n.kind === "added" && (
                <strong>
                  {t("New for you")}: {where(n.new_bay, n.new_start)}
                  {n.other_tech ? ` · ${t("was with {name}", { name: n.other_tech })}` : ""}
                </strong>
              )}
              {n.kind === "removed" && (
                <strong>
                  {t("Off your list")}
                  {n.other_tech ? ` · ${t("now with {name}", { name: n.other_tech })}` : ""}
                </strong>
              )}
              <small>{t("Because {why}", { why: t(n.reason) })}</small>
            </span>
            <button className="btn btn-secondary" onClick={() => onAck([n.id])}>
              {t("Got it")}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The tablet's left column: every job, one row each; tap to open it on the right. */
function JobList({ jobs, selected, onSelect }) {
  const { t, job: jobName } = useT();
  return (
    <ul className="tlist" role="listbox" aria-label={t("Your jobs")}>
      {jobs.map((j) => {
        const pill = STAGE_PILL[j.stage];
        return (
          <li key={j.ro_id}>
            <button className={`tlist-row ${selected === j.ro_id ? "on" : ""}`} role="option" aria-selected={selected === j.ro_id} onClick={() => onSelect(j.ro_id)}>
              <span className="tlist-top">
                <strong>{jobName(j.job_type)}</strong>
                <span className="tjob-time">
                  <Icon.Clock width={13} height={13} /> {fmtTime(j.pickup_at)}
                </span>
              </span>
              <span className="tlist-sub">
                RO #{j.ro_id} · {j.bay} · {j.customer}
              </span>
              <span className="tlist-tags">
                {pill && <span className={`pill pill-${pill[1]}`}>{t(pill[0])}</span>}
                {j.handover && <span className={`pill ${j.handover.seen ? "" : "pill-wait"}`}>{t("Handed over")}</span>}
                {j.delayed && <span className="pill pill-bad">{t("Late")}</span>}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

export default function TechApp({ id }) {
  const { t } = useT();
  const { user, error } = useSignedIn(api, id, "technician");
  const [notify, toast] = useToast();
  const pwa = usePwa();
  const wide = useMedia("(min-width: 768px)");
  const jobsQ = usePolling(() => (user ? api.techJobs() : null), user ? 3000 : 0, [user?.id]);
  const noticesQ = usePolling(() => (user ? api.techNotices() : null), user ? 4000 : 0, [user?.id]);
  const { data: voiceCfg } = usePolling(api.voiceConfig, 0);
  const [reporting, setReporting] = useState(null);
  const [dropping, setDropping] = useState(null); // { job } (null job = all of them)
  const [history, setHistory] = useState(null);
  const [selected, setSelected] = useState(null);
  const [away, setAway] = useState(null); // { available, away_reason, away_since } once known
  useDeliveryPing(jobsQ.data || [], notify, pwa);
  useHandoverPing(jobsQ.data || [], notify, pwa);
  if (error) return <SignInError error={error} />;
  const jobs = jobsQ.data || [];
  const status = away || user || {};
  const inactive = status.available === false;
  const current = jobs.find((j) => j.ro_id === selected) || jobs[0];
  const notes = noticesQ.data || [];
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
      onHandOver={(job) => setDropping({ job })} onHistory={setHistory} />
  );

  const hello = (
    <div className="tech-hello">
      <span className="eyebrow">
        {t("Today")} · {user?.title && t(user.title)}
      </span>
      <h2>
        {user ? t("Hi {name}", { name: user.name }) : "…"}
        <span className="h1-soft"> · {t(jobs.length === 1 ? "{n} job" : "{n} jobs", { n: jobs.length })}</span>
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
      <RoleBar user={user} compact={!wide} />
      <AppSetup pwa={pwa} />
      {wide ? (
        <main className="tech-split">
          <aside className="tech-split-list">
            {hello}
            {jobsQ.loading && !jobs.length && <div className="skeleton" style={{ height: 160, borderRadius: 16 }} />}
            <PlanNotices items={notes} onAck={ackNotices} />
            {empty}
            <JobList jobs={jobs} selected={current?.ro_id} onSelect={setSelected} />
          </aside>
          <section className="tech-split-detail" aria-label={t("Current job")}>
            {current ? card(current) : <div className="empty">{t("Pick a job on the left.")}</div>}
          </section>
        </main>
      ) : (
        <main className="phone-main">
          {hello}
          <PlanNotices items={notes} onAck={ackNotices} />
          {jobsQ.loading && !jobs.length && <div className="skeleton" style={{ height: 160, borderRadius: 16 }} />}
          {empty}
          {jobs.map(card)}
        </main>
      )}
      {dropping && (
        <DropSheet
          job={dropping.job}
          jobs={jobs}
          onClose={() => setDropping(null)}
          onDone={(res) => {
            setAway({ available: res.available, away_reason: res.away_reason, away_since: res.away_since });
            setSelected(null);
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
