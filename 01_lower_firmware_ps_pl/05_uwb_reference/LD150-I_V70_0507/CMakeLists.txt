cmake_minimum_required(VERSION 3.22)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS ON)

if(NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE "Debug")
endif()

set(CMAKE_PROJECT_NAME LD150-I_V70_0507)

set(CMAKE_EXPORT_COMPILE_COMMANDS TRUE)

project(${CMAKE_PROJECT_NAME} C ASM)
message("Build type: " ${CMAKE_BUILD_TYPE})

enable_language(C ASM)

add_executable(${CMAKE_PROJECT_NAME})

# 添加 STM32CubeMX 工程
add_subdirectory(cmake/stm32cubemx)

# ===============================
# 收集用户头文件路径
# ===============================

set(USER_INCLUDE_DIRS
    "${CMAKE_CURRENT_SOURCE_DIR}/Inc"
    "${CMAKE_CURRENT_SOURCE_DIR}/Src"
)

file(GLOB_RECURSE USER_HEADERS CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/Inc/*.h"
    "${CMAKE_CURRENT_SOURCE_DIR}/Src/*.h"
)

foreach(header ${USER_HEADERS})
    get_filename_component(header_dir "${header}" DIRECTORY)
    list(APPEND USER_INCLUDE_DIRS "${header_dir}")
endforeach()

list(REMOVE_DUPLICATES USER_INCLUDE_DIRS)

# 给主工程添加头文件路径
target_include_directories(${CMAKE_PROJECT_NAME} PRIVATE
    ${USER_INCLUDE_DIRS}
)

# 关键：给 stm32cubemx 目标也添加头文件路径
target_include_directories(stm32cubemx INTERFACE
    ${USER_INCLUDE_DIRS}
)

# ===============================
# 添加用户 .c 文件
# ===============================
# 不建议把 Src 根目录下的 main.c / gpio.c / usart.c 等再加一次，
# 因为它们通常已经在 stm32cubemx 里面了。

file(GLOB_RECURSE USER_SOURCES CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/Src/application/*.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/Src/compiler/*.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/Src/cw2015/*.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/Src/decadriver/*.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/Src/e2prom/*.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/Src/ICM20948/*.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/Src/kalmanfilter/*.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/Src/OLED/*.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/Src/platform/*.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/Src/trilateration/*.c"
)

target_sources(${CMAKE_PROJECT_NAME} PRIVATE
    ${USER_SOURCES}
)

target_link_directories(${CMAKE_PROJECT_NAME} PRIVATE
)

target_compile_definitions(${CMAKE_PROJECT_NAME} PRIVATE
)

list(REMOVE_ITEM CMAKE_C_IMPLICIT_LINK_LIBRARIES ob)

target_link_libraries(${CMAKE_PROJECT_NAME}
    stm32cubemx
)