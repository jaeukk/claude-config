#include "structure.hpp"

#include <cmath>

namespace demo {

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

std::vector<double> structure_factor(std::span<const Vec2> points, double /*box_length*/,
                                     std::span<const Vec2> wavevectors) {
    std::vector<double> s;
    s.reserve(wavevectors.size());
    for (const Vec2& k : wavevectors) {
        double re = 0.0;
        double im = 0.0;
        for (const Vec2& p : points) {
            const double phase = k.x * p.x + k.y * p.y;
            re += std::cos(phase);
            im -= std::sin(phase);
        }
        s.push_back((re * re + im * im) / static_cast<double>(points.size()));
    }
    return s;
}

}  // namespace demo
