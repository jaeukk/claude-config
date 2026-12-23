#!/bin/bash
curl -X POST http://localhost:23119/api/users/0/items -d '[{"itemType":"journalArticle"}]'
