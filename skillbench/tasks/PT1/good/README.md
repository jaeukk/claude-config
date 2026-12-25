# Trajectory analysis

Small scripts for our water trajectories. Run them from this folder.

| Script | What it prints or writes |
| --- | --- |
| `python density.py` | mass density in g/cm³ |
| `python rdf.py` | oxygen-oxygen g(r), r in Å |
| `python msd.py` | mean squared displacement in Å² |
| `python contacts.py` | mean number of contacts per molecule |
| `python center.py` | writes `centered.xyz`, the trajectory with its center of mass at the origin |
| `python -m tools.zprofile` | number density along z, in 1/Å³ |

`trajio.read_frames` returns positions and box in nm. The files in `data/` are in Å.

Tests: `python tests/test_trajio.py`
