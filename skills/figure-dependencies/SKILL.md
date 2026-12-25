---
name: figure-dependencies
description: Trace which manuscript figures, captions and citing paragraphs need review after changes to scientific data, rendering code or draft PDFs. Use for a figure provenance audit, a stale-figure check or building a dependency manifest. Use manuscript for edits, builds or a full paper audit.
---

# Check manuscript figures

Locate the manifest for the requested paper in the project's tracked experiments, usually `32_Codes/experiments/*_figure-dependencies/manifest.json`. Read the experiment README. Match its paper path to the active draft. When the project lacks a manifest, [trace the dependencies](references/manifest.md) before drawing conclusions.

```bash
check=~/.claude/skills/figure-dependencies/scripts/figures.py
python3 "$check" "$manifest"
python3 "$check" "$manifest" --render --json
```

The default check reads files and hashes their contents. It never executes a notebook, checks remote repositories, or edits a draft. The optional render check uses Poppler's `pdftoppm` to compare differing draft and included PDFs at 144 dpi. Use `--root` for an isolated project copy or `--baseline` to check an explicit snapshot.

- **0** means all tracked dependencies match the selected baseline. State the coverage and baseline. A stale baseline cannot establish the correctness of the original plot.
- **1** identifies changed dependencies. Report the input, filename, TeX label, figure environment, source comments and citing paragraphs. Read those passages and name the precise claims to recheck. A changed input may leave the plot unchanged. Distinguish a byte change from a visible change.
- **2** indicates an incomplete check. Report the missing file, mapping or render discrepancy and withhold a clean verdict.

For questions about an unchanged input, look up its project-relative path in the baseline's `groups` and follow matching group names to `figures`. Check if the group uses sampled rows. Resolve aliases first. Review unlabeled claims and selection rules separately. The TeX reader supports a single file with literal figure references and one graphic and label per float. Check macros, included files, conditional TeX and multi-panel constructions manually.

Keep the baseline fixed during review. Only after verifying a new revision, create a fresh snapshot as described in the manifest guide. Handle any requested paper edits through manuscript.
