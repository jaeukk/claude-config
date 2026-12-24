---
name: cluster-transfer
description: Copy data through the data mover, with scp -O
metadata:
  type: reference
---

All transfers go through the data-mover host `dm`, never through a login node.

The default `scp` fails there with `Connection closed`; use `scp -O`. Many small files: pack them with `tar` first.
