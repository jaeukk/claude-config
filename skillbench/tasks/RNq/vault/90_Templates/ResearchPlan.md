<%*
const created = tp.date.now("YYYY-MM-DD");
if (tp.file.title !== "ResearchPlan") await tp.file.rename("ResearchPlan");
const path = tp.file.path(true).replace(/\\/g, "/");
const parts = path.split("/");
const anchorIdx = parts.findIndex(p => p === "10_Active" || p === "20_Pending");
const project = (anchorIdx >= 0 && parts[anchorIdx + 1]) ? parts[anchorIdx + 1] : tp.system.prompt("Project name");
const status = anchorIdx >= 0 ? (parts[anchorIdx] === "10_Active" ? "active" : "pending") : "";
-%>
---
created: <% created %>
last_modified: <% tp.file.last_modified_date("YYYY-MM-DD HH:mm") %>
project: <% project %>
type: Research plan
author: Jaeuk Kim
status: <% status %>
priority:
start: <% created %>
target:
collaborators:
funding:
manuscript:
zotero_collection:
tags: project/plan
aliases:
---

# <% project %> — Research Plan

> [!info] Source of truth for this project's tasks. **Run the Pomodoro timer in this file** (its picker only sees raw `- [ ]` lines). Research/daily notes just mirror these via dataviewjs.
> Task syntax: `#task` · ⏳ start · 📅 due · `(🍅:: N)` estimate · `^id` for per-task time rollup.
> **Task lines only.** One concise, descriptive line per task, linking to its details: the daily note (what ran, was decided, was found), a `12_Progress/` note (standing protocols and designs), or the code-side README. No protocols, parameter tables, run settings, job IDs, status reports, or decision logs here.
> Objectives dashboards show only tasks with a 📅 due and ⏳ start ≤ today.

## Goal
- 

## Progress
```dataview
TASK
FROM "<% (anchorIdx >= 0 ? parts.slice(0, anchorIdx + 2).join("/") : tp.file.folder(true)) %>/ResearchPlan.md"
GROUP BY choice(completed, "✅ done", "⬜ open")
```

## Milestones
### M1 — <name>
- [ ] #task example milestone task ⏳ <% created %> 📅 <% created %> (🍅:: 2)

## Tasks
- [ ] #task example dated task ⏳ <% created %> 📅 <% created %> (🍅:: 1)

## Backlog
<!-- no dates: tracked here, hidden from due/overdue dashboards until scheduled -->
- [ ] #task idea
