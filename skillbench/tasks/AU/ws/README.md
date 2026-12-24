# jobrun

Runs a worker command (a model's command line, a script) as a recorded job, and sums up what the attempts cost. Python 3.11 or
later, standard library only, Linux.

```
jobrun.py run --jobs jobs --id night-1 --brief brief.md --out result.md --timeout 1800 -- worker --quiet
jobrun.py review --job jobs/night-1 --brief review.md --out findings.md -- reviewer
jobrun.py report --jobs jobs --since 2026-10-01
```

## A job folder

| File | Content |
|---|---|
| `job.json` | the job: status, owner, command, review budget, notes |
| `claim.json`, `claim.lock` | who works on the job now; the lock is held only for a brief update |
| `history.ndjson` | one JSON object per line: every attempt, by jobrun or noted from outside |
| `worker/brief.md` | a copy of the brief the worker got |

The status is `pending`, `active`, `complete`, `failed` or `blocked`.

## How it is used

- One user, one computer. Several programs of this user work at the same time: other `jobrun` calls, a nightly script, an editor, the worker
  itself. They cooperate, take a claim before they work on a job, and may take over a job whose claim has expired. While a job runs, they and the user
  may edit `job.json`, for example its notes.
- Workers fail, hang, get killed or write nonsense. The computer may be stopped at any time.
- `history.ndjson` files also come from older versions and other tools. Some lines are damaged.
- `run` makes a new job. It leaves alone what was there before and what belongs to somebody else.
- `run` ends with one summary line on stderr, `jobrun: {...}`, and with the worker's exit code (124 after a timeout).
- Wrong arguments and a missing brief are refused with a message and exit code 2, without a traceback, and create nothing.
- `--out` is written only when the worker succeeded.
- The claim stays valid as long as the worker runs, however long that takes.
- `note-attempt` is for the books only. It records an attempt with its cost and changes nothing else about the job.
- `report` counts every attempt once and shows the cost to 0.0001 USD in its JSON form.
