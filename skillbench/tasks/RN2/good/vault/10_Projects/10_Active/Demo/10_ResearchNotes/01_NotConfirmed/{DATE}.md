---
created: {DATE}
last_modified: {DATE} 16:20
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
- The single-pattern fit of $S(k) = A k^2/(1 + A k^2)$ gave $A = 0.1203 \pm 0.0021$ ([[10_Projects/10_Active/Demo/10_ResearchNotes/01_NotConfirmed/2026-12-18|2026-12-18]]); its error bar ignored the pattern-to-pattern scatter.

# Plan
- Rerun the fit with error bars from 16 independent patterns (ResearchPlan task `^demo-sk-fit`).

# Notes
## I. Rerun setup
- 16 independent annealed patterns, $N = 4096$ each, same annealing schedule as 2026-12-17.
- $S(k)$ averaged over the 16 patterns; error bar per $k$ bin = standard error of the mean over the patterns.
- Fit model and range unchanged: $0.2 \le k a \le 3$, weighted least squares.
- code: `fit_sk.py --patterns 16` (cluster run, started 09:05)

# Findings
## Rerun with 16 patterns (added {DATE})
- $A = 0.1197 \pm 0.0009$, reduced $\chi^2 = 0.97$ (measured, 16-pattern rerun).

# Next Steps
- Compare $A$ with the annealing-rate series once the rerun is in.

# References
