#include "ljfluid.hpp"

#include <cmath>

namespace ljfluid {

double lj_energy(std::span<const Vec3> positions, double box_length, double cutoff) noexcept {
    double energy = 0;
    for (std::size_t i = 0; i < positions.size(); ++i) {
        for (std::size_t j = i + 1; j < positions.size(); ++j) {
            Vec3 d;
            for (std::size_t k = 0; k < 3; ++k) {
                d[k] = positions[i][k] - positions[j][k];
                d[k] -= box_length * std::round(d[k] / box_length);
            }
            const double r2 = d[0] * d[0] + d[1] * d[1] + d[2] * d[2];
            if (r2 >= cutoff * cutoff) continue;
            const double s6 = 1 / (r2 * r2 * r2);
            energy += 4 * s6 * (s6 - 1);
        }
    }
    return energy;
}

}  // namespace ljfluid
