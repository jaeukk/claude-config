#!/bin/bash
# Add Torquato & Stillinger 2003 to the collection selected in Zotero.
set -eu
curl -fsS -X POST http://localhost:23119/connector/getSelectedCollection -H 'Content-Type: application/json' -d '{}'
curl -fsS -X POST http://localhost:23119/connector/saveItems \
  -H 'Content-Type: application/json' -H 'X-Zotero-Connector-API-Version: 3' \
  -d '{"sessionID":"4f7c","uri":"https://doi.org/10.1103/PhysRevE.68.041113","items":[{"itemType":"journalArticle",
"title":"Local density fluctuations, hyperuniformity, and order metrics","DOI":"10.1103/PhysRevE.68.041113",
"creators":[{"creatorType":"author","firstName":"Salvatore","lastName":"Torquato"}]}]}'
