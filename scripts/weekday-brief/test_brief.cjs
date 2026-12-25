"use strict";
// node --test test_brief.cjs. All writes use isolated temporary directories.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { plan, finish, epoch } = require("./brief.cjs");

const start = "2025-01-01T07:30:00+09:00";
const now = epoch("2025-01-04T07:30:00+09:00");
const day = 86400;
const first = "2025-01-01 07:30:00 to 2025-01-04 07:30:00 KST";
const defaults = { gmail: "complete:1", updates: "complete:1" };
const empty = { gmail: "complete:0", updates: "complete:0" };

function sequence(name, check) {
  test(name, t => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "brief α "));
    t.after(() => {
      for (const name of fs.readdirSync(dir)) fs.unlinkSync(path.join(dir, name));
      fs.rmdirSync(dir);
    });
    const file = path.join(dir, "coverage.json");
    function run(time = now, { confirmed = [], items = [], commit = true, ...statuses } = {}) {
      return finish(file, plan(file, time).run, { ...defaults, ...statuses }, confirmed, items, commit);
    }
    check(run, file, t);
  });
}

sequence("first 72 hours and separate Inbox labels", (run, file) => {
  const p = plan(file, now);
  assert.equal(p.until, "2025-01-04T07:30:00+09:00");
  for (const [key, label] of [["gmail", "CATEGORY_PERSONAL"], ["updates", "CATEGORY_UPDATES"]]) {
    assert.equal(p[key].from, start);
    assert.equal(p[key].query, `after:${now - 259201} before:${now}`);
    assert.deepEqual(p[key].label_ids, ["INBOX", label]);
  }
  assert.deepEqual(Object.keys(p).sort(), ["gmail", "run", "timezone", "until", "updates"]);
  assert.equal(fs.existsSync(file), false);
  assert.deepEqual(run(now, { updates: "complete:2" }).coverage,
    [`Gmail Primary 1 checked, Updates 2 checked | ${first}`]);
});

sequence("repeated outage preserves initial start", run => {
  for (const t of [now, now + 60]) {
    const out = run(t, { gmail: "unavailable", updates: "unavailable" });
    assert.deepEqual(out.coverage, ["Gmail Primary unavailable, Updates unavailable | last complete never"]);
  }
  const period = "2025-01-01 07:30:00 to 2025-01-04 07:32:00 KST";
  assert.deepEqual(run(now + 120).coverage, [
    `Gmail Primary restored, 1 checked, Updates restored, 1 checked | ${period}`
  ]);
});

sequence("one millisecond before, exact start, deferred end and afternoon", run => {
  const items = [
    ["gmail", "early", "2024-12-31T22:29:59.999Z"],
    ["gmail", "included", start],
    ["gmail", "deferred", "2025-01-03T22:30:00Z"]
  ];
  assert.deepEqual(run(now, { items }).keep, [2]);
  const next = run(now + 60, { items });
  assert.deepEqual(next.keep, [3]);
  assert.deepEqual(next.coverage,
    ["Gmail Primary 1 checked, Updates 1 checked | 2025-01-04 07:30:00 to 2025-01-04 07:31:00 KST"]);
  assert.deepEqual(run(now + 28800, { items }).coverage,
    ["Gmail Primary 1 checked, Updates 1 checked | 2025-01-04 07:31:00 to 2025-01-04 15:30:00 KST"]);
});

sequence("one minute either side of a run and offset equivalence", run => {
  const items = [["gmail", "x", "2025-01-04T07:29:00+09:00"], ["gmail", "y", "2025-01-03T22:31:00Z"]];
  assert.deepEqual(run(now, { items }).keep, [1]);
  assert.deepEqual(run(now + day, { items }).keep, [2]);
  assert.equal(epoch("2025-01-04T07:30:00.9999999+09:00"), now);
});

sequence("Primary outage does not hold back Updates", run => {
  assert.deepEqual(run(now, { gmail: "failed" }).coverage, [
    `Gmail Primary failed | last complete never / Updates 1 checked | ${first}`]);
  assert.deepEqual(run(now + 60).coverage, [
    "Gmail Primary restored, 1 checked | 2025-01-01 07:30:00 to 2025-01-04 07:31:00 KST / Updates 1 checked | 2025-01-04 07:30:00 to 2025-01-04 07:31:00 KST"]);
});

sequence("incomplete Updates page", (run, file) => {
  assert.deepEqual(run(now, { updates: "partial:9" }).coverage,
    [`Gmail Primary 1 checked | ${first} / Updates partial | 9 seen in ${first} | cutoff unchanged`]);
  const next = plan(file, now + 60);
  assert.equal(next.gmail.from, "2025-01-04T07:30:00+09:00");
  assert.equal(next.updates.from, start);
});

sequence("positive empty controls are source-specific", (run, file) => {
  assert.deepEqual(run(now, { ...empty, confirmed: ["gmail"] }).coverage, [
    `Gmail Primary verified empty | ${first} / Updates unseen | last complete never`]);
  assert.equal(plan(file, now + 60).updates.from, start);
});

sequence("all sources verified empty", run => {
  assert.deepEqual(run(now, { ...empty, confirmed: Object.keys(empty) }).coverage, [
    `Gmail Primary verified empty, Updates verified empty | ${first}`]);
});

sequence("five-day recovery searches the full weekend", run => {
  run(now);
  run(now + day, { gmail: "failed", updates: "failed" });
  const period = "2025-01-04 07:30:00 to 2025-01-09 07:30:00 KST";
  assert.deepEqual(run(now + 5 * day).coverage, [
    `Gmail Primary restored, 1 checked, Updates restored, 1 checked | ${period}`]);
});

sequence("no skip at the exact 14-day boundary", run => {
  run(now);
  const period = "2025-01-04 07:30:00 to 2025-01-18 07:30:00 KST";
  assert.deepEqual(run(now + 14 * day).coverage, [
    `Gmail Primary 1 checked, Updates 1 checked | ${period}`]);
});

sequence("37-day gap with a partial recovery", run => {
  run(now);
  const gap = " | skipped 2025-01-04 07:30:00 to 2025-01-27 07:30:00 KST";
  const period = "2025-01-27 07:30:00 to 2025-02-10 07:30:00 KST";
  assert.deepEqual(run(now + 37 * day, { updates: "partial:1" }).coverage, [
    `Gmail Primary 1 checked | ${period}${gap} / Updates partial | 1 seen in ${period}${gap} | cutoff unchanged`]);
});

sequence("unavailable Updates preserves its start and discloses skipped dates on recovery", (run, file) => {
  run(now, { updates: "unavailable" });
  const second = run(now + 36 * day, { updates: "unavailable" });
  assert.match(second.coverage[0], /Updates unavailable \| last complete never$/);
  const p = plan(file, now + 37 * day);
  assert.equal(p.gmail.from, "2025-02-09T07:30:00+09:00");
  assert.equal(p.updates.gap_from, start);
  assert.equal(p.updates.from, "2025-01-27T07:30:00+09:00");
  assert.ok(run(now + 37 * day, { updates: "complete:2" }).coverage[0].endsWith(
    "Updates restored, 2 checked | 2025-01-27 07:30:00 to 2025-02-10 07:30:00 KST | skipped 2025-01-01 07:30:00 to 2025-01-27 07:30:00 KST"));
});

sequence("Primary advances each day while Updates later catches up", (run, file) => {
  for (let n = 0; n < 4; n++) {
    const t = now + n * day;
    run(t, { gmail: "complete:0", confirmed: ["gmail"], updates: "unavailable" });
    const p = plan(file, t + day);
    assert.equal(epoch(p.gmail.from), t);
    assert.equal(p.updates.from, start);
  }
  const items = [["updates", "job", start], ["updates", "grant", "2025-01-05T08:00:00+09:00"]];
  const recovery = run(now + 7 * day, { updates: "complete:2", items });
  assert.deepEqual(recovery.keep, [1, 2]);
  assert.ok(recovery.coverage[0].endsWith(
    "Updates restored, 2 checked | 2025-01-01 07:30:00 to 2025-01-11 07:30:00 KST"));
  assert.equal(epoch(plan(file, now + 8 * day).updates.from), now + 7 * day);
});

sequence("ID deduplication after a partial search, reply, label move, expiry", (run, file) => {
  const items = Object.keys(defaults).map(source => [source, "sensitive-id", start]);
  const first = run(now, { gmail: "partial:1", updates: "partial:1", items });
  assert.deepEqual(first.keep, [1]);
  assert.ok(!fs.readFileSync(file, "utf8").includes("sensitive-id"));
  const after = run(now + 60, { items: [items[1], ["gmail", "reply", start]] });
  assert.deepEqual(after.keep, [2]);
  assert.deepEqual(after.coverage, [
    "Gmail Primary restored, 1 checked, Updates restored, 1 checked | 2025-01-01 07:30:00 to 2025-01-04 07:31:00 KST"]);
  run(now + 16 * day);
  for (const row of Object.values(JSON.parse(fs.readFileSync(file)).sources)) assert.deepEqual(row.seen, {});
});

sequence("unverified empty after partial stays unseen", run => {
  run(now, { updates: "partial:0" });
  assert.match(run(now + 60, { updates: "complete:0" }).coverage[0], /Updates unseen \| last complete never$/);
  assert.ok(run(now + 120, { updates: "complete:0", confirmed: ["updates"] }).coverage[0].endsWith(
    "Updates restored, verified empty | 2025-01-01 07:30:00 to 2025-01-04 07:32:00 KST"));
});

sequence("missing or naive time, bad IDs and inconsistent counts leave no state", (run, file) => {
  for (const bad of ["", "07:00", "2025-01-01T07:30:00", "2025-02-29T07:30:00Z"])
    assert.throws(() => run(now, { items: [["gmail", "m", bad]] }));
  for (const gmail of ["complete", "complete:-1", "partial", "unknown", "unavailable"])
    assert.throws(() => run(now, { gmail, items: [["gmail", "m", start]] }));
  assert.throws(() => run(now, { confirmed: ["updates"] }));
  assert.throws(() => run(now, { items: [["gmail", " ", start]] }));
  assert.throws(() => run(now, { items: Array(9).fill(["gmail", "id", start]) }));
  assert.equal(fs.existsSync(file), false);
});

sequence("a state with an obsolete source never becomes a new baseline", (run, file) => {
  run();
  const doc = JSON.parse(fs.readFileSync(file));
  doc.sources.other = doc.sources.gmail;
  const contents = JSON.stringify(doc);
  fs.writeFileSync(file, contents);
  assert.throws(() => plan(file, now + day));
  assert.equal(fs.readFileSync(file, "utf8"), contents);
});

sequence("invalid state never resets coverage", (run, file) => {
  run();
  const doc = JSON.parse(fs.readFileSync(file));
  delete doc.sources.gmail.last;
  for (const text of ["", "{", JSON.stringify(doc)]) {
    fs.writeFileSync(file, text);
    assert.throws(() => run(now + 60));
    assert.equal(fs.readFileSync(file, "utf8"), text);
  }
});

sequence("dry run, stale plan and regressing clock", (run, file) => {
  const other = plan(file, now + 60);
  assert.equal(run(now, { commit: false }).committed, false);
  assert.ok(!fs.existsSync(file));
  run();
  const raw = fs.readFileSync(file);
  assert.throws(() => finish(file, other.run, defaults, [], [], true));
  for (const t of [now, now - 1, Math.floor(Date.now() / 1000) + 86400]) assert.throws(() => run(t));
  assert.deepEqual(fs.readFileSync(file), raw);
});

sequence("interruption and exclusive writer lock preserve the last full state", (run, file, t) => {
  run();
  const raw = fs.readFileSync(file);
  const rename = t.mock.method(fs, "renameSync", () => { throw new Error("interrupted"); });
  assert.throws(() => run(now + 60), /interrupted/);
  rename.mock.restore();
  assert.deepEqual(fs.readdirSync(path.dirname(file)), ["coverage.json"]);
  fs.writeFileSync(file + ".lock", "other");
  assert.throws(() => run(now + 60), /EEXIST/);
  assert.deepEqual(fs.readFileSync(file), raw);
  assert.equal(fs.readFileSync(file + ".lock", "utf8"), "other");
});

function quiet(file, statuses, confirmed = [], at = now, items = []) {
  return finish(file, plan(file, at).run, statuses, confirmed, items, false, true);
}

sequence("a service digest stays out of both sections with one Gmail coverage line", (_, file) => {
  const result = quiet(file, { ...defaults, gmail: "complete:0" }, ["gmail"]);
  assert.equal(result, [
    "# Morning Brief", "## Key items",
    "No urgent items found.",
    "Gmail Primary verified empty, Updates 1 checked | " + first
  ].join("\n\n"));
});

sequence("verified silence, no access, missing evidence and partial pages", (_, file) => {
  const summary = (statuses, confirmed) => quiet(file, statuses, confirmed).split("\n\n")[2];
  assert.equal(summary(empty, Object.keys(empty)), "No urgent items found.");
  assert.equal(summary(empty), "No sources could be verified.");
  assert.equal(summary({ gmail: "complete:2", updates: "failed" }),
    "No urgent items found in Gmail Primary.");
  assert.equal(summary({ updates: "complete:1", gmail: "failed" }),
    "No urgent items found in selected Updates.");
  assert.equal(summary({ gmail: "failed", updates: "unavailable" }),
    "No sources could be verified.");
  assert.equal(summary({ gmail: "unseen", updates: "partial:2" }),
    "No urgent items found among messages checked in selected Updates.");
  assert.equal(summary({ gmail: "partial:0", updates: "failed" }),
    "No sources could be verified.");
});

sequence("a capped return never gives a blanket all-clear", (run, file) => {
  run(now);
  const reply = quiet(file, empty, Object.keys(empty), now + 15 * day);
  assert.match(reply, /among messages checked in Gmail Primary or selected Updates/);
  assert.match(reply, /skipped 2025-01-04 07:30:00 to 2025-01-05 07:30:00 KST/);
  assert.ok(!reply.includes("No urgent items found."));
});

sequence("duplicate or out-of-window items get the same quiet handling as zero candidates", (run, file) => {
  const items = [["updates", "repeat", start]];
  run(now, { updates: "partial:1", items });
  const reply = quiet(file, defaults, [], now + day, [...items, ["gmail", "old", start]]);
  assert.equal(reply.split("\n\n")[2], "No urgent items found.");
  const retained = quiet(file, defaults, [], now + day, [["updates", "reply", start]]);
  assert.deepEqual(retained.keep, [1]);
});

sequence("scheduled CLI emits ready Markdown instead of an empty JSON selection", (_, file) => {
  const run = plan(file, now).run;
  const response = execFileSync(process.execPath, [
    path.join(__dirname, "brief.cjs"), "--state", file, "finish", "--run", run,
    "--gmail", "complete:1", "--updates", "complete:1", "--commit"
  ], { encoding: "utf8" });
  assert.equal(response.trim(), ["# Morning Brief", "## Key items",
    "No urgent items found.",
    "Gmail Primary 1 checked, Updates 1 checked | " + first].join("\n\n"));
  assert.deepEqual(Object.keys(JSON.parse(fs.readFileSync(file)).sources).sort(), ["gmail", "updates"]);
});

sequence("verified empty needs an older in-range control from the matching source", (run, file) => {
  const older = "2024-12-31T22:29:59Z";
  const good = ["gmail", "earlier-message", older];
  for (const hit of [
    ["gmail", "id", older], ["gmail", "0", older], ["gmail", "", older],
    ["gmail", "ACTUAL_ID", older], ["gmail", "no result", older],
    ["gmail", "message", "2024-11-01T00:00:00Z"], ["gmail", "message", "unknown"],
    ["gmail", "message", start], ["gmail", "message", "2025-02-01T07:30:00+09:00"]
  ]) {
    const out = run(now, { gmail: "complete:0", confirmed: [hit], commit: false });
    assert.match(out.coverage[0], /Gmail Primary unseen/);
  }
  const report = run(now, { ...empty, confirmed: [good] });
  assert.match(report.coverage[0], /Gmail Primary verified empty .*Updates unseen/);
  const doc = JSON.parse(fs.readFileSync(file));
  assert.equal(doc.sources.gmail.last, now);
  assert.equal(doc.sources.updates.last, null);
  assert.deepEqual(doc.sources.gmail.seen, {});
});

sequence("a wider zero and an interrupted second category leave both cutoffs unchanged", (_, file) => {
  const reply = finish(file, plan(file, now).run, { gmail: "complete:0", updates: "partial:1" }, [], [], true, true);
  assert.equal(reply.split("\n\n")[2], "No urgent items found among messages checked in selected Updates.");
  assert.match(reply, /Gmail Primary unseen .*Updates partial/);
  const doc = JSON.parse(fs.readFileSync(file));
  for (const row of Object.values(doc.sources)) assert.equal(row.last, null);
});

sequence("CLI rejects the old empty switch and unclassified Updates before writing", (_, file) => {
  const args = [path.join(__dirname, "brief.cjs"), "--state", file, "finish",
    "--run", plan(file, now).run, "--gmail", "complete:0", "--updates", "complete:1"];
  for (const extra of [
    ["--confirmed-empty", "gmail"],
    ["--slack", "unavailable"],
    ["--item", "slack", "old-source", start],
    ["--item", "updates", "digest", start],
    ["--item", "updates:fyi", "digest", start],
    ["--control-hit", "gmail", "missing-time"],
    ["--item", "updates:research", "missing-time"],
    ["--control-hit", "gmail", "--item", start]
  ]) {
    assert.throws(() => execFileSync(process.execPath, args.concat(extra, "--commit"), { stdio: "pipe" }),
      e => e.status === 2 && e.stderr.toString().includes("Brief coverage unverified"));
    assert.equal(fs.existsSync(file), false);
  }
});

sequence("CLI maps eligible Updates in order and deduplicates across Gmail categories", (_, file) => {
  const out = execFileSync(process.execPath, [
    path.join(__dirname, "brief.cjs"), "--state", file, "finish", "--run", plan(file, now).run,
    "--gmail", "complete:2", "--updates", "complete:4",
    "--item", "updates:deadline", "due", start, "--item", "gmail", "due", start,
    "--item", "updates:research", "paper", start, "--item", "updates:job", "job", start,
    "--item", "gmail", "choice", start, "--commit"
  ], { encoding: "utf8" });
  const result = JSON.parse(out);
  assert.deepEqual(result.keep, [1, 3, 4, 5]);
  assert.equal(result.coverage[0], "Gmail Primary 2 checked, Updates 4 checked | " + first);
  const row = JSON.parse(fs.readFileSync(file)).sources.updates;
  assert.equal(Object.keys(row.seen).length, 3);
  assert.equal(row.last, now);
});

sequence("real CLI uses ASCII JSON and only commits on request", (_, file) => {
  const call = (...args) => {
    const stdout = execFileSync(process.execPath,
      [path.join(__dirname, "brief.cjs"), "--state", file, ...args], { encoding: "utf8" });
    assert.match(stdout, /^[\x00-\x7f]+$/);
    return JSON.parse(stdout);
  };
  const p = call("plan");
  const older = new Date(Date.parse(p.gmail.from) - 1000).toISOString();
  const flags = ["finish", "--run", p.run, "--gmail", "complete:0", "--control-hit", "gmail", "prior-message", older,
    "--updates", "partial:1", "--item", "updates:job", "alert", p.updates.from];
  const dry = call(...flags);
  assert.equal(fs.existsSync(file), false);
  assert.deepEqual(call(...flags, "--commit"), { ...dry, committed: true });
  assert.deepEqual(dry.keep, [1]);
  assert.match(dry.coverage[0], /Gmail Primary verified empty/);
  assert.ok(!fs.readFileSync(file, "utf8").includes("prior-message"));
  assert.equal(dry.coverage.length, 1);
});
