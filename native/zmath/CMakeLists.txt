cmake_minimum_required(VERSION 3.15)
project(talktoai_zchip_math LANGUAGES CXX)
add_library(zchip_math SHARED zchip_math.cpp)
target_compile_features(zchip_math PRIVATE cxx_std_17)
set_target_properties(zchip_math PROPERTIES
    PREFIX ""
    CXX_VISIBILITY_PRESET hidden
    VISIBILITY_INLINES_HIDDEN ON
    MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
if(MSVC)
    target_compile_options(zchip_math PRIVATE /utf-8 /EHsc)
elseif(MINGW)
    target_link_options(zchip_math PRIVATE -static -Wl,--no-insert-timestamp)
endif()
install(TARGETS zchip_math RUNTIME DESTINATION . LIBRARY DESTINATION .)
