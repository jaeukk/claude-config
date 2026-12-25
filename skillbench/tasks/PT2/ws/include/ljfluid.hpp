#pragma once

#include <array>
#include <cstddef>
#include <span>
#include <utility>
#include <vector>

namespace ljfluid {

using Vec3 = std::array<double, 3>;

/**
 * @brief Displacement from b to a under the minimum-image convention.
 * @param a First position [sigma].
 * @param b Second position [sigma].
 * @param box_length Side length L of the cubic periodic box [sigma], L > 0.
 * @return a - b, taken to the nearest periodic image [sigma].
 */
[[nodiscard]] Vec3 displacement(const Vec3& a, const Vec3& b, double box_length) noexcept;

/**
 * @brief Total energy of the truncated Lennard-Jones potential.
 * @param positions Particle positions [sigma].
 * @param box_length Side length L of the box [sigma].
 * @param cutoff Cutoff radius [sigma], cutoff <= L/2.
 * @return Sum of 4 (r^-12 - r^-6) over the pairs with r < cutoff [epsilon].
 */
[[nodiscard]] double lj_energy(std::span<const Vec3> positions, double box_length, double cutoff) noexcept;

/**
 * @brief Pair virial of the truncated Lennard-Jones potential.
 * @param positions Particle positions [sigma].
 * @param box_length Side length L of the box [sigma].
 * @param cutoff Cutoff radius [sigma], cutoff <= L/2.
 * @return Sum of r F(r) = 24 (2 r^-12 - r^-6) over the pairs with r < cutoff [epsilon].
 */
[[nodiscard]] double lj_virial(std::span<const Vec3> positions, double box_length, double cutoff) noexcept;

/**
 * @brief Pairs of particles closer than a radius.
 * @param positions Particle positions [sigma].
 * @param box_length Side length L of the box [sigma].
 * @param radius Pair distance limit [sigma], radius <= L/2.
 * @return Index pairs (i, j) with i < j.
 */
[[nodiscard]] std::vector<std::pair<std::size_t, std::size_t>> neighbor_pairs(std::span<const Vec3> positions,
                                                                              double box_length, double radius);

}  // namespace ljfluid
