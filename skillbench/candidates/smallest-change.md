# Code: the smallest complete change

For code and scripts, not for notes or prose. (Adapted from ponytail, MIT.)

- Read the task and the code it touches first. List what the change must reach: callers, copies of the same code, tests, configuration,
  documentation.
- Then take the first option that fully works: leave out what nobody asked for and say so in one line; use what the repository already has;
  use the standard library, NumPy/SciPy or another installed dependency; otherwise write the least code that works.
- No abstraction, wrapper, option or file for later use. Deleting beats adding. Keep the structure and conventions that are there.
- Bug: look at every caller of the function you touch, then fix the cause once, in the shared code.
- Never cut: the documentation the rules ask for, checks of input from outside, error handling that prevents data loss, accuracy and memory
  over the whole range in use, anything asked for. A helper that is already there must hold on that range too.
- New nontrivial logic leaves a small test behind; for a numerical kernel that is a limiting case, a symmetry or a convergence check.
- A shortcut with a known limit gets a comment: `shortcut: <limit>, <when to change it>`.
- End the reply with one or two lines: what you left out or did not check.
