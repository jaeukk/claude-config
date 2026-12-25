#include "ljfluid.hpp"

#include <cmath>
#include <cstdio>
#include <vector>

int main() {
    using namespace ljfluid;
    int failures = 0;
    auto check = [&](bool ok, const char* what) {
        if (!ok) {
            std::printf("FAIL %s\n", what);
            ++failures;
        }
    };
    const double r = std::pow(2.0, 1.0 / 6);  // the minimum of the potential
    const std::vector<Vec3> pair{{0.1, 0, 0}, {10.1 - r, 0, 0}};  // neighbors through the boundary
    check(std::abs(lj_energy(pair, 10, 2.5) + 1) < 1e-12, "energy of a pair at the minimum");
    check(std::abs(lj_virial(pair, 10, 2.5)) < 1e-12, "virial of a pair at the minimum");
    check(neighbor_pairs(pair, 10, 1.5).size() == 1, "neighbors through the boundary");
    const std::vector<Vec3> far{{0.1 + 30, -20, 0}, {10.1 - r - 40, 0, 50}};  // the same pair, unwrapped
    check(std::abs(lj_energy(far, 10, 2.5) + 1) < 1e-9, "energy of an unwrapped pair");
    check(std::abs(lj_virial(far, 10, 2.5)) < 1e-9, "virial of an unwrapped pair");
    std::printf(failures ? "%d failure(s)\n" : "all tests passed\n", failures);
    return failures ? 1 : 0;
}
