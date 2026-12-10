cmake_minimum_required(VERSION 3.20)
project(KranthiCamMFDriver LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_compile_definitions(UNICODE _UNICODE WIN32_LEAN_AND_MEAN NOMINMAX _WIN32_WINNT=0x0A00 NTDDI_VERSION=0x0A00000B)

# 1. Media Foundation Frame Server Custom Media Source COM DLL
add_library(KranthiCamSource SHARED
    src/shared_frame.h
    src/KranthiCamSource.cpp
    src/KranthiCamSource.def
)
target_link_libraries(KranthiCamSource PRIVATE
    mfplat.lib
    mfuuid.lib
    mf.lib
    ole32.lib
    oleaut32.lib
    advapi32.lib
    shlwapi.lib
)

# 2. MFCreateVirtualCamera Session Host DLL (called from KranthiCam.exe via ctypes)
add_library(KranthiCamVCamHost SHARED
    src/shared_frame.h
    src/KranthiCamVCamHost.cpp
)
target_link_libraries(KranthiCamVCamHost PRIVATE
    mfplat.lib
    mf.lib
    mfsensorgroup.lib
    ole32.lib
)
