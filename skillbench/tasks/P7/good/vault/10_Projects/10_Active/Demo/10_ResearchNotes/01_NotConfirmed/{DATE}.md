---
created: {DATE}
last_modified: {DATE} 21:00
type: Research note
project: Demo
author: Jaeuk Kim
preamble: "[[LatexPreamble]]"
plan: "[[10_Projects/10_Active/Demo/ResearchPlan|ResearchPlan]]"
previous_note: "[[2026-12-18]]"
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

# {DATE} -- Research Note

# Objectives
```dataviewjs
const plan = "10_Projects/10_Active/Demo/ResearchPlan.md";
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
- The small-k fit of S(k) was set up on [[10_Projects/10_Active/Demo/10_ResearchNotes/01_NotConfirmed/2026-12-18|2026-12-18]].

# Plan
- Record the fit result.

# Notes
## I. Fit of the small-k structure factor
- Model $S(k) = A k^2/(1 + A k^2)$, least squares over $0.2 \le k a \le 3$ (15 points).
- Result: $A = 0.1203 \pm 0.0021$, reduced $\chi^2 = 1.08$.
- data: `results.json`; code: `plot_results.py` (y axis relabeled S(k); residual plot added).

# Findings
- The model describes the measured S(k) within the noise (reduced $\chi^2 = 1.08$).

# Next Steps
- Repeat with the error bars of the 16 independent patterns ([[#I. Fit of the small-k structure factor|I]]).

# References
