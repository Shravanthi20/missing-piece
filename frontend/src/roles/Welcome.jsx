import React, { useEffect, useRef, useState } from "react";
import { Icon } from "../components/Icons.jsx";
import { HowToUseButton } from "./HowToUseButton.jsx";
import "./welcome.css";

/**
 * The front door: what Missing Piece is, shown rather than told. Every number on this page comes
 * from the app itself (the demo case, the tests, the lending-risk model's held-out check).
 * Animations run once as each part scrolls into view and stop for "reduce motion".
 */

const reduced = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/** True once the element has been on screen (stays true). */
function useInView(threshold = 0.25) {
  const ref = useRef(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || seen) return undefined;
    if (!("IntersectionObserver" in window) || reduced()) {
      setSeen(true);
      return undefined;
    }
    const io = new IntersectionObserver(
      ([e]) => {
        if (e.isIntersecting) {
          setSeen(true);
          io.disconnect();
        }
      },
      { threshold },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [seen, threshold]);
  return [ref, seen];
}

function useCount(target, on, ms = 1400) {
  const [v, setV] = useState(0);
  useEffect(() => {
    if (!on) return undefined;
    if (reduced()) {
      setV(target);
      return undefined;
    }
    let raf;
    const t0 = performance.now();
    const step = (t) => {
      const p = Math.min(1, (t - t0) / ms);
      setV(target * (1 - Math.pow(1 - p, 3)));
      if (p < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target, on, ms]);
  return v;
}

const inr = (n) => `₹${Math.round(n).toLocaleString("en-IN")}`;

function Reveal({ as: Tag = "div", className = "", delay = 0, children, ...rest }) {
  const [ref, seen] = useInView(0.15);
  return (
    <Tag ref={ref} className={`wl-reveal ${seen ? "is-in" : ""} ${className}`} style={{ "--d": `${delay}ms` }} {...rest}>
      {children}
    </Tag>
  );
}

/* ------------------------------------------------------------------ hero: the story on a loop */

const PHASES = ["moving", "stuck", "found", "fixed"];

function HeroBoard() {
  const [phase, setPhase] = useState(reduced() ? 3 : 0);
  const [idle, setIdle] = useState(0);
  useEffect(() => {
    if (reduced()) return undefined;
    const id = setInterval(() => setPhase((p) => (p + 1) % PHASES.length), 2800);
    return () => clearInterval(id);
  }, []);
  useEffect(() => {
    if (phase !== 1) return undefined;
    setIdle(0);
    const id = setInterval(() => setIdle((v) => v + 52), 60);
    return () => clearInterval(id);
  }, [phase]);
  const p = PHASES[phase];
  const bays = [
    { n: 1, who: "Noah · Brake job", tech: "Ravi" },
    { n: 2, who: "Liam · Battery", tech: "Carlos" },
    { n: 3, who: "Sarah · Brake job", tech: "Ravi", hero: true },
    { n: 4, who: "Grace · Suspension", tech: "Omar" },
  ];
  return (
    <div className={`wl-board phase-${p}`} aria-label="Bay 3 stalls on a missing water pump, Missing Piece finds it and the day is re-planned" role="img">
      <div className="wl-board-head">
        <span className="wl-dot" /> Store A · bays right now
        <span className="wl-board-clock">{["10:15", "10:18", "10:19", "10:20"][phase]} AM</span>
      </div>
      <div className="wl-bays">
        {bays.map((b) => {
          const stuck = b.hero && p === "stuck";
          const found = b.hero && p === "found";
          const fixed = b.hero && p === "fixed";
          return (
            <div key={b.n} className={`wl-bay ${stuck ? "is-stuck" : ""} ${found ? "is-found" : ""} ${fixed ? "is-fixed" : ""}`}>
              <span className="wl-bay-n">Bay {b.n}</span>
              <strong>{b.who}</strong>
              <small>
                {stuck ? (
                  <>
                    <Icon.Alert width={12} height={12} /> Waiting: water pump · {inr(idle)} idle
                  </>
                ) : found ? (
                  <>
                    <Icon.Search width={12} height={12} /> 3 ways found, ranked
                  </>
                ) : fixed ? (
                  <>
                    <Icon.Check width={12} height={12} /> Brakes go on · pump arrives 11:15
                  </>
                ) : (
                  <>
                    <Icon.Wrench width={12} height={12} /> {b.tech} · moving
                  </>
                )}
              </small>
            </div>
          );
        })}
      </div>
      <div className="wl-cards">
        <div className={`wl-float wl-note ${p === "stuck" ? "on" : ""}`}>
          <Icon.Mic width={14} height={14} />
          <span>
            <small>Ravi said</small>“वाटर पंप लीक हो रहा है”
          </span>
        </div>
        <div className={`wl-float wl-pick ${p === "found" ? "on" : ""}`}>
          <small>Best fix · cheapest fix, not cheapest part</small>
          <strong>Store B · arrives 11:15 AM · ₹8,375</strong>
          <span className="wl-why">Why not Supplier A: customers wait 2 h longer, ₹9,875 more</span>
        </div>
        <div className={`wl-float wl-done ${p === "fixed" ? "on" : ""}`}>
          <Icon.Check width={14} height={14} />
          <span>
            <small>Neha approved · Sarah texted in Tamil</small>Ready at 2:15 PM
          </span>
        </div>
      </div>
      <div className="wl-steps" aria-hidden="true">
        {["Moving", "Stuck", "Found", "Re-planned"].map((s, i) => (
          <span key={s} className={i === phase ? "on" : i < phase ? "done" : ""}>
            {s}
          </span>
        ))}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ sections */

function Stat({ value, label, fmt = (v) => Math.round(v).toLocaleString("en-IN"), suffix = "" }) {
  const [ref, seen] = useInView(0.5);
  const v = useCount(value, seen);
  return (
    <div className="wl-stat" ref={ref}>
      <strong>
        {fmt(v)}
        {suffix}
      </strong>
      <span>{label}</span>
    </div>
  );
}

function IdleMeter() {
  const [ref, seen] = useInView(0.4);
  const [s, setS] = useState(0);
  useEffect(() => {
    if (!seen) return undefined;
    if (reduced()) {
      setS(160 * 60);
      return undefined;
    }
    const id = setInterval(() => setS((v) => (v >= 160 * 60 ? v : v + 97)), 40);
    return () => clearInterval(id);
  }, [seen]);
  const hh = Math.floor(s / 3600);
  const mm = Math.floor((s % 3600) / 60);
  return (
    <div className="wl-meter" ref={ref}>
      <span>Bay 3 idle</span>
      <strong>
        {hh}h {String(mm).padStart(2, "0")}m
      </strong>
      <span className="wl-meter-money">{inr((s / 3600) * 3125)} lost</span>
      <i style={{ width: `${Math.min(100, (s / (160 * 60)) * 100)}%` }} />
    </div>
  );
}

const STEPS = [
  { icon: "Mic", tag: "01 · Spot", title: "Catch the stall", body: "Reads the technician's note or voice in four languages, matches parts to the VIN and checks the shelf: held vs missing, in seconds." },
  { icon: "Search", tag: "02 · Source", title: "Find the best fix", body: "Sister stores, suppliers and approved alternatives, ranked by the day each one gives (promises kept first), then the total cost of delay. Each loser says why, from a real re-plan." },
  { icon: "Calendar", tag: "03 · Re-plan", title: "Keep the bays earning", body: "OR-Tools re-plans every bay and technician. Booked work carries on; the found repair slots in when its part lands." },
  { icon: "Send", tag: "04 · Follow through", title: "Nobody is left guessing", body: "Customer texts in their language, reminders, part check-in, wrong parts replaced, and every technician confirms their new plan." },
];

function Flow() {
  const [ref, seen] = useInView(0.3);
  return (
    <div ref={ref} className={`wl-flow ${seen ? "is-in" : ""}`}>
      <svg className="wl-flow-line" viewBox="0 0 1000 4" preserveAspectRatio="none" aria-hidden="true">
        <line x1="0" y1="2" x2="1000" y2="2" />
      </svg>
      {STEPS.map((s, i) => {
        const I = Icon[s.icon];
        return (
          <div className="wl-step" key={s.tag} style={{ "--d": `${200 + i * 260}ms` }}>
            <span className="wl-step-icon">
              <I width={22} height={22} />
            </span>
            <small>{s.tag}</small>
            <h3>{s.title}</h3>
            <p>{s.body}</p>
          </div>
        );
      })}
    </div>
  );
}

const COST = [
  { name: "Store B · sister store", eta: "1 hour", parts: [["Part + courier", 5250], ["Bay idle", 3125], ["Loaner", 0]], win: true },
  { name: "Supplier A", eta: "4 hours", parts: [["Part + delivery", 4500], ["Bay idle", 12500], ["Loaner", 1250]] },
];

function CostRace() {
  const [ref, seen] = useInView(0.35);
  const max = 18250;
  return (
    <div ref={ref} className={`wl-race ${seen ? "is-in" : ""}`}>
      {COST.map((c, ci) => {
        const total = c.parts.reduce((s, p) => s + p[1], 0);
        return (
          <div key={c.name} className={`wl-race-row ${c.win ? "win" : ""}`}>
            <div className="wl-race-label">
              <strong>{c.name}</strong>
              <small>arrives in {c.eta}</small>
            </div>
            <div className="wl-race-bar">
              {c.parts.map(([k, v], i) =>
                v ? (
                  <span
                    key={k}
                    className={`seg seg-${i}`}
                    style={{ "--w": `${(v / max) * 100}%`, "--d": `${ci * 300 + i * 220}ms` }}
                    title={`${k}: ${inr(v)}`}
                  />
                ) : null,
              )}
            </div>
            <b>{inr(total)}</b>
          </div>
        );
      })}
      <div className="wl-race-key">
        <span>
          <i className="seg-0" /> Part and delivery
        </span>
        <span>
          <i className="seg-1" /> Bay sitting idle (₹3,125 an hour)
        </span>
        <span>
          <i className="seg-2" /> Loaner car if late
        </span>
      </div>
      <p className="wl-race-note">
        Supplier A's part is <b>₹750 cheaper</b>. The sister store saves <b className="wl-grad">₹9,875</b> once the idle bay is counted.
      </p>
    </div>
  );
}

const FEATURES = [
  { icon: "Mic", title: "Speak it, in your language", body: "Hindi, Kannada, Tamil or English. The “You said” card shows what was heard and what it means, each part to approve or retry." },
  { icon: "Search", title: "Why not the others", body: "Every source gets a real re-plan of the day. The losers say why: more promises missed, more waiting, unsafe to lend, or higher cost." },
  { icon: "Store", title: "Lending risk, learned", body: "A demand model trained on two years of history flags a sister store that would run short itself. Checked on 90 held-out days." },
  { icon: "Bell", title: "Plan changes, confirmed", body: "Old bay and time → new, with a “Got it”. The manager sees who hasn't seen theirs yet." },
  { icon: "User", title: "Hand the job over", body: "Pulled away, unwell, wrong skill? The job goes to a free technician with the skill, with its whole history." },
  { icon: "Phone", title: "The customer always knows", body: "A private tracking page: ready time, texts in her language, approve or decline, chat, bill and payment. Works offline." },
  { icon: "Shield", title: "Acts alone only when it's safe", body: "No customer late, no new work, no last unit taken: otherwise a person decides. Every step logged with its reason." },
  { icon: "Chart", title: "What it's worth, your numbers", body: "An ROI calculator that starts from the store's own data. Every assumption editable, every result shows its sum." },
  { icon: "Globe", title: "Installable, with notifications", body: "Technician and customer apps install like phone apps, with pushes to the notification bar, and a tablet layout for the bay." },
];

const WORDS = ["water pump", "वाटर पंप", "ವಾಟರ್ ಪಂಪ್", "வாட்டர் பம்ப்"];

function Languages() {
  const [i, setI] = useState(0);
  useEffect(() => {
    if (reduced()) return undefined;
    const id = setInterval(() => setI((v) => (v + 1) % WORDS.length), 1800);
    return () => clearInterval(id);
  }, []);
  return (
    <span className="wl-word" aria-live="off">
      <span key={i} className="wl-word-in">
        {WORDS[i]}
      </span>
    </span>
  );
}

function Apps() {
  return (
    <div className="wl-apps">
      <Reveal className="wl-app" delay={0}>
        <div className="wl-device phone">
          <div className="wl-screen">
            <small className="wl-scr-top">Ravi · technician</small>
            <div className="wl-notice">
              <strong>
                <Icon.Bell width={12} height={12} /> Your plan changed
              </strong>
              <span>
                <s>Bay 1 · 2:00 PM</s> → Bay 1 · 10:30 AM
              </span>
              <small>Because a customer didn't turn up</small>
              <em>Got it</em>
            </div>
            <div className="wl-job">
              <strong>Brake job · Bay 3</strong>
              <small>Water pump · on the way, 11:15 AM</small>
            </div>
            <div className="wl-mic">
              <Icon.Mic width={18} height={18} />
            </div>
          </div>
        </div>
        <h3>Technician</h3>
        <p>Jobs, voice reports, part arrivals, hand-overs. Phone or bay tablet.</p>
      </Reveal>
      <Reveal className="wl-app wide" delay={150}>
        <div className="wl-device desk">
          <div className="wl-screen">
            <small className="wl-scr-top">Neha · service manager</small>
            <div className="wl-req">
              <strong>Sarah · Water pump: Store B</strong>
              <span className="wl-opt on">
                Store B <i>Lending risk 5%</i> <b>₹8,375</b>
              </span>
              <span className="wl-opt">
                Supplier A <i>Why not: 2 h more waiting</i> <b>₹18,250</b>
              </span>
              <span className="wl-opt">
                Store C <i className="bad">Unsafe to lend · 30%</i> <b>₹10,719</b>
              </span>
              <em>Approve &amp; ask Sarah</em>
            </div>
            <div className="wl-mini-chart" aria-hidden="true">
              {[40, 62, 35, 80, 56, 90, 70].map((h, i) => (
                <span key={i} style={{ "--h": `${h}%`, "--d": `${i * 90}ms` }} />
              ))}
            </div>
          </div>
        </div>
        <h3>Service manager</h3>
        <p>One decision at a time, with what it does to everyone's day. Customers, parts, reports.</p>
      </Reveal>
      <Reveal className="wl-app" delay={300}>
        <div className="wl-device phone">
          <div className="wl-screen">
            <small className="wl-scr-top">Sarah · my car</small>
            <div className="wl-ready">
              <small>Ready at</small>
              <strong>2:15 PM</strong>
              <div className="wl-progress">
                <i />
              </div>
            </div>
            <div className="wl-bubble">உங்கள் கார் மதியம் 2:15க்கு தயாராகும்.</div>
            <div className="wl-row-btns">
              <em>Approve</em>
              <em className="ghost">Not now</em>
            </div>
          </div>
        </div>
        <h3>Customer</h3>
        <p>Her car, live. Texts in her language, approve in one tap, chat, pay.</p>
      </Reveal>
    </div>
  );
}

const QA = [
  ["Why this source and not the others?", "Each source's day is re-planned for real with the same solver, and every loser gets one sentence on why."],
  ["Won't borrowing just move the shortage?", "Every lend is scored for the lender's own risk of running short before its next delivery. Unsafe ones rank last; a last unit always needs that store's manager."],
  ["What if the AI is wrong or down?", "The AI reads and explains; the maths decides. Keyword rules take over and every number still comes out the same."],
  ["Who's accountable when the agent acts alone?", "It acts alone only when nothing changes for any customer, and every step is in the audit log with its reason."],
  ["Does the floor know the plan changed?", "Every technician whose job moved confirms with “Got it”, and the manager sees who hasn't."],
  ["How do you know it works?", "190 automated tests, 50 replayed stall scenarios against the usual way, and a lending model checked on held-out days."],
];

function Questions() {
  const [open, setOpen] = useState(0);
  return (
    <div className="wl-qa">
      {QA.map(([q, a], i) => (
        <Reveal key={q} className={`wl-q ${open === i ? "open" : ""}`} delay={i * 70}>
          <button onClick={() => setOpen(open === i ? -1 : i)} aria-expanded={open === i}>
            {q}
            <Icon.Chevron width={16} height={16} />
          </button>
          <p>{a}</p>
        </Reveal>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ page */

export default function Welcome() {
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const on = () => setScrolled(window.scrollY > 12);
    on();
    window.addEventListener("scroll", on, { passive: true });
    return () => window.removeEventListener("scroll", on);
  }, []);
  const jump = (id) => (e) => {
    e.preventDefault();
    const el = document.getElementById(id);
    if (!el) return;
    const y0 = window.scrollY;
    el.scrollIntoView({ behavior: reduced() ? "auto" : "smooth" });
    setTimeout(() => {
      if (window.scrollY === y0 && Math.abs(el.getBoundingClientRect().top) > 80) el.scrollIntoView();
    }, 400);
  };

  return (
    <div className="wl">
      <div className="wl-bg" aria-hidden="true">
        <span className="wl-orb a" />
        <span className="wl-orb b" />
        <span className="wl-orb c" />
        <span className="wl-grid" />
      </div>

      <nav className={`wl-nav ${scrolled ? "scrolled" : ""}`}>
        <a className="wl-brand" href="#/">
          <span className="wl-logo">
            <Icon.Puzzle width={18} height={18} />
          </span>
          Missing Piece
        </a>
        <div className="wl-links">
          <a href="#how" onClick={jump("how")}>How it works</a>
          <a href="#features" onClick={jump("features")}>Features</a>
          <a href="#apps" onClick={jump("apps")}>Apps</a>
          <a href="#questions" onClick={jump("questions")}>Questions</a>
        </div>
        <div className="wl-nav-cta">
          <HowToUseButton className="wl-btn ghost sm" />
          <a className="wl-btn sm" href="#/signin">
            Open the app <Icon.Arrow width={14} height={14} />
          </a>
        </div>
      </nav>

      <header className="wl-hero">
        <div className="wl-hero-text">
          <span className="wl-eyebrow">
            <span className="wl-pulse" /> AI agent for dealership service · concept for Tekion ARC
          </span>
          <h1>
            No service bay should sit idle <span className="wl-grad">waiting for a part.</span>
          </h1>
          <p className="wl-lead">
            Missing Piece spots a stalled repair the moment a technician says it, finds the right part across sister stores and suppliers, and re-plans every bay, so the
            customer still gets their car on time.
          </p>
          <div className="wl-hero-cta">
            <a className="wl-btn" href="#/story">
              <Icon.Sparkle width={16} height={16} /> Watch the guided story
            </a>
            <a className="wl-btn ghost" href="#/live">
              Live demo: all roles
            </a>
            <a className="wl-link" href="#/signin">
              Sign in as someone <Icon.Arrow width={14} height={14} />
            </a>
          </div>
          <ul className="wl-chips">
            <li>Spot</li>
            <li>Source</li>
            <li>Re-plan</li>
            <li>Follow through</li>
          </ul>
        </div>
        <HeroBoard />
      </header>

      <section className="wl-stats">
        <Stat value={9875} fmt={inr} label="saved on one water pump, against the cheaper part" />
        <Stat value={70} suffix=" ms" label="to re-plan the whole day for each source" />
        <Stat value={190} label="automated tests passing" />
        <Stat value={4} label="languages: English, हिन्दी, ಕನ್ನಡ, தமிழ்" />
        <Stat value={50} label="stall scenarios replayed against the usual way" />
      </section>

      <section className="wl-section wl-problem">
        <Reveal className="wl-problem-text">
          <span className="wl-kicker">The problem</span>
          <h2>One missing part can freeze a bay for a whole morning.</h2>
          <p>
            Service and parts bring in about <b>half a dealership's gross profit</b>. A bay earns roughly <b>₹3,125 every hour</b>. Customers leave over long, unexpected
            waits, not over quality. Yet finding a part, weighing cost against delay and re-planning the bays is still done by phone.
          </p>
        </Reveal>
        <Reveal className="wl-timeline" delay={120}>
          <div>
            <b>10:00</b>
            <span>Sarah's SUV rolls into Bay 3 for a brake job.</span>
          </div>
          <div>
            <b>10:18</b>
            <span>Ravi finds a leaking water pump. None on the shelf.</span>
          </div>
          <div className="bad">
            <b>10:20 → 1:00</b>
            <span>The bay is frozen. The advisor phones suppliers. Sarah hears nothing.</span>
          </div>
          <IdleMeter />
        </Reveal>
      </section>

      <section className="wl-section" id="how">
        <Reveal className="wl-head">
          <span className="wl-kicker">How it works</span>
          <h2>
            Spot it. Source it. <span className="wl-grad">Re-plan it.</span>
          </h2>
          <p>Four steps, one tap from the manager, and the maths behind every one of them.</p>
        </Reveal>
        <Flow />
      </section>

      <section className="wl-section wl-split">
        <Reveal className="wl-head left">
          <span className="wl-kicker">Ranking</span>
          <h2>The cheapest fix, not the cheapest part.</h2>
          <p>
            Total cost = part + delivery + idle bay hours × ₹3,125 + a loaner if the car would be late. Then every source's day is re-planned for real, so the one that lost
            can say why.
          </p>
          <code className="wl-formula">total = part + delivery + idle × ₹3,125 + wait</code>
        </Reveal>
        <CostRace />
      </section>

      <section className="wl-section" id="features">
        <Reveal className="wl-head">
          <span className="wl-kicker">Features</span>
          <h2>Built for the bay floor, not the slide deck.</h2>
        </Reveal>
        <div className="wl-grid-cards">
          {FEATURES.map((f, i) => {
            const I = Icon[f.icon];
            return (
              <Reveal key={f.title} className="wl-card" delay={(i % 3) * 110}>
                <span className="wl-card-icon">
                  <I width={20} height={20} />
                </span>
                <h3>{f.title}</h3>
                <p>{f.body}</p>
              </Reveal>
            );
          })}
        </div>
      </section>

      <section className="wl-section wl-lang">
        <Reveal>
          <h2>
            Say <Languages /> the way you say it.
          </h2>
          <p>Voice notes, texts, chat and both phone apps work in four languages. A translation that drops or changes a pickup time is thrown away.</p>
        </Reveal>
      </section>

      <section className="wl-section" id="apps">
        <Reveal className="wl-head">
          <span className="wl-kicker">Three people, three apps</span>
          <h2>One plan everyone can see.</h2>
        </Reveal>
        <Apps />
      </section>

      <section className="wl-section wl-motto">
        <Reveal as="p" className="wl-motto-line">
          <span>Maths decides.</span> <span>AI explains.</span> <span>People approve what matters.</span> <span className="wl-grad">The system executes.</span>
        </Reveal>
      </section>

      <section className="wl-section" id="questions">
        <Reveal className="wl-head">
          <span className="wl-kicker">Hard questions</span>
          <h2>Asked, and answered in the app.</h2>
        </Reveal>
        <Questions />
      </section>

      <section className="wl-section wl-final">
        <Reveal className="wl-final-card">
          <h2>See a stuck bay get moving in two minutes.</h2>
          <p>No password: pick a person. Everything resets with one tap.</p>
          <div className="wl-hero-cta center">
            <a className="wl-btn" href="#/story">
              <Icon.Sparkle width={16} height={16} /> Start the guided story
            </a>
            <a className="wl-btn ghost" href="#/live">
              Live demo
            </a>
            <HowToUseButton className="wl-btn ghost" />
          </div>
        </Reveal>
      </section>

      <footer className="wl-foot">
        <span>
          <b>Missing Piece</b> · making every service bay count
        </span>
        <span>Team ImaginAI · TEK-QUBIT: Women of Impact 2026</span>
      </footer>
    </div>
  );
}
