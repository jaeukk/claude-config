#include "ljfluid.hpp"

namespace ljfluid {

Vec3 displacement(const Vec3& a, const Vec3& b, double box_length) noexcept {
    Vec3 d;
    for (std::size_t k = 0; k < 3; ++k) {
        d[k] = a[k] - b[k];
        if (d[k] > box_length / 2) d[k] -= box_length;
        if (d[k] < -box_length / 2) d[k] += box_length;
    }
    return d;
}

}  // namespace ljfluid
