/**
 * Lines the backend writes in English (plan changes, the agent's reasons, the log, notes, chat
 * from staff) shown in the app language. Fixed UI text is translated by the dictionary
 * (strings.js); this covers the rest.
 *
 * It watches the page and sends each English line once to POST /translate (Sarvam, checked so
 * every time stays the same), then swaps the line in place. Lines without an everyday English
 * word (names, car models, part numbers, times) are left alone. Anything inside
 * translate="no" stays as written, e.g. the English text the manager is about to send.
 */
import { api } from "../api.js";
import { PARTS } from "./strings.js";

const ENGLISH_WORD = /\b[a-z]{2,}\b/; // a lowercase word: names and part numbers don't have one
const INDIC = /[ऀ-෿]/; // already in Hindi, Kannada or Tamil script
const SKIP = "script,style,textarea,input,select,option,code,[translate='no']";
const ATTRS = ["placeholder", "title", "aria-label"];
// Names kept as data but said in the app language: bays, stores, and the part names the app knows
const PLACES = {
  hi: [[/\b(\S+) paid\b/g, "$1 चुकाया गया"], [/\bBay (\d+)\b/g, "बे $1"], [/^Bay$/g, "बे"], [/\bStore ([A-Z])\b/g, "स्टोर $1"], [/\bSister Store\b/g, "सिस्टर स्टोर"], [/\bDowntown\b/g, "डाउनटाउन"]],
  kn: [[/\b(\S+) paid\b/g, "$1 ಪಾವತಿಸಲಾಗಿದೆ"], [/\bBay (\d+)\b/g, "ಬೇ $1"], [/^Bay$/g, "ಬೇ"], [/\bStore ([A-Z])\b/g, "ಸ್ಟೋರ್ $1"], [/\bSister Store\b/g, "ಸಹೋದರ ಸ್ಟೋರ್"], [/\bDowntown\b/g, "ಡೌನ್‌ಟೌನ್"]],
  ta: [[/\b(\S+) paid\b/g, "$1 செலுத்தப்பட்டது"], [/\bBay (\d+)\b/g, "பே $1"], [/^Bay$/g, "பே"], [/\bStore ([A-Z])\b/g, "ஸ்டோர் $1"], [/\bSister Store\b/g, "சகோதர ஸ்டோர்"], [/\bDowntown\b/g, "டவுன்டவுன்"]],
};
const DATA_WORDS = Object.fromEntries(
  Object.entries(PLACES).map(([code, places]) => [
    code,
    [
      ...Object.entries(PARTS[code] || {})
        .sort((a, b) => b[0].length - a[0].length)
        .map(([en, local]) => [new RegExp(`\\b${en}s?\\b`, "gi"), local]),
      ...places,
    ],
  ]),
);

let lang = "en";
let names = []; // [regex, name in the app language's script] for the people the apps show
let observer = null;
const original = new Map(); // text node -> its English; element -> {attr: English}
const cache = new Map(); // "lang\u0001text" -> translation, or null to keep the English
const waiting = new Map(); // English line -> nodes to update when its translation comes
let timer = null;

function cacheKey(text) {
  return `${lang}\u0001${text}`;
}

function loadCache() {
  try {
    const saved = JSON.parse(localStorage.getItem(`mp-tx-${lang}`) || "{}");
    Object.entries(saved).forEach(([k, v]) => cache.set(`${lang}\u0001${k}`, v));
  } catch {
    /* a broken cache is rebuilt */
  }
}

function saveCache() {
  const out = {};
  const prefix = `${lang}\u0001`;
  for (const [k, v] of cache) if (k.startsWith(prefix) && v) out[k.slice(prefix.length)] = v;
  const entries = Object.entries(out).slice(-1500);
  try {
    localStorage.setItem(`mp-tx-${lang}`, JSON.stringify(Object.fromEntries(entries)));
  } catch {
    /* storage full: the in-memory cache still works */
  }
}

function localNames(text) {
  return names.reduce((s, [re, to]) => s.replace(re, to), text);
}

async function loadNames() {
  const asked = lang;
  try {
    const res = await api.names(asked);
    if (asked !== lang) return;
    names = Object.entries(res.names)
      .sort((a, b) => b[0].length - a[0].length)
      .map(([en, local]) => [new RegExp(`\\b${en}\\b`, "g"), local]);
    scan(document.body);
  } catch {
    /* no key or offline: names stay as written */
  }
}

function dataWords(text) {
  return (DATA_WORDS[lang] || []).reduce((s, [re, to]) => s.replace(re, to), text);
}

// Quoted speech ("Voice note: “…”") is the speaker's own words, so it doesn't count as translated
const needsTranslation = (text) => ENGLISH_WORD.test(text) && !INDIC.test(text.replace(/“[^”]*”/g, ""));

/** The text to show for an English line now: its translation, the line with data words swapped, or itself. */
function shown(text, target) {
  const trimmed = text.trim();
  if (!trimmed) return text;
  if (!needsTranslation(trimmed)) return localNames(dataWords(text));
  const hit = cache.get(cacheKey(trimmed));
  if (hit !== undefined) return localNames(hit ? text.replace(trimmed, hit) : text);
  if (!waiting.has(trimmed)) waiting.set(trimmed, new Set());
  waiting.get(trimmed).add(target);
  clearTimeout(timer);
  timer = setTimeout(flush, 250); // let typing animations and quick re-renders settle first
  return text;
}

// Still on screen with this English (a typing animation leaves many half lines behind)
function current(line, t) {
  if (t.attr) return t.el.isConnected && (original.get(t.el) || {})[t.attr]?.trim() === line;
  return t.isConnected && original.get(t)?.trim() === line;
}

async function flush() {
  for (const [line, targets] of waiting) {
    for (const t of targets) if (!current(line, t)) targets.delete(t);
    if (!targets.size) waiting.delete(line);
  }
  const lines = [...waiting.keys()].slice(0, 60);
  if (!lines.length || lang === "en") return;
  const targets = lines.map((l) => waiting.get(l));
  lines.forEach((l) => waiting.delete(l));
  const asked = lang;
  let res;
  try {
    res = await api.translate(asked, lines);
  } catch {
    return; // offline or no key: the English stays
  }
  if (asked !== lang) return;
  lines.forEach((line, i) => {
    cache.set(cacheKey(line), res.texts[i] || null);
    targets[i].forEach((t) => (t.attr ? applyAttr(t.el, t.attr) : applyText(t)));
  });
  saveCache();
  for (const target of original.keys()) if (!target.isConnected) original.delete(target);
  if (waiting.size) timer = setTimeout(flush, 50);
}

function skipped(el) {
  return !el || el.closest(SKIP);
}

function applyText(node) {
  if (!node.isConnected || skipped(node.parentElement)) return;
  const now = node.nodeValue;
  if (node.__mpShown !== now) original.set(node, now); // React (or anyone) wrote new English
  const english = original.get(node) ?? now;
  const next = shown(english, node);
  node.__mpShown = next;
  if (next !== now) node.nodeValue = next;
}

function applyAttr(el, attr) {
  if (!el.isConnected || el.closest("script,style,[translate='no']")) return;
  const now = el.getAttribute(attr);
  if (now == null) return;
  const saved = original.get(el) || {};
  if ((el.__mpShownAttr || {})[attr] !== now) saved[attr] = now;
  original.set(el, saved);
  const next = shown(saved[attr] ?? now, { el, attr });
  el.__mpShownAttr = { ...(el.__mpShownAttr || {}), [attr]: next };
  if (next !== now) el.setAttribute(attr, next);
}

function scan(root) {
  if (root.nodeType === Node.TEXT_NODE) return applyText(root);
  if (root.nodeType !== Node.ELEMENT_NODE) return;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) applyText(walker.currentNode);
  const els = [root, ...root.querySelectorAll(ATTRS.map((a) => `[${a}]`).join(","))];
  els.forEach((el) => ATTRS.forEach((a) => el.hasAttribute?.(a) && applyAttr(el, a)));
}

function restore() {
  for (const [target, english] of original) {
    if (!target.isConnected) continue;
    if (target.nodeType === Node.TEXT_NODE) {
      if (target.__mpShown === target.nodeValue) target.nodeValue = english;
      target.__mpShown = undefined;
    } else {
      Object.entries(english).forEach(([a, v]) => target.setAttribute(a, v));
      target.__mpShownAttr = undefined;
    }
  }
  original.clear();
  waiting.clear();
}

/** Follow the app language: start, switch or stop translating the page. */
export function autoTranslate(next) {
  if (next === lang) return;
  observer?.disconnect();
  observer = null;
  restore();
  lang = next;
  names = [];
  if (lang === "en") return;
  loadCache();
  loadNames();
  scan(document.body);
  observer = new MutationObserver((records) => {
    for (const r of records) {
      if (r.type === "characterData") applyText(r.target);
      else if (r.type === "attributes") applyAttr(r.target, r.attributeName);
      else r.addedNodes.forEach(scan);
    }
  });
  observer.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
}
