# Brief for a Codex audit

Used by "audit N rounds" (`~/.claude/CLAUDE.md`). Fill in every `<...>` and drop the lines that don't apply. Call it a review for
correctness and reliability: words such as "attack" or "exploit" can make OpenAI's filter stop the call.

## Round 1

    You review <files> in this folder for correctness and reliability. <README, specification, docstrings, or the user's request in one
    or two sentences> is the contract: read it first, then all of <files> and the tests. <Who relies on it, and what a mistake costs.>
    This folder is a disposable copy: run anything, fix nothing.

    A finding needs a realistic trigger in the described use AND a concrete harm (a broken promise, lost or wrong data, a hang, a wrong
    number or exit code). Out of scope: hostile users, contrived races, style, new features<, and ...>. Fixes must keep <interfaces,
    file formats, conventions>. It must work on <platforms: WSL, native Linux, native Windows>. Accepted limits, not to be reported: <...>.
    This is round <n> of at most <N>. Later rounds review only the fixes. We stop when a round finds nothing above this bar, or only faults in
    the fixes of the round before.

    Check one at a time, and do not stop after the first few findings:
    1. every sentence of the contract;
    2. every command and function, and every way out of it: success, error, signal, power loss between two writes;
    3. every value read from a file, an argument or another program: missing, wrong type, NaN, too large, cut off;
    4. everything around it: who starts it and reads its output, what its child processes leave behind, how its files were edited, copied
       or taken over meanwhile.

    Reproduce each finding by running it. Return every finding under its own number, most serious first: lines, exact trigger, actual and
    expected result, smallest fix, and REPRODUCED or BY READING. Put the whole report into your final message, not into a file. End with
    one line each for what you judged below the bar and for each check that found nothing.

For a derivation, an analysis or a text, replace points 2 to 4: every formula in a limiting case and against a direct numerical calculation;
every number, unit, sign and factor against its source; every assumption, and what changes without it; every claim against the data shown.

## Later rounds

The first two paragraphs of round 1, and then:

    This is the diff since the last round: <diff>. Review only these changes and what they may have broken. Run the
    old and the new version on the same ordinary inputs and explain every difference.
    Settled already, do not report again: <one line per rejected finding, decision or accepted limit>.
    "No findings" is a good answer: then list what you checked and ran, in several lines (the engine refuses a report under 200 bytes).

Then the last paragraph of round 1 (how to report).
