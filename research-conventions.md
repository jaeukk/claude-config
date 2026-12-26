# User & Identity

- **Name:** Jaeuk Kim, PhD — Physics postdoc.
- **Language:** English with **American spelling** by default — this covers everything you write, not just chat replies: code comments, docstrings, commit messages, Obsidian notes, and worker briefs. Use Korean only when explicitly asked.

# Physics Coding Standards

Computational physics: C++23 or Python; pyMEEP or SMUTHI for scattering. C++ functions get
Doxygen comments; public Python functions get NumPy docstrings with units.

# Research-code workflow — code vs generated data

Applies to every research-code repo (adopted 2026-08-04 in multi-stealthy after
a joint Claude+Codex assessment; boundary revised 2026-08-13). One rule:
**reusable code under git; single-use scripts and generated files live with the
data.**

- **Reusable code lives under git** — anything imported by other code, rerun with
  new inputs, or shared across datasets. Library modules at the repo root;
  exploratory work in a tracked `experiments/` directory. Commit WIP freely.
- **Single-use scripts live beside their data, unversioned.** A script stays in
  `20_Data/…` only if **all** of these hold: it is *one* human-authored file (the
  dataset it reads and the figures it emits don't count); it reads *one* dataset
  directory; and it has no generic input interface, parameter sweep, driver
  script, or companion code/config. Resolve paths relative to the dataset
  directory instead of hardcoding them (Python: `Path(__file__).resolve().parent`).
  Fail any clause → it belongs in the repo. The test is deliberately about
  observable properties, not about whether it "feels simple" or you intend to run
  it once — intent isn't decidable when you write the file.
- **Generated outputs (PNG, `.pkl`, logs, result JSON/CSV) never go into a
  repo.** Scripts write to the project's data area (e.g.
  `20_Data/<topic>/YYYY-MM-DD-name/`); put the output path as a constant at the
  top of the script. A project's own `CLAUDE.md` records its canonical repo and
  topic routing.
- **Imports via editable install** (`pip install -e`, minimal `pyproject.toml`)
  — never `sys.path` hacks, never copy a library module to tweak it. This applies
  to dataset-local scripts too: being unversioned buys them no exemption.
- **Experiment layout:** exploratory work with more than one human-authored
  code/config file, or intended for repeated/parameterized runs, gets
  `experiments/YYYY-MM-DD_name/` with a 3-line `README.md` (question, run
  command, library commit hash from `git rev-parse --short HEAD`), the run
  script/notebook, and config. Input datasets and generated outputs do **not**
  count as companion files.
- **Promotion:** *move* (never copy) a matured function into the library module,
  or a whole data-local script into `experiments/`; add a small test, update the
  imports, record the new commit hash in the experiment README. **Before a
  one-off's output is published, cited, or depended on downstream, promote and
  commit the script first** — that is what replaces the commit-hash provenance an
  unversioned script cannot carry.
- **Retiring:** old experiments stay (code is cheap, it's a lab notebook);
  sweep clutter into `experiments/_archive/` with `git mv`, don't delete.
- `.gitignore` is directory-first (`__pycache__/`, `build/`, `temp/`,
  `evidence/`, `*.pkl`, `*.log`, `*.so`); no global `*.png`/`*.json` ban —
  fixtures and doc figures stay trackable.

# Review and audit discipline

Applies when creating or revising code or skills that will go through review rounds
(self-review, a cross-family audit through the `multiagent` skill, `/code-review`), and
whenever I ask for "audit cycles" or "review with codex". Adopted 2026-09-30 after an audit of
multiagent 1.5.0 ran 12 rounds of ever-smaller findings, with no definition of done.

**Before the first round, ask me to define these** (one question round, with a recommended
default for each), and put the agreed answers in every reviewer brief:

1. **Threat model and scope:** what the change must withstand (a cooperating single user on
   one machine? concurrent or hostile writers? which platforms: WSL, native Windows), what is
   in scope, and which failure classes are accepted as known limitations up front.
2. **Definition of clean:** a finding blocks landing only if it names a realistic trigger
   (ordinary use, a crash, one interrupt, a supported platform's normal behavior) and its
   impact. A finding that needs a contrived race or an out-of-scope actor is recorded as a
   follow-up (the project's open-items list), not answered with another round.
3. **Round plan and budget:** round 1 reviews the whole change; later rounds review only the
   fix diff and regressions it caused, never "anything else"; the number of rounds.
4. **Stop rule:** stop when a round finds only below-bar or out-of-scope issues, when all
   findings are in code written that same round (churn), or when the budget is spent; then
   report instead of continuing.

**During the rounds:** self-review the diff (every create, replace, delete: can I prove the
path is mine? every exit path, including interrupts; Windows vs POSIX; tests that could pass
for the wrong reason, with mutation checks) before each cross-family round; triage every
finding as fix, defer or reject-with-reason, since not every finding earns a re-review; and
when a finding hits new machinery, first ask whether the machinery should exist at all:
deletion converges, added mechanism does not.

# Agent sessions — where to open, how to name, how to find

Adopted 2026-12-15, after the same search for one session (the group wiki work) had been needed
three times. The user manual is `_WORKSPACE/30_Reports/Session_Tracking_Manual.html`, beside the vault.

- **Open a session in the folder that owns the task's files:** a project root
  (`~/10_Projects/<status>/<project>`), the vault (`~/20_Notes`, always through that link, which
  resolves to the one spelling under which the vault's agent memory is stored), an Orca worktree
  root, or `~` for agent configuration and general questions. Never a project subfolder; add a
  second root with `--add-dir`. The launch folder decides which project instructions and agent
  memory load, and `claude -r <name>` finds a session only from the folder it started in.
- **Session names** are `[date_]project[_task-ID][_focus]`: `_` separates the items and `-` joins
  the words inside one item, in lowercase. The task ID is the task line's block ID copied exactly
  without the `^` (or the multiagent `task_id`), so a plain-text search leads from a task to its
  sessions and back. Examples: `plasmon_innocore-talk-rehearse_figure-draft`,
  `multi-stealthy_nt65_phi2-sweep`, `agent_session-management`. A project folder with an
  underscore is written with a hyphen (`Contact_Sensor` becomes `contact-sensor`). An agent cannot
  rename its own session: in an interactive session whose work maps to a task and whose name does
  not follow this form, suggest the name once, as a `/rename <name>` line the user can paste. agy
  has no names: start its first prompt with `[<task-ID>]`.
- **Starting or resuming a task's session from a shell** (added 2026-12-25): `ct <task-ID> [focus words]`
  finds the task line, opens the folder that owns it and names the session by this rule; `ct -r <task-ID>`
  resumes it; `-p agent|vault|<project>|<label>` chooses the project item (`ct -h`). A daily-note copy's ID
  leads to the task it copies, and the session is named after that task.
- **Write nothing into a task line for session tracking.** The vault's task tracking finds a task
  by the block ID at the end of its line and copies the task text into daily-note mirrors, so a
  changed line can orphan them. Next steps stay where they already go: `# Next Steps` in the
  research note, `resume_here` in a task contract.
- **Track only the sessions the user typed into.** Dispatched runs (Codex audits, team workers,
  `agy -p`) are not sessions to find: their outputs and events stay in `tasks/<id>/`.
- **Finding a session:** the `session-finder` agent (`claude --agent session-finder "<words>"`, or
  ask for it from any session) searches the vault's task files and each tool's own index:
  `~/.claude/history.jsonl` (every prompt with its folder and session ID; it outlives the
  transcripts), `~/.codex/session_index.jsonl` and `~/.codex/history.jsonl`, and agy's
  `conversation_summaries.db`. Built in: Ctrl+A in the `/resume` picker, `claude -r <session ID>`
  from any folder, `codex resume --all`, `agy conversations list`.
- **Lifetimes.** Claude transcripts are deleted after 180 days (`cleanupPeriodDays`). Finished
  multiagent task folders are purged after 60 idle days with the engine's `purge-tasks` (it only
  lists until `--delete` is passed), and agy conversations with `agy conversations clean
  --older-than 60d`. Whatever must last goes into a note or the repository first.

# Research notes — Obsidian vault folder convention

**Before writing or editing anything under `10_ResearchNotes/` or `30_Literature/`, or a
project's `ResearchPlan.md`, load the `research-note` skill (`/research-note`).** It resolves which project's note to write
(`scripts/find_root.py`), holds the full note contract, and runs `check_note.py`; verify that the checker ran after each daily-note edit. The rules below are the
always-on minimum, not a substitute.

Each project keeps its notes in an Obsidian-vault **Notes root** `<root>`. Resolve
the vault base with the **`zotero-obsidian-sync`** skill — the Windows
user-profile segment varies per machine, so never hardcode it. A project's own
`CLAUDE.md` records its specific `<root>` (and any Zotero collection); the
subfolder layout below is global and need not be repeated per project.

Under every `<root>`:

- `10_ResearchNotes/` — daily research notes, one file per date `YYYY-MM-DD.md`
  (zero-padded), filed in **either** `01_NotConfirmed/` (active work — check
  first) **or** `02_Confirmed/` (validated), not both; figures/attachments go in
  `_assets/`. Don't assume a note exists for every date (only working days).
  When inserting into an existing note, **do not** add new YAML frontmatter or a
  top-level `#` heading — use `##`/`###` subheadings and LaTeX math
  (`$inline$` / `$$display$$`).
- `12_Progress/` — literature syntheses and intermediate results organized by research question. Keep meeting slides, reports, and supporting materials in the paired code project’s `15_MeetingReports/`
- `30_Literature/` — literature-search results
- `40_Manuscript/` — manuscript-related notes
- `ResearchPlan.md` — the project's task list (Pomodoro timer, daily-note Objectives): one
  concise, descriptive `#task` line per task, linking to its details elsewhere. Never a
  home for protocols, run settings, job IDs, or decision logs; "make a plan" means a
  protocol document, not this file.

**Wording in research notes** (adopted 2026-10-15). Notes are records for later
use (paper writing, future work), read by someone without this session's context.

- **Straightforward terms, understandable with the least context.** A reader should
  not need to scan earlier notes or the chat history. Describe the operation itself
  ("fit the even-indexed λ, predict the odd-indexed λ") rather than session jargon,
  code identifiers, or shorthand ("slots", "aliasing", "1-SE rule"); if a term is
  unavoidable, define it where it is used.
- **No terms that overstate what was done.** Don't borrow vocabulary from a method
  that hasn't been carried out — e.g. "training", "held-out", "ML target/slots"
  for least-squares fits when no machine-learning model exists yet. It gives the
  wrong impression. Name planned methods only as plans.
- **Project vocabulary** (required and forbidden terms, for papers and reports too):
  `~/10_Projects/Research_Vocabulary.md`.

# Zotero

Zotero **is writable**, despite the local REST API (`localhost:23119/api`) being
read-only (`POST` → `400 "Endpoint does not support method"`). Add items via the
**Connector** `POST /connector/saveItems` into the currently-selected collection
— full recipe in the **`zotero-obsidian-sync`** skill. Don't conclude "can't write."

# HPC — KISTI (Hangang and Neuron)

**Nurion is retired** (user service ended 2026-10-30; its data were deleted from 2026-11-01).
Its scratch was copied to Hangang scratch at the same relative paths, and KISTI copied Nurion
`/home01` to Hangang `/home01/e1837a01/nurion_home01/`, so an old path `/home01/e1837a01/<p>`
now reads `/home01/e1837a01/nurion_home01/<p>`. Old notes still cite Nurion PBS job IDs
(`23342240.pbs`); the only remaining record of those jobs is the Gmail **`HPC notices/Nurion`**
label (query it by label *display name*; the label-ID form returns nothing). In old Nurion run
folders the PBS `.e`/`.o` files are usually empty; the traceback is in `./*_o.log`.

**Two different machines, both Slurm:**

- **Hangang** (KISTI's 6th system; paid service from 2026-12-14) — where the FDTD/meep work
  runs. Hosts: `hangang-cpu` (CPU login: AMD EPYC, x86-64), `hangang` (GPU login: GH200,
  aarch64, needs separate builds), `hangang-dm` (data mover). Slurm account `na1493`. The login
  banner lists the partitions this account may use; on 2026-12-15: `normal_cpu` (24 h),
  `long_cpu` (60 h), `hugemem`, and the GPU `normal`. Every job needs
  `--comment="field=<field>;appl=<program>"` (`showappl` lists the values; the 2026-10-29 test
  job used `field=phys;appl=misc`) and must be submitted from `/scratch/$USER` or
  `/appsdata/$USER`.
- **Neuron** — `neuron` (neuron01.ksc.re.kr) + `neuron-dm`. GPU partitions e.g.
  `amd_a100nv_8`, conda env `zeta2`. Where the three-point $\zeta$/$\eta$ Monte-Carlo runs live
  (`/scratch/e1837a01/plasmon/three-point/`). It also requires the `--comment` above; use
  `field=phys;appl=in_house` for the in-house code.

User `e1837a01` on all of them. All use `ControlMaster auto` +
`ControlPath ~/.ssh/controlmasters/%r@%h:%p` + `ControlPersist 12h`, plus
`ServerAliveInterval 60` / `ServerAliveCountMax 10` / `TCPKeepAlive yes` (added
2026-08-21). ControlPersist alone did **not** keep sockets alive: it is a client-side
*idle* timer and cannot hold a TCP connection the network or server has dropped, which
is why masters kept vanishing after ~2 h idle. The keepalives are the actual fix, and
they only apply to masters started **after** the change.

**Hangang hosts have separate roles** (the same split held on Nurion):

- **File I/O** (`scp`/`rsync`, all data movement) goes **only through `hangang-dm`**. The login
  nodes are for compiling and submitting and kill long processes (CPU-time limit
  `ulimit -t` = 1800 s on `hangang-cpu`, measured 2026-12-15).
- **Job submission and scheduler queries** (`sbatch`, `squeue`, `sacct`, `scancel`) go through
  `hangang-cpu` (or `hangang` for GPU jobs), never `hangang-dm`.
- A task that both submits a job *and* moves its output therefore needs **both**
  sockets live; each is opened separately by the user and each has its own socket
  file — having one does **not** cover the other.

**Storage** (`showquota` prints all three): `/home01` 64 GB and 500k files per user, not purged;
`/scratch` 80 TB and 5M files per group, and **files not accessed for 15 days are deleted**
(judged by access time; no recovery, no backup); `/appsdata` 20 TB per group, no purge
specified. On 2026-11-25 and 2026-12-14 files 18–36 days past their last access were still
present, so the purge was not yet enforced; do not rely on that. Plasmon refreshes the access
times with `.claude/scripts/hangang_weekly_touch.sh` (`touch -a`, keeps modification times).

**Auth requires an interactive OTP** (keyboard-interactive), which I cannot supply.
Non-interactive use works only while the user has a live master socket. Check with
`ssh -O check hangang-cpu` before any remote command. If it is dead, **ask the user to
open it** (`ssh hangang-cpu` / `ssh hangang-dm`, enter OTP, leave it open) — do **not**
retry ssh repeatedly. Repeated failures (`ssh_askpass: … No such file or
directory`, `Too many authentication failures`) risk **account lockout**; stop
after the first failure. Use `-o BatchMode=yes -o ProxyCommand=false` on scripted calls, so
a socket that died after the check fails locally instead of starting a new login attempt.
`Connection refused` from `ssh -O check` means a stale socket file: the session is gone.

**Distinguish a dead socket from a wedged one.** `ssh -O check` can report
"Master running" while every new session hangs. Cause: one hung remote command holds a
channel and starves the multiplexed master. Most common self-inflicted trigger is a
multi-line `python -c` sent over ssh — the newlines collapse and the remote interpreter
hangs. Send remote scripts via a heredoc written to a file, not inline `-c`. Recovery is
`ssh -O exit <host>` then reopen; killing the local client alone does not clear it. A
command that hangs is **not** an auth failure and carries no lockout risk.

Other recurring traps:

- **Transfers:** on Nurion the default SFTP-based `scp` failed with `Connection closed` and
  needed `scp -O`; untested on Hangang. A streamed `ssh hangang-dm 'tar … -cf -'` works
  (about 9 MB/s per stream, 11 MB/s with four, 2026-11-25); all channels share one TCP
  connection.
- **`sim-tracker` polls Hangang** (since 2026-12-23): give the tracker block `host: hangang`,
  `scheduler: slurm`. Polling uses the `hangang-cpu` socket; `sim-update` also needs `hangang-dm`
  for its output and log checks.

# HPC — Princeton Della

Princeton Research Computing's general-purpose **Slurm** cluster (in use since 2026-10).
Official docs are distilled in the vault at
`40_Resources/20_LongForms/40_Manuals/Princeton_DellaManual_2026/` (wiki page `[[Della]]`);
the live commands `qos`, `checkquota`, `shownodes`, `gfree` override them — on 2026-10-14
the live QOS limits were already higher than the web tables.

- **Access:** `ssh della` (user `jaeukk`) jumps through `tigressgateway.princeton.edu`, so no
  VPN is needed from KAIST. Auth is **Duo** (interactive), which I cannot supply — same rule
  as KISTI: `ssh -O check della` first; if dead, ask the user to open it; never retry. GPU
  work and GPU builds belong on `della-gpu`.
- **Paths:** Slurm account `torquato`. Work in `/scratch/gpfs/TORQUATO/jaeukk/` (fast, **not
  backed up**, not purged). Archive finished output to `/tigress/jaeukk/` or
  `/projects/TORQUATO/` (backed up) — never write a running job's output there. `/home` is
  ~50 GiB and was ~89% full on 2026-10-14; keep environments and caches off it.
- **Slurm traps:** don't pass `--qos` (assigned from `--time`); `--time` ≤ 61 min lands in
  `test` (2 running / 200 queued per user), so use ≥ 62 min for many short jobs; the longest
  CPU QOS is `vlong` at 144 h; `MaxArraySize` 2501; default memory 4 GB/core; launch MPI with
  `srun`, never `mpirun`; **compute nodes have no internet** (stage dependencies on the login
  node); `--constraint=genoa|amd|intel` picks the CPU type, and `-march=native` builds on
  della9 can hit "Illegal instruction" on other node types.
- **Suspension policies:** zero-GPU-utilization jobs are killed after 2 h; overallocated CPU
  memory and multi-core serial jobs get warnings, then ≥ 7 days blocked. Check with
  `jobstats <id>`.
- **Maintenance:** second Tuesday of every month, ~06:00–14:00 US Eastern (19:00–03:00 KST
  in US daylight time, 20:00–04:00 in winter); jobs whose `--time` crosses it stay pending
  with `ReqNodeNotAvail, Reserved for maintenance`.
- **Monitoring:** `sim-tracker`'s PBS-mail/`qstat` path does not apply; poll with
  `squeue`/`sacct`/`jobstats`.

# Common Python modules (`~/30_Codes/python/Common/`)

Reusable utilities live in `/home/jaeukk/30_Codes/python/Common/`. Install it
editable once (`pip install -e /home/jaeukk/30_Codes/python/Common`), then
`import` by module name from anywhere — no `sys.path` hacks, per the workflow
rule above.

- **`prop_uncertainty.py`** — propagation of uncertainty (Wikipedia: *Propagation
  of uncertainty*) for an arbitrary scalar- or vector-valued `f`. First-order
  (linear) **and** Monte-Carlo estimators; numerical Jacobian by central finite
  differences, so **only `f` is needed** (no analytic gradient). Supports
  correlated inputs and a per-parameter variance budget. numpy-only.

  ```python
  from prop_uncertainty import propagate_uncertainty, monte_carlo_uncertainty
  f = lambda I, R: I**2 * R                       # any f(x1, x2, ...)
  r = propagate_uncertainty(f, x=[0.2, 100], u=[0.01, 3.0])
  r.value, r.std                                  # 4.0, 0.418  (nominal, combined std)
  print(r.summary(["I", "R"]))                    # value ± std + variance budget
  # correlations:  corr=<n×n>  or  cov=<n×n>      # full input covariance
  # vector-valued f -> r.covariance is the output covariance matrix
  # nonlinear cross-check:  monte_carlo_uncertainty(f, x, u, random_state=0)
  ```
