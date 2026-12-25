"use strict";
// Coverage for an existing weekday brief. No network access, message text or dependencies.
const fs = require("node:fs");
const path = require("node:path");
const { createHash, randomUUID } = require("node:crypto");

const sources = ["gmail", "updates"];
const labels = { gmail: "Gmail Primary", updates: "Updates" };
const gmail = { gmail: "CATEGORY_PERSONAL", updates: "CATEGORY_UPDATES" };
const unavailable = ["unavailable", "failed", "unseen"];
const states = [...unavailable, "complete", "partial"];
const day = 86400;
const nowSeconds = () => Math.floor(Date.now() / 1000);
const hash = value => createHash("sha256").update(value).digest("hex");
const isObject = value => value != null && typeof value === "object" && !Array.isArray(value);

function requireValid(condition, message) {
  if (!condition) throw new Error(message);
}

// Reject ambiguous timestamps and impossible calendar dates before Date.parse normalizes them.
function epoch(value) {
  const match = /^(\d{4})-(\d\d)-(\d\d)[T ]([01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?(Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.exec(value);
  requireValid(match, "ISO timestamp with offset or Z required");
  const [, year, month, date] = match;
  const lastDay = new Date(Date.UTC(+year, +month, 0)).getUTCDate();
  const millis = Date.parse(value.replace(" ", "T"));
  requireValid(Number.isFinite(millis) && +date > 0 && +date <= lastDay, "invalid timestamp");
  return Math.floor(millis / 1000);
}

// All scheduled runs use modern Seoul time, UTC+09:00 year round.
const iso = t => new Date((t + 9 * 3600) * 1000).toISOString().slice(0, 19) + "+09:00";
const stamp = t => iso(t).slice(0, 19).replace("T", " ");

function read(file, now) {
  requireValid(Number.isSafeInteger(now) && now > 3 * day, "invalid run time");
  let raw;
  try {
    raw = fs.readFileSync(file);
  } catch (e) {
    if (e.code !== "ENOENT") throw e;
    const doc = { version: 1, at: 0, sources: {} };
    for (const key of sources)
      doc.sources[key] = { last: null, start: now - 3 * day, status: null, seen: {} };
    return { doc, revision: "new" };
  }
  let doc;
  try {
    doc = JSON.parse(raw);
  } catch {
    throw new Error("invalid state JSON");
  }
  requireValid(doc?.version === 1 && Number.isSafeInteger(doc.at) && doc.at > 0 && doc.at < now &&
    isObject(doc.sources) && Object.keys(doc.sources).length === sources.length,
    "invalid state or run time did not advance");
  for (const key of sources) {
    const { last, start, status, seen } = doc.sources[key] || {};
    requireValid(Number.isSafeInteger(start) && start > 0 && start < doc.at &&
      (last === null || (Number.isSafeInteger(last) && start <= last && last <= doc.at)) &&
      states.includes(status) && (status === "complete") === (last === doc.at) &&
      isObject(seen) && Object.entries(seen).every(([id, t]) =>
        /^[a-f0-9]{64}$/.test(id) && Number.isSafeInteger(t) && t > 0 && t < doc.at),
      "invalid " + key + " state");
  }
  return { doc, revision: hash(raw).slice(0, 20) };
}

function windowFor(row, now) {
  const requested = row.last ?? row.start;
  return { requested, from: Math.max(requested, now - 14 * day) };
}

/** Compute independent half-open intervals at a single search start, in Unix seconds. */
function plan(file, now = nowSeconds()) {
  const { doc, revision } = read(file, now);
  const output = { run: `${now}-${revision}`, until: iso(now), timezone: "Asia/Seoul" };
  for (const key of sources) {
    const row = doc.sources[key];
    const { from, requested } = windowFor(row, now);
    const info = { from: iso(from), previous: row.status };
    if (requested < from) info.gap_from = iso(requested);
    info.label_ids = ["INBOX", gmail[key]];
    info.query = `after:${from - 1} before:${now}`;
    info.if_empty_id_only = `after:${now - 30 * day - 1} before:${now}`;
    output[key] = info;
  }
  return output;
}

function outcome(value, confirmed) {
  if (unavailable.includes(value)) {
    requireValid(!confirmed, "unexpected empty control");
    return [value, 0];
  }
  const parsed = /^(complete|partial):([0-9]+)$/.exec(value);
  requireValid(parsed && Number.isSafeInteger(+parsed[2]), "invalid search result");
  const count = +parsed[2];
  const empty = parsed[1] === "complete" && count === 0;
  requireValid(!confirmed || empty, "unexpected empty control");
  return [empty && !confirmed ? "unseen" : parsed[1], count];
}

// In the CLI, a wider search must supply an actual, older message in this source.
function controlHit(hit, key, row, now) {
  // Programmatic replays can pass a previously verified source name.
  if (typeof hit === "string") return hit === key;
  const [source, id, time] = hit;
  if (source !== key || !id?.trim() || /\s/.test(id) ||
    /^(?:0|1|id|actual_id|none|null|missing|unknown|unavailable|false|true|n\/a)$/i.test(id))
    return false;
  let t;
  try {
    t = epoch(time);
  } catch {
    return false;
  }
  // A hit in the original window contradicts the reported zero.
  return now - 30 * day <= t && t < windowFor(row, now).from;
}

function coverage(key, row, status, count, now) {
  const { requested, from } = windowFor(row, now);
  const gap = requested < from ? ` | skipped ${stamp(requested)} to ${stamp(from)} KST` : "";
  const label = labels[key];
  if (unavailable.includes(status)) {
    const last = row.last ? stamp(row.last) + " KST" + gap : "never";
    return [label + " " + status, "last complete " + last];
  }
  const interval = `${stamp(from)} to ${stamp(now)} KST${gap}`;
  if (status === "partial")
    return [label + " partial", `${count} seen in ${interval} | cutoff unchanged`];
  const recovery = row.status && row.status !== "complete" ? "restored, " : "";
  return [label + " " + recovery + (count ? count + " checked" : "verified empty"), interval];
}

// Write and flush a sibling file, then recheck the revision under an exclusive lock.
function save(file, doc, revision) {
  const lock = file + ".lock";
  const temp = file + "." + randomUUID() + ".tmp";
  const handle = fs.openSync(lock, "wx", 0o600);
  try {
    requireValid(read(file, doc.at).revision === revision, "concurrent change, replan");
    fs.writeFileSync(temp, JSON.stringify(doc, null, 2) + "\n", { flag: "wx", mode: 0o600, flush: true });
    fs.renameSync(temp, file);
  } finally {
    fs.closeSync(handle);
    fs.unlinkSync(lock);
    // A successful rename has already consumed the temporary path.
    if (fs.existsSync(temp)) fs.unlinkSync(temp);
  }
}

// Scope a quiet result to the searches that produced evidence. The footer names any gaps.
function quietBrief(checks, footer) {
  const checked = checks.filter(c => c.status === "complete" || (c.status === "partial" && c.count > 0));
  const complete = checks.every(c => c.status === "complete" && !c.gap);
  let summary = "No sources could be verified.";
  if (complete) {
    summary = "No urgent items found.";
  } else if (checked.length) {
    const names = checked.map(c => c.key === "updates" ? "selected Updates" : labels[c.key]);
    const list = names.join(" or ");
    const limited = checked.some(c => c.status === "partial" || c.gap);
    summary = "No urgent items found " + (limited ? "among messages checked in " : "in ") + list + ".";
  }
  return ["# Morning Brief", "## Key items", summary, ...footer].join("\n\n");
}

/** Return kept indices and coverage, or a ready-to-display quiet brief for the scheduled CLI. */
function finish(file, run, results, confirmed = [], items = [], commit = false, renderQuiet = false) {
  requireValid(/^\d+-(?:new|[a-f0-9]{20})$/.test(run), "invalid run ID");
  const [time, revision] = run.split("-");
  const now = Number(time);
  const current = read(file, now);
  requireValid(current.revision === revision, "stale plan, read state again");
  requireValid(!commit || now <= nowSeconds(), "cannot commit a future timestamp");
  requireValid(sources.every(s => Object.hasOwn(results, s)) && Object.keys(results).length === sources.length &&
    confirmed.every(c => sources.includes(Array.isArray(c) ? c[0] : c)), "unrecognized or missing coverage source");
  requireValid(items.length <= 8, "at most five key and three later items");
  const { doc } = current;
  const keep = [];
  const counts = { gmail: 0, updates: 0 };
  items.forEach(([source, identifier, at], i) => {
    requireValid(sources.includes(source) && identifier?.trim(), "expected source and message ID");
    const row = doc.sources[source];
    const { from } = windowFor(row, now);
    const t = epoch(at);
    const id = hash(identifier.trim());
    if (from <= t && t < now && !sources.some(s => Object.hasOwn(doc.sources[s].seen, id))) {
      counts[source]++;
      keep.push(i + 1);
      row.seen[id] = t;
    }
  });
  const checks = [];
  const lines = sources.map(key => {
    const row = doc.sources[key];
    const [status, count] = outcome(results[key], confirmed.some(hit => controlHit(hit, key, row, now)));
    requireValid(counts[key] <= count, "more proposed " + key + " items than observed messages");
    const { requested, from } = windowFor(row, now);
    checks.push({ key, status, count, gap: requested < from });
    const line = coverage(key, row, status, count, now);
    if (status === "complete") row.last = now;
    row.status = status;
    for (const [id, t] of Object.entries(row.seen)) if (t < now - 15 * day) delete row.seen[id];
    return line;
  });
  const [primary, updates] = lines;
  const mail = primary[1] === updates[1] ? primary[0] + ", " + updates.join(" | ") :
    primary.join(" | ") + " / " + updates.join(" | ");
  const footer = [mail];
  const reply = renderQuiet && !keep.length ? quietBrief(checks, footer) :
    { keep, coverage: footer, committed: commit };
  doc.at = now;
  if (commit) save(file, doc, revision);
  return reply;
}

function main(args) {
  let file = path.join(__dirname, "coverage.json");
  if (args[0] === "--state") file = args.splice(0, 2)[1];
  const action = args.shift();
  if (action === "plan" && !args.length) return plan(file);
  requireValid(action === "finish", "use plan or finish --run ID --gmail STATUS --updates STATUS");
  const results = {}, confirmed = [], items = [];
  let run, commit = false;
  while (args.length) {
    const flag = args.shift();
    if (flag === "--item" || flag === "--control-hit") {
      requireValid(args.length >= 3 && args.slice(0, 3).every(v => !v.startsWith("--")),
        "expected source or kind, ID and ISO timestamp after " + flag);
    }
    if (flag === "--item") {
      const [kind, id, at] = args.splice(0, 3);
      // Require an explicit reason for each Updates selection, including FYI.
      const alert = ["updates:deadline", "updates:research", "updates:job"].includes(kind);
      requireValid(alert || kind === "gmail",
        "choose gmail, updates:deadline, updates:research or updates:job");
      items.push([alert ? "updates" : kind, id, at]);
    } else if (flag === "--control-hit") confirmed.push(args.splice(0, 3));
    else if (flag === "--run" && !run) run = args.shift();
    else if (flag === "--commit" && !commit) commit = true;
    else if (flag.startsWith("--") && sources.includes(flag.slice(2)) && !Object.hasOwn(results, flag.slice(2)))
      results[flag.slice(2)] = args.shift();
    else throw new Error("unknown, repeated or incomplete argument");
  }
  return finish(file, run, results, confirmed, items, commit, commit);
}

if (require.main === module) {
  try {
    const reply = main(process.argv.slice(2));
    console.log(typeof reply === "string" ? reply : JSON.stringify(reply));
  } catch (e) {
    console.error("Brief coverage unverified. " + (e.code || e.message));
    process.exitCode = 2;
  }
}

module.exports = { plan, finish, epoch };
