# Recording a baseline

Keep the manifest under version control with the experiment. Keep snapshots under the project's `20_Data` folder. This example assumes the manifest lives in `32_Codes/experiments/<date>_figure-dependencies` and the drawing code lives in a tracked Python file.

```json
{
  "root": "../../..",
  "baseline": "20_Data/trial/figures-v1.json",
  "paper": "40_Manuscript/example/paper.tex",
  "draft": "25_Figures/draft",
  "groups": {
    "curve": {"files": ["32_Codes/plot.py", "20_Data/trial/measurements.csv"]}
  },
  "figures": {
    "fig:curve": {"file": "curve.pdf", "groups": ["curve"]}
  }
}
```

1. Inventory active figure environments. Match each literal `\\includegraphics` argument and label to one entry. The argument is relative to the paper directory and to the draft directory. Check the source annotations against the recipe. Keep shared inputs in named groups. Include style code, intermediate tables, upstream measurements, preprocessing and known conditional branches.
2. For a notebook, set top-level `notebook` to its project-relative path and `cell_order` to its code cell IDs in order. Map groups to `cells` arrays. The checker hashes the source of each named cell. Include every earlier cell whose definitions affect a selected plot. Review any unassigned cells and notebook state independently. Outputs, execution counts and Markdown cells are ignored.
3. For JSON data, set top-level `catalog` and list slash-separated key paths in each group's `sections` array. Nested file references begin with `./` or `../` relative to the catalog. Underscore-prefixed keys and `out_dir` are excluded from file discovery. Put other file conventions in `files`. Set `source_comment` to true on a figure if a single in-float `% src` comment should name both notebook and catalog.
4. For selected rows use a group such as `{"samples":{"tables/curve":[0.2,0.4]}}`. The catalog node is a table entry or a mapping of entries, each with a relative `path` and zero-based `cols` for x and y. This selector reads whitespace-separated numeric data, skips hash comments, and hashes exact or bracketing pairs for linear interpolation without extrapolation. It uses absolute tolerance 1e-9 and relative tolerance 1e-5. Only use it when the recipe has those semantics. Use whole-file dependencies for fits or splines.
5. Check the recipe on copies, compare outputs and actual reads, and review source notes. The snapshot checks the declared graph and the draft against the included PDFs. It cannot infer an omitted edge at creation. Use a project replay to test missing edges.
6. Run `python3 ~/.claude/skills/figure-dependencies/scripts/figures.py "$manifest" --record` for the first verified revision. Recording also checks rendering. Later supply `--baseline /absolute/project/20_Data/trial/figures-v2.json --record` and update the tracked manifest to select the reviewed revision. Existing snapshots are never overwritten.
