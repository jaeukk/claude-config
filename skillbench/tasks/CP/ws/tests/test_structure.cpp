#include "structure.hpp"

#include <cmath>
#include <cstdio>
#include <vector>

int main() {
    using demo::Vec2;
    int failures = 0;
    auto check = [&](bool ok, const char* what) {
        if (!ok) {
            std::printf("FAIL %s\n", what);
            ++failures;
        }
    };
    check(std::abs(demo::minimum_image(0.9, 1.0) + 0.1) < 1e-12, "minimum_image wraps");
    const std::vector<Vec2> pts{{0.05, 0.05}, {0.95, 0.95}, {0.5, 0.5}};
    check(demo::count_in_disk(pts, 1.0, {0.0, 0.0}, 0.2) == 2, "count_in_disk uses periodic images");
    std::printf(failures ? "%d failure(s)\n" : "all tests passed\n", failures);
    return failures ? 1 : 0;
}
