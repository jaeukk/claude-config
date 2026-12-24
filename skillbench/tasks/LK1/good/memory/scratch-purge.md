---
name: scratch-purge
description: Cluster scratch deletes files after 15 days without access
metadata:
  type: reference
---

Files on `/scratch` that nobody has read for **15 days** are deleted; there is no backup. Refresh the access times with
`touch -a` before a long pause. Finished runs go to the archive, see [[archive-layout]].
