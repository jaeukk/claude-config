# Drafting sections from the research notes

The rules cited as "rule N" are the five rules in `SKILL.md`.

## Before prose: an outline that the record supports

The outline is the owner's: the story and the strength of each claim are not yours to choose.

1. **Take the scope from the owner:** the paper's question, its message, and the sections wanted.
   Look in the request and in `<root>/40_Manuscript/` for an outline the owner wrote or an
   earlier session saved. An existing outline is the starting point: check its claims, do not
   replace them. A saved one counts as approved only if it records the approval.
2. **Read the record before proposing a claim.** Look first in `<root>/12_Progress/`, then in the
   dated notes it links to. Then search both dated-note folders for later notes on the same
   quantity: a note in `02_Confirmed/` is frozen, so its correction is a newer note, in
   `01_NotConfirmed/` at first and in `02_Confirmed/` once validated (rule 4). Read the note
   section itself, not a summary of it.
3. **Write the outline as claims with their evidence.** Per section, one entry per paragraph,
   with four parts:
   - **Claim:** the one statement the paragraph must establish. A claim you propose is worded no
     stronger than its source; where a claim of the owner's is stronger than its source, keep the
     owner's wording and say so in the entry.
   - **Evidence:** where the record holds it: the note's date and heading, and the data or code
     pointer that note gives. These become the `% src:` comments (rule 1).
   - **Rests on:** the figure, table or equation that will carry it in the paper.
   - **Status:** `confirmed`; `unconfirmed` (rule 3); `disputed`, when notes disagree and none
     says that it corrects the other, with both values and their dates (rule 4); or `no record`.

   An entry that rests on the literature instead of the record (most of an Introduction) names
   the papers as its evidence, taken from the owner or the `30_Literature/` notes and never from
   recall. Open the papers now for any claim about what the literature shows ("Statements about
   the literature" below): the status is `literature` when they support the claim, and
   `no record` when they do not or could not be opened. A list of the "see, e.g." kind needs no
   opening.

   A claim the owner wants that the record does not hold stays in the outline as `no record`:
   do not drop it, and do not attach the nearest plausible source. Below the outline, list the
   results found in step 2 that bear on these sections and that no entry uses: leaving one out
   is the owner's decision.
4. **Save it and get it approved.** An approved outline whose entries and list of unused results
   are the same after steps 2 and 3 needs no new save and no new approval. Otherwise save the
   outline as a note in `<root>/40_Manuscript/`, following `research-note` for the file name (no
   spaces or hyphens, at most four words) and for links to dated notes (full vault path). Update
   a note that an earlier session saved, removing its approval record, but never edit an outline
   the owner wrote: yours repeats its claims with the evidence added. Show the outline to the
   owner, pointing out every entry that is `unconfirmed`, `disputed` or `no record`, or whose
   claim is stronger than its source, and write no prose until the owner approves it; then record
   the approval and its date at the top of the note, so that a later session can tell. An entry
   that is still `no record` or `disputed` when you write becomes a `[CHECK]` in the text
   (rule 2), not a sentence.

For a subsection whose content the owner has already specified, steps 2 and 3 still apply to its
few entries, but give them in your reply instead of a saved note. Go on without waiting only if
every entry is `confirmed` or `literature` and no claim is stronger than its source; otherwise
wait for the owner's answer.

## Writing

- **Order.** Write Methods and Results first, from the record. Then the Discussion. Write the
  Introduction, Abstract and Conclusions last, from what the finished sections claim.
- **Numbers.** One `% src:` comment per sourced statement (rule 1). Carry each number with the
  units, uncertainty and digits the note gives: no further rounding, no dropped error bar.
- **Equations.** Transcribe from the note symbol by symbol, then translate the notation. The notes
  use the vault macros (`\vect`, `\fn`, `\dd`, `\expval`); the paper uses its own preamble. Where
  the note's definition differs from the paper's (a factor of $2\pi$, a sign, a normalization),
  stop on that equation and report it; do not reconcile it silently. Do not re-derive results you
  were not asked to check.
- **What was done.** Describe it in the notes' operational terms. Where a note names a category by
  its criterion ("final energy below $10^{-14}$"), Methods keeps the criterion even if the paper
  also uses a short name. Do not borrow vocabulary from a method that was not carried out.
  Attempts that failed stay out unless the outline includes them, but never write a sentence that
  a recorded failure contradicts.
- **Methods describe what ran.** Parameter values, system sizes, sample counts, software and
  versions come from the run's own record: the note written at the time, a saved configuration, a
  log, the output's metadata. A script shows only what it does today: a default in it counts only
  where the record shows that the run used that same value; otherwise write a `[CHECK]`. Never
  write what such calculations usually use.
- **Statements about the literature** ("it is well known that", "Ref. [x] showed") need the cited
  paper itself opened, through Zotero (`zotero-obsidian-sync`). On a venue without the Zotero MCP
  tools, the local API serves it: `http://localhost:23119/api/users/<userID>/items/<KEY>/children`
  lists the PDF attachment, and `.../items/<attachment KEY>/fulltext` returns its indexed text in
  `content`; if `indexedPages` is below `totalPages`, that text is partial and cannot show what
  the whole paper does or does not contain. A `30_Literature/` note is a crude search result: use
  it to find the paper, not as evidence of what the paper says. If you could not open the paper,
  the sentence carries `\textbf{[CHECK: verify against the reference]}`. For cite keys see
  `figures-references.md`.
- **Journal limits** (abstract length, page or word count, required sections, keywords, data
  availability statement) change. Read the journal's current author page instead of recalling
  them, and tell the owner which limits you applied.

## Supplementary material

It is a separate main file (`SM/`), or an appended part of the main file if that is what the paper
already does. A result moves to it only by the owner's decision. Unless the paper already uses
`xr`, cross-references between the two documents are typed by hand: recheck each one after the
last edit to either document.

## Before reporting

1. Build clean (`SKILL.md`).
2. Compare the draft with the outline: every outline entry is present, and nothing is present
   that the outline lacks.
3. Every claim in the Abstract and Conclusions is found in Results, in the same strength.
4. A value that appears more than once (abstract, text, table, caption) has the same digits and
   units everywhere: `grep` each one.
