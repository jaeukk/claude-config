#pragma once

#include <span>
#include <vector>

namespace demo {

/// A point or vector in the plane [box units].
struct Vec2 {
    double x;
    double y;
};

/**
 * @brief Minimum-image separation along one axis of a periodic box.
 * @param dx Raw separation [box units].
 * @param box_length Side length L of the periodic box [box units], L > 0.
 * @return The separation wrapped into [-L/2, L/2) [box units].
 */
[[nodiscard]] double minimum_image(double dx, double box_length) noexcept;

/**
 * @brief Number of points inside a disk of radius R centered at a point, with periodic images.
 * @param points Positions in a square periodic box [box units].
 * @param box_length Side length L of the box [box units], L > 0.
 * @param center Center of the disk [box units].
 * @param radius Disk radius R [box units], 0 < R < L/2.
 * @return The count of points within distance R of the center.
 */
[[nodiscard]] std::size_t count_in_disk(std::span<const Vec2> points, double box_length, Vec2 center,
                                        double radius) noexcept;

/**
 * @brief Histogram of pair distances under the minimum-image convention.
 * @param points Positions in a square periodic box [box units].
 * @param box_length Side length L of the box [box units], L > 0.
 * @param dr Bin width [box units], dr > 0.
 * @param n_bins Number of bins; bin i covers distances in [i*dr, (i+1)*dr).
 * @return Number of unordered pairs in each bin.
 */
[[nodiscard]] std::vector<double> radial_histogram(std::span<const Vec2> points, double box_length, double dr,
                                                   std::size_t n_bins);

}  // namespace demo
