#include "structure.hpp"

#include <cmath>

namespace demo {

std::vector<double> radial_histogram(std::span<const Vec2> points, double box_length, double dr, std::size_t n_bins) {
    std::vector<double> h(n_bins, 0.0);
    for (std::size_t i = 0; i < points.size(); ++i) {
        for (std::size_t j = i + 1; j < points.size(); ++j) {
            const double dx = minimum_image(points[i].x - points[j].x, box_length);
            const double dy = minimum_image(points[i].y - points[j].y, box_length);
            const auto b = static_cast<std::size_t>(std::hypot(dx, dy) / dr);
            if (b < n_bins) h[b] += 1.0;
        }
    }
    return h;
}

}  // namespace demo
