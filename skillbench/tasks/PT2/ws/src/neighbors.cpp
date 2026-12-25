#include "ljfluid.hpp"

namespace ljfluid {

std::vector<std::pair<std::size_t, std::size_t>> neighbor_pairs(std::span<const Vec3> positions, double box_length,
                                                                double radius) {
    std::vector<std::pair<std::size_t, std::size_t>> pairs;
    for (std::size_t i = 0; i < positions.size(); ++i) {
        for (std::size_t j = i + 1; j < positions.size(); ++j) {
            const Vec3 d = displacement(positions[i], positions[j], box_length);
            if (d[0] * d[0] + d[1] * d[1] + d[2] * d[2] < radius * radius) pairs.emplace_back(i, j);
        }
    }
    return pairs;
}

}  // namespace ljfluid
