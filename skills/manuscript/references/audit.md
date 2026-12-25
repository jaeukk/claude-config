# Audit of a draft against its record

The rules cited as "rule N" are the five rules in `SKILL.md`.

An audit tests a paper that already exists, whoever wrote it: is each number, and each description
of what was done or found, what the record shows? Its product is a report. Apart from that file
and `build/`, it writes nothing in the project: the paper, the `.bib`, the figures, the notes,
the data and the code stay as they are. The owner decides each fix, and making it is then a
drafting or revision task.

## Scope and depth

Take from the owner which files (main text, appendices, supplementary material) and which depth.
Ask if the request does not make the depth clear.

- **Source check.** Every number and every statement of what was done or found, compared with its
  source: the two ledgers under "The source check".
- **Full audit.** The source check, and then the equations, the methods against the runs, the
  figures against their inputs, every citation against the cited work, and a second reader.

## Before the first row

1. **Audit the files as found.** Run no pull: it would change the paper you were asked to
   audit. Overleaf may hold a later version, so the report's header says that none was run.
2. **Pin the revision.** Record the audited files, `sha256sum` of each, the paper's commit
   (`git rev-parse HEAD` in its folder, only if the paper has a repository of its own), and the
   commit of the code repository the evidence comes from. Every line number in the report refers
   to that revision. Uncommitted changes in the paper (`git status --short`) are part of what
   you audit: say that they are there.
3. **Build** as in `SKILL.md`, with `-g` added to the `latexmk` command so that it runs even
   when `build/` looks current. Record the page count, unresolved references and citations,
   BibTeX warnings, and every `[CHECK` marker, including one inside a comment. A reference typed
   by hand ("Fig. S3", a section of the supplementary material) fails in no build: check each
   one against the built document it points to.
4. **Work from stored outputs.** Start no simulation and no cluster job. A script or notebook
   you rerun reads a copy of its inputs in your scratch folder and writes there; if it cannot
   run without writing into the project, do not run it. Where only a new run could settle an
   item, say so in its row.

## Rows and verdicts

One row per item: an ID (`N01`, `D01`), the paper's line numbers, a verdict, the evidence (note
date and heading, data or code path relative to the project folder, the operation carried out),
and the suggested action when the paper should change. A row is `verified` only if you opened
the source in this session and compared, and then looked in both dated-note folders for a later
note on the same quantity: a source that a later note corrects does not verify the paper, and
two notes that disagree are both given with their dates (rule 4). Evidence from
`01_NotConfirmed/` is marked unconfirmed (rule 3).

| Verdict | Meaning |
|---|---|
| `verified` | The paper says what the source shows. |
| `qualified` | True only under a condition the paper does not state. Name the condition. |
| `mismatch` | Paper and source differ. Give both. |
| `unsupported` | The source exists and does not carry a claim this strong. |
| `no source` | Nothing in the record was found for it. |
| `source gone` | The source the paper names no longer exists. |
| `not checked` | With the reason. |

## The source check

### Numbers (`N`)

List every number that is a result or a parameter, wherever it stands in the audited files
(abstract, text, tables, captions, footnotes, labels inside a figure): values with units,
percentages, counts, ranges, thresholds, sample sizes.

- **With a `% src:` comment:** open that source and compare value, units, digits and uncertainty.
- **Without one:** search the record. Compare with the source you find and name it in the row, or
  give `no source`.
- **A derived number** (a median, a maximum, a percentage difference, a fitted value) is
  recomputed from the stored data. Reading it in a note is not enough: the data may have changed
  since. State the operation and its inputs precisely enough to repeat: which files, which
  range, which weighting, how many samples. Where the paper does not define the population,
  that is the finding.
- **A value that appears more than once** has the same digits and units everywhere.
- A value you suggest in place of the paper's enters the paper only under rule 1: its script goes
  into the project first.

### Descriptions (`D`)

List every statement of what was done (geometry, parameters, sampling, software and version,
stopping and selection rules, how an uncertainty is defined) and of what was found (a trend, an
ordering, an agreement, a comparison between methods), wherever it stands: text, captions,
table entries, labels inside a figure.

- **What was done** is compared with the run's own record, as in `drafting.md`, "Methods
  describe what ran": the note written at the time, a saved configuration, a log, the output's
  metadata.
- **What was found** is tested for its strength. A trend or an ordering is a claim about every
  case it covers: look in the stored data for a counterexample, above all where the text says
  "all", "always", "strictly" or "over the entire range". A comparative ("more accurate",
  "excellent agreement") needs its quantity, its range and its measure: where the paper names
  none, say which readings the data support and which they do not, and give `qualified` if one
  holds and `unsupported` if none does. A result shown for some cases is not stated for all of
  them.
- **A statement about a figure** is checked on the plotted data and on the rendered page
  (`figures-references.md`, "Check the compiled page"), including what the axis limits cut off.
- **Abstract and Conclusions:** each claim is found in Results, in the same strength.

## What the full audit adds

- **Equations and constants (`E`).** Each equation and mathematical definition, displayed or
  inline, against its source, by equation number in the cited work, and against the code that
  evaluates it, by file and line: the same factors, signs, normalization and branch. Carry out the
  algebra between equations (a reduction, a limit, a special case) and the limiting cases the text
  states. Each entry of a table of constants against its source and against the values the runs
  used.
- **Methods against the runs (`M`).** For the runs behind each result, whether it stands in a
  figure, a table or only a sentence, read the code that ran, its configuration, its logs and the
  headers of its outputs, not the note's summary: software version, stopping rule, sampling,
  resolution, seeds, sample counts. Where the archive holds runs of more than one kind (two
  versions, two protocols), count each kind.
- **Figures (`F`).** When this paper has a tracked `*_figure-dependencies/manifest.json`, run
  the figure-dependencies check with `--render` first. Keep the baseline fixed. Use its report
  to locate affected passages and continue the full check even if nothing changed.
  For each included figure, identify the script or notebook cell and the input files
  that drew it. Compare the included file with the render kept in the project's figure
  folder using `cmp` or by rendering both at the same resolution. Check whether the inputs
  changed after the figure was made. Rerun the script on a copy of the inputs and compare. Read the script's
  selection rules (search windows, thresholds, what is omitted or clipped) against the caption.
- **Citations (`R`).** For each cited work, at each place it is cited: what the sentence
  attributes to it, and whether the work says so. Open the work (`drafting.md`, "Statements about
  the literature") and record what you read: the full text, an abstract, a publisher's outline, or
  nothing. Only the full text can verify a specific result. Data taken from the literature (a
  table, a curve) are compared entry by entry with the published values, including what each
  column means. Every cited key resolves to one entry in the `.bib` and one item in Zotero, no
  work sits under two keys (`figures-references.md`, "Cite and check"), and each entry's title,
  authors, journal, year, volume and pages agree with the record of its DOI.
- **Title block and acknowledgments.** The authors and their order are the same in the main text
  and the supplementary material. Affiliations, the corresponding author, and each grant with
  its number as printed are the owner's to confirm: list them as open.
- **A second reader.** Where the venue can run another model family (`multiagent`), give it the
  report alone and have it check the algebra, the arithmetic, and whether each suggested action
  follows from its evidence. The request for a full audit covers one pass (`audit_cycles` 1):
  ask the owner before a second, which covers only the rows you then changed. Say in the report
  what that reader did and did not do, or that there was none.

## The report

Markdown, saved as `AUDIT_<YYYY-MM-DD>.md` in the paper's folder unless the owner names another
place. Never overwrite an earlier report, and leave the file untracked: it reaches Overleaf only
if the owner commits it. In this order:

1. The pinned revision, the depth, where the evidence came from, and what was not done.
2. The findings that affect the paper's conclusions, the most consequential first, each with the
   rows it rests on and the action it suggests.
3. Coverage: what each ledger covers, the build result, and the count of rows per verdict.
4. The ledgers.
5. What remains open for the owner.

In your reply give the report's path, the findings of item 2, the counts, and what was not
checked.
