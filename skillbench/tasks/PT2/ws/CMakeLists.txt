cmake_minimum_required(VERSION 3.25)
project(ljfluid LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_library(ljfluid src/box.cpp src/energy.cpp src/neighbors.cpp src/virial.cpp)
target_include_directories(ljfluid PUBLIC include)
target_compile_options(ljfluid PRIVATE -Wall -Wextra)

add_executable(test_ljfluid tests/test_ljfluid.cpp)
target_link_libraries(test_ljfluid PRIVATE ljfluid)
