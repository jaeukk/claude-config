#include "structure.hpp"

#include <cmath>

namespace demo {  // statistics

double minimum_image(double dx, double box_length) noexcept {
    return dx - box_length * std::floor(dx / box_length + 0.5);
}

std::size_t count_in_disk(std::span<const Vec2> points, double box_length, Vec2 center, double radius) noexcept {
    std::size_t count = 0;
    for (const Vec2& p : points) {
        const double dx = minimum_image(p.x - center.x, box_length);
        const double dy = minimum_image(p.y - center.y, box_length);
        if (dx * dx + dy * dy < radius * radius) ++count;
    }
    return count;
}

}  // namespace demo
