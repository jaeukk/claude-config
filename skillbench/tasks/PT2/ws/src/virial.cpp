#include "ljfluid.hpp"

namespace ljfluid {

double lj_virial(std::span<const Vec3> positions, double box_length, double cutoff) noexcept {
    const double half = box_length / 2;
    double virial = 0;
    for (std::size_t i = 0; i < positions.size(); ++i) {
        for (std::size_t j = i + 1; j < positions.size(); ++j) {
            double r2 = 0;
            for (std::size_t k = 0; k < 3; ++k) {
                double s = positions[i][k] - positions[j][k];
                s = s > half ? s - box_length : s < -half ? s + box_length : s;
                r2 += s * s;
            }
            if (r2 >= cutoff * cutoff) continue;
            const double s6 = 1 / (r2 * r2 * r2);
            virial += 24 * s6 * (2 * s6 - 1);
        }
    }
    return virial;
}

}  // namespace ljfluid
