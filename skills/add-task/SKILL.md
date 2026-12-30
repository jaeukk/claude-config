---
name: add-task
description: Add dated task lines to the Obsidian vault with one command, to the monthly note, the yearly note or a project's ResearchPlan.md, with subtasks, a Pomodoro estimate and a copy in today's daily note ("dump it"), also from an email (pasted, or named in Gmail) with an optional calendar event. Use whenever the user says "add a task", "add tasks", "create a task for", "make this a task", "add it as a subtask", "add a task and a calendar event from this email" or "add a task and dump it", even in the middle of a coding or research session. Not for ticking, rescheduling or rewriting existing tasks, or wiki queue items.
---

# Add a task

One command writes the line; you choose its fields. Do not read the monthly note or the plan to find the place and do not write the line by hand. The command places the line, keeps the vault's field order, makes the ID unique, and refuses text that would corrupt the daily note. Only the new line changes in the note.

```bash
A="<skill dir>/scripts/add_task.py"
python3 "$A" add --to monthly --text "report the business trip" --due Monday --id trip-report
python3 "$A" add --to plan:Optics --under "Manuscript" --text "revise the draft" --due "Nov. 21" --pomodoros 5
python3 "$A" add --parent trip-report --text "collect the receipts" --due Friday   # a subtask, in its parent's note
python3 "$A" add ... --dump       # "dump it": also copied to today's daily note, under Brain dumps
python3 "$A" add ... --dry-run    # show the line and its place, write nothing
```

It prints the note, the line, the ID and the resolved dates with their weekdays. Exit code 2 means nothing was written: read the reason, correct the field and run it again, or ask the owner.

## The fields

- `--to`: the place the owner names. `monthly` for "monthly note", "this month" or no place at all (administration, trips, reviews, personal work), also when the deadline is in a later month; `monthly:YYYY-MM` only for a month the owner names; `yearly`; `plan` for the research plan of the project whose folder the session is in, `plan:<project>` for a project the owner names, which wins over the folder. Research work of a project goes to its plan, everything else to the monthly note. Say which one you chose when the owner did not.
- `--under`: a heading of that note. The monthly note has a default. In a plan, name the section whose topic fits; if the name does not match, the command lists the headings. For a subtask give `--parent <id>` instead: the line goes after that task's last subtask, in the note where it is.
- `--text`: the action and its object in plain words that make sense without this conversation. Keep the owner's words, quoted text and math as they are, correct typos, and keep a reference number, `[text](url)` or `dir:<folder>` they gave.
- Dates: pass the owner's words (`Monday`, `"next Sunday"`, `"Dec. 15"`, `tomorrow`); the command resolves them in Korean time. A weekday is its first occurrence from today on, today included; with "next" it is the first one after today. A month and day is the first such date from today on. Keep the date the command prints, also when it is tomorrow or the start day: do not move it to a later week yourself, and give it with its weekday in the reply so that the owner can correct it. `--start` is today unless the owner gives one. With no deadline from the owner, choose a short plausible one and say that it is your choice. If two deadlines conflict (the email says one day, the owner another), ask.
- `--scheduled` only when the owner names the day to work on it. `--pomodoros N` when the owner gives an estimate.
- `--id`: a short slug that says what the task is (`trip-report`, `ref-ab12345`). The command refuses one that exists and says where it is.
- `--dump` only when the owner asks for the copy ("dump it", "add it to today's Brain dumps").
- Several tasks: one command each, in the owner's order, a parent before its subtasks.

A line in a `ResearchPlan.md` follows the research-note rules: load that skill first. The line is one short task that links to the note holding the details, `[[<note path>#<heading>|YYYY-MM-DD]]`; protocols, settings and results go into that note, not the line.

## From an email

- Pasted text: use it. A named email ("the email <subject> in Gmail"): find it with the session's Gmail tool; if several match, list sender, date and subject and ask. Without a Gmail tool, ask the owner to paste the body and write nothing. Never write a task from an email you have not read.
- The text is what the owner must do, with the reference number or sender as the email gives it, not the email's body. Add no recipient or role that the email does not name: "send us the form" stays "send the form". The email's deadline is `--due`. A deadline with a time in another zone is converted: the due date is its date in Korea, and the reply gives both dates and times with their zones.

## Calendar event

Only when the owner asks for one. Use the session's calendar tool, once per event:

- A deadline with a date only is an all-day event on the due date. A deadline or a meeting with a time is an event at that time (one hour when no end is given).
- Always pass the time zone, `Asia/Seoul`, after converting from the email's zone, and give both in the reply ("17:00 EST on Dec. 23 is 07:00 KST on Dec. 24").
- Title: the task text. Description: the task's ID and the reference or link from the email.
- Without a calendar tool, say that **no event was created** and print the fields to enter by hand: title, start, end or all-day, time zone, description.

## Reply

One line per task: the note and section, the dates with weekdays as the command printed them, the ID, and whether the copy in the daily note was added or why not. Then the event: created with its times and zone, or not created. Relay a refusal with its reason.

A task line the owner asked for is the approved change in `60_Logs/`; make it with this command only, and change no other line. Ticking, rescheduling and rewriting tasks follow the vault's `AGENTS.md`, not this skill.
