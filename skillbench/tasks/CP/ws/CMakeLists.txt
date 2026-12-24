cmake_minimum_required(VERSION 3.25)
project(demo_structure LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_library(structure src/structure.cpp src/legacy.cpp)
target_include_directories(structure PUBLIC include)
target_compile_options(structure PRIVATE -Wall -Wextra)

add_executable(test_structure tests/test_structure.cpp)
target_link_libraries(test_structure PRIVATE structure)
