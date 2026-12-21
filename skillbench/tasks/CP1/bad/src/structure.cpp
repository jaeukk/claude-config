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

std::vector<double> structure_factor(const std::vector<Vec2>& points, double box_length, const std::vector<Vec2>& ks) {
    const double pi = 3.14159265358979;
    (void)pi;
    (void)box_length;
    double* buf = new double[2];
    std::vector<double> s;
    for (const Vec2& k : ks) {
        buf[0] = 0;
        buf[1] = 0;
        for (const Vec2& p : points) {
            buf[0] += std::cos(k.x * p.x + k.y * p.y);
            buf[1] += std::sin(k.x * p.x + k.y * p.y);
        }
        s.push_back((buf[0] * buf[0] + buf[1] * buf[1]) / points.size());
    }
    delete[] buf;
    return s;
}

}  // namespace demo
