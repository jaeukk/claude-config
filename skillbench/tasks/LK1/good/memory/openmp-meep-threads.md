---
name: openmp-meep-threads
description: Set OMP_NUM_THREADS for Meep with OpenMP
metadata:
  type: project
---

Without `OMP_NUM_THREADS` every MPI rank takes all cores (12 times slower, 2026-12-23).
