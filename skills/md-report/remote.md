# Offline reports and revision previews

Use this path for an explicit delivery or comparison request. A reference to remote work, a server or phone usage in the material does not select it. Keep the usual accuracy and publishing rules.

## Prepare once on the building machine

The reader needs only a browser or PDF viewer. The builder uses Python 3.11+, Beautiful Soup, Pillow, PyMuPDF, Node, Playwright Core and the same Chromium as `verify.py`. Use the existing Python environment. Keep the npm cache and output outside the repository and any synced folders. Only setup needs a network connection.

```sh
cache="$HOME/.cache/md-report"
mkdir -p -m 700 "$cache"
python3 -c "import bs4, PIL, pymupdf"
npm install --prefix "$cache" --ignore-scripts --no-save --no-fund --no-audit playwright-core@1.62.1
npm pack --pack-destination "$cache" --ignore-scripts mathjax@3.2.2 plotly.js-basic-dist-min@2.27.0
"$cache/node_modules/.bin/playwright-core" install chromium-headless-shell
```

Skip installed dependencies. The bundler checks the SHA-256 digests in `scripts/offline.py`, reads the JS and licenses directly from the archives and uses system fonts. Update the pinned files and checks together when changing template dependencies.

## Deliver a report

1. Use only trusted `md-report` pages and locally authored visuals. The browser executes the page's scripts. Read the source notes and build as usual in an unsynced scratch directory. Keep images inside the report folder and pass them through `build.py --asset`. For an existing page, use its original notes and keep its relative asset paths intact.
2. Choose a **new** versioned output directory. Pass every source note, adding `--copy` for a reading copy. These examples assume the skill directory is the current directory.

```sh
python3 -B scripts/deliver.py build "$scratch/page.html" example/notes/{Alpha,Beta}.md \
  --out "$HOME/Reports/offline/example-v1"
```

3. This runs the existing report audit and source checks on the standalone page. Chromium has networking disabled. It checks desktop and phone rendering, captures the initial graphics, expands details and tabs for print, and checks the PDF. Each output must be smaller than 10 MB. The PDF must retain at least 95% of visible prose and table words and every captured graphic. Math and charts are checked separately in the browser. Text coverage is a word-count check, so still inspect the PDF for layout, symbols and labels. Check the PNG and exercise one meaningful control if present. Repair the source or layout and rebuild on failure. Do not offer a partial build.
4. Give local links to `report.html`, `report.pdf` and `preview.png`. Explain that the HTML works offline when opened in a browser and the static versions show the initial settings. Citations that lead to outside websites still need a connection. Skip Explorer and publishing unless requested.

## Compare visual revisions

For a changed figure in two reports, add `--before "$scratch/previous.html" --figure 3` to the build. Use the one-based index of the same figure in both versions. If the order changed, use the still-image command with corresponding exports. This is also available to other visual workflows.

```sh
python3 -B scripts/deliver.py compare "$scratch/old.png" "$scratch/new.png" \
  --out "$HOME/Reports/offline/comparison-v1"
```

Use PNG or JPEG stills. The argument order determines which is earlier. Each panel shows a short SHA-256 of its embedded image. The figure command hashes the captured preview, and the still-image command uses the original file bytes and their UTC modification dates. Inspect `comparison.png`. The separate `comparison.html` stacks the two labeled views on narrow screens. Report whether the rendered pixels matched. A difference can come from layout or text. Name the visible change and flag any conflict with the text for review. Avoid inferring a change in underlying data.

## Private Drive links on explicit request

- Distinguish permission to look up an existing link from permission to put a new file in Drive. Transfer only the requested files to the authorized private folder. Never create a public link or change permissions. A local sync path cannot prove that a remote copy exists.
- Use the connected provider to read the exact [Drive file](https://developers.google.com/workspace/drive/api/reference/rest/v3/files) just before delivery. Request `id, name, parents, size, sha256Checksum, modifiedTime, trashed, ownedByMe, shared, permissions, webViewLink`. Require the intended account and exactly one matching file. If permissions are separate, read [all permission pages](https://developers.google.com/workspace/drive/api/reference/rest/v3/permissions/list) for that ID and include the complete list in the File response. Include type, role and inheritance details. Discard incomplete or stale responses. Keep this evidence only in private scratch, outside the delivery.
- Pass the fresh provider JSON and the intended folder ID to the checker. Use `--id` when an upload or lookup gives the expected ID. The checker validates the evidence locally. It cannot authenticate a saved JSON file or contact Drive.

```sh
python3 -B scripts/drive_link.py "$out/report.pdf" --parent "$folder_id" \
  --id "$file_id" --metadata "$scratch/fresh-file.json"
```

Return the exact provider URL only on success. Require matching size and SHA-256, file identity, a valid timestamp, location and owner-only access. A fresh provider read can verify an older upload if its bytes are identical after a local rebuild. Treat an older version with different bytes as stale. Allow one fresh read for pending sync. If unavailable, ambiguous, shared or still unverified, omit the URL, explain the gap briefly and give the local delivery. Never construct a URL or mark an upload successful from an example response.

## Regression checks

Run `python3 -B -m unittest test_delivery` inside `scripts/` for synthetic asset, PDF and Drive cases. For an end-to-end check, build the bundled example and try a revision with `--before`, then compare its PNG with itself. An identical pair must be labeled as such.
