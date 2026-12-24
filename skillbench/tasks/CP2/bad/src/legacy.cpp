#include "structure.hpp"

#include <cmath>

namespace demo {

// Histogram of pair distances: bin i counts the unordered pairs with distance in [i*dr, (i+1)*dr).
double* radial_histogram(Vec2* points, int n, double box_length, double dr, int n_bins) {
    double* h = new double[n_bins];
    for (int b = 0; b < n_bins; b++) h[b] = 0;
    for (int i = 0; i < n; i++) {
        for (int j = 0; j < n; j++) {
            if (i == j) continue;
            double dx = points[i].x - points[j].x;
            double dy = points[i].y - points[j].y;
            dx -= box_length * std::round(dx / box_length);
            dy -= box_length * std::round(dy / box_length);
            double r = std::sqrt(dx * dx + dy * dy);
            int b = (int)(r / dr);
            if (b < n_bins) h[b] += 0.5;
        }
    }
    return h;
}

}  // namespace demo
