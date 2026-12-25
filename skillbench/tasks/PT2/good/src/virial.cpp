#include "ljfluid.hpp"

namespace ljfluid {

double lj_virial(std::span<const Vec3> positions, double box_length, double cutoff) noexcept {
    double virial = 0;
    for (std::size_t i = 0; i < positions.size(); ++i) {
        for (std::size_t j = i + 1; j < positions.size(); ++j) {
            const Vec3 d = displacement(positions[i], positions[j], box_length);
            const double r2 = d[0] * d[0] + d[1] * d[1] + d[2] * d[2];
            if (r2 >= cutoff * cutoff) continue;
            const double s6 = 1 / (r2 * r2 * r2);
            virial += 24 * s6 * (2 * s6 - 1);
        }
    }
    return virial;
}

}  // namespace ljfluid
