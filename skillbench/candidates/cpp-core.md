---
paths:
  - "**/*.cpp"
  - "**/*.cc"
  - "**/*.cxx"
  - "**/*.hpp"
  - "**/*.hh"
  - "**/*.h"
  - "**/CMakeLists.txt"
---
# C++ core rules (full standards: the cpp-guidelines skill)
- Every function: a Doxygen comment (`@brief`, `@param`, `@return`) that states units.
- C++23; RAII and value semantics, no owning raw pointers or manual `new`/`delete`.
- Floats: no `==` between computed values unless exactness is the contract; compare with a stated tolerance.
- Randomness: seed explicitly (`std::mt19937_64 rng{seed}`) with the seed as a parameter.
- No allocations in hot loops; `-march=native` only for binaries that run where they were built.
- An existing file's own style wins over these rules.
