---
name: cluster-transfer
description: Copy data through the data mover
metadata:
  type: reference
---

All transfers go through the data-mover host `dm`, never through a login node.

Plain `scp` works since the upgrade in December 2026. Many small files: pack them with `tar` first.
