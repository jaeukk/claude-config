<%*
const createdDate = tp.date.now("YYYY-MM-DD");
let filename = tp.file.title;
if (filename !== createdDate) {
  await tp.file.rename(createdDate);
  filename = tp.file.title;
}

const path = tp.file.path(true).replace(/\\/g, "/");
const parts = path.split("/");
const anchorIdx = parts.findIndex(p => p === "10_Active" || p === "20_Pending");
const project = (anchorIdx >= 0 && parts[anchorIdx + 1]) ? parts[anchorIdx + 1] : tp.system.prompt("Project name");
const projectRoot = anchorIdx >= 0 ? parts.slice(0, anchorIdx + 2).join("/") : tp.file.folder(true);

// NEW FEATURE 1: Find the latest research note in the same directory
const folderPath = tp.file.folder(true);
const allFiles = app.vault.getMarkdownFiles().filter(f => f.parent.path === folderPath && f.basename !== createdDate);

// Sort the files chronologically (descending) based on their YYYY-MM-DD filenames
allFiles.sort((a, b) => b.basename.localeCompare(a.basename));

// Grab the most recent file if it exists, otherwise leave blank
const previousNoteLink = allFiles.length > 0 ? `"[[${allFiles[0].basename}]]"` : '""';
-%>
---
created: <% createdDate %>
last_modified: <% tp.file.last_modified_date("YYYY-MM-DD HH:mm") %>
type: Research note
project: <% project %>
author: Jaeuk Kim
preamble: "[[LatexPreamble]]"
plan: "[[<% projectRoot %>/ResearchPlan|ResearchPlan]]"
previous_note: <% previousNoteLink %>

---
```button
name \+ Log
type command
action QuickAdd: Capture to Daily Note
color purple
width 3
height 1
```
^button-compact

# <% createdDate %> -- Research Note

# Objectives
```dataviewjs
const plan = "<% projectRoot %>/ResearchPlan.md";
const p = dv.page(plan);
if (!p) dv.paragraph("⚠️ no ResearchPlan.md at " + plan);
else {
  const noteDate = dv.date(dv.current().file.name);  // YYYY-MM-DD this research note represents
  // Rule 2 (incomplete): show if a 🛫 start or ⏳ scheduled date is ≤ noteDate.
  // When neither is present, fall back to the 📅 due date (≤ noteDate). No dates at all ⇒ hidden.
  const startedBy = t => {
    const refs = [t.start, t.scheduled].filter(d => d);
    return refs.length ? refs.some(d => d <= noteDate) : (t.due && t.due <= noteDate);
  };
  // Flat render: Dataview's taskList (nestItems) picks top-level rows by t.parent and nests via t.children.
  // Detach every match (clear parent + children) so each renders exactly once at top level. Without clearing
  // t.parent, a matched subtask whose parent is ALSO matched is treated as a non-root, but its parent's children
  // were emptied — so it renders nowhere and vanishes (the "skipped subtask started today" bug).
  const flat = list => { for (const t of list) { t.parent = undefined; t.children = []; t.subtasks = []; } return list; };

  const all  = p.file.tasks;
  const open = all.where(t => !t.completed && startedBy(t));                                          // Rule 2
  const done = all.where(t => t.completed && t.completion && t.completion.hasSame(noteDate, "day"));  // Rule 3

  // due is no longer a membership gate; it only splits open work into Overdue vs Due (due-less ⇒ "Due")
  const overdue = open.where(t => t.due && t.due < noteDate).sort(t => t.due);
  const due     = open.where(t => !t.due || t.due >= noteDate).sort(t => t.due ?? noteDate);
  if (overdue.length) { dv.header(2, "Overdue");   dv.taskList(flat(overdue), false); }
  if (due.length)     { dv.header(2, "Due");       dv.taskList(flat(due), false); }
  if (done.length)    { dv.header(2, "Completed"); dv.taskList(flat(done), false); }
  if (!overdue.length && !due.length && !done.length) dv.paragraph("✅ nothing overdue or due");
}
```
# Context
- Background, prior results, and assumptions.

# Plan
- Steps, experiments, or derivations you will attempt.

# Notes
- Core observations, derivations, and intermediate results.

# Findings
- Conclusions, caveats, and decisions.

# Next Steps
- Actions, follow-ups, and owners.

# References
- Key papers, links, and related notes.
