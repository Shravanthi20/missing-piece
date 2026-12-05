import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { chime } from "../components/sound.js";
import { RoleBar, SignInError, useSignedIn, useToast } from "./shell.jsx";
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
function useDeliveryPing(jobs, notify) {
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
      fresh.forEach((p) => notify(t("{part} delivered to {bay}", { part: part(p.category || p.name), bay: p.delivered_to }), "success"));
      if (fresh.length) chime("ping");
    }
    seen.current = new Set(keys);
  }, [jobs.map((j) => j.parts.map((p) => p.state).join()).join("|")]); // eslint-disable-line react-hooks/exhaustive-deps
}

function JobCard({ job, onReport, onProblem, onHere }) {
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
    </article>
  );
}

export default function TechApp({ id }) {
  const { t } = useT();
  const { user, error } = useSignedIn(api, id, "technician");
  const [notify, toast] = useToast();
  const jobsQ = usePolling(() => (user ? api.techJobs() : null), user ? 3000 : 0, [user?.id]);
  const { data: voiceCfg } = usePolling(api.voiceConfig, 0);
  const [reporting, setReporting] = useState(null);
  useDeliveryPing(jobsQ.data || [], notify);
  if (error) return <SignInError error={error} />;
  const jobs = jobsQ.data || [];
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

  return (
    <div className="role-app phone-app">
      <RoleBar user={user} compact />
      <main className="phone-main">
        <div className="tech-hello">
          <span className="eyebrow">
            {t("Today")} · {user?.title && t(user.title)}
          </span>
          <h2>
            {user ? t("Hi {name}", { name: user.name }) : "…"}
            <span className="h1-soft"> · {t(jobs.length === 1 ? "{n} job" : "{n} jobs", { n: jobs.length })}</span>
          </h2>
          {waiting > 0 && <p className="subtle">{t("{n} waiting on a part", { n: waiting })}</p>}
        </div>
        {jobsQ.loading && !jobs.length && <div className="skeleton" style={{ height: 160, borderRadius: 16 }} />}
        {!jobsQ.loading && !jobs.length && <div className="empty">{t("No jobs for you today.")}</div>}
        {jobs.map((j) => (
          <JobCard key={j.ro_id} job={j} onReport={(job, mode) => setReporting({ job, mode })} onProblem={partProblem} onHere={partHere} />
        ))}
      </main>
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
