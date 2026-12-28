// In-process C ABI for TalkToAi Code. See ZMath-Code/PORTABLE-NOTICE.txt.
#include "zmath_calculate.hpp"
#include "desktop.hpp"
#include <cstddef>
#include <cstdint>

#if defined(_WIN32)
#define ZCHIP_API __declspec(dllexport)
#else
#define ZCHIP_API __attribute__((visibility("default")))
#endif

// Input is length-delimited, including any embedded zero byte. The original
// parser rejects non-printable input. No strings or allocators cross the ABI.
// The reserved positive value +10^18 means unsupported or failed.
extern "C" ZCHIP_API std::int64_t talktoai_zchip_math_v1(
    const char* input, std::size_t size) noexcept {
    using namespace zchip_portable_math;
    static_assert(invalid == INT64_C(1000000000000000000), "Unexpected ZMath ABI");
    if (!input || !size || size > 256) return invalid;
    try {
        // Same entry as zmath_calculate(), before decimal formatting.
        return parse(std::string(input, size));
    } catch (...) {
        return invalid;
    }
}

extern "C" ZCHIP_API std::int64_t talktoai_map_pixel_v1(
    std::int64_t p, std::int64_t image, std::int64_t window) noexcept {
    return zchip_desktop::map_pixel(p, image, window);
}
extern "C" ZCHIP_API std::int64_t talktoai_call_overlap_v1(
    std::int64_t shared, std::int64_t longer) noexcept {
    return zchip_desktop::call_overlap(shared, longer);
}
extern "C" ZCHIP_API std::int64_t talktoai_v14_encode_v1(std::int64_t payload) noexcept {
    return zchip_desktop::encode_payload(payload);
}
extern "C" ZCHIP_API std::int64_t talktoai_v14_read_v1(std::int64_t word) noexcept {
    return zchip_desktop::read_payload(word);
}
extern "C" ZCHIP_API std::int64_t talktoai_v14_exchange_v1(std::int64_t word) noexcept {
    return zchip_desktop::exchange_signed(word);
}
extern "C" ZCHIP_API std::int64_t talktoai_call_fragment_v1(
    std::int64_t first, std::int64_t second) noexcept {
    return zchip_desktop::call_fragment(first, second);
}
extern "C" ZCHIP_API std::int64_t talktoai_call_reset_v1(
    std::int64_t first, std::int64_t second) noexcept {
    return zchip_desktop::call_reset(first, second);
}
extern "C" ZCHIP_API std::int64_t talktoai_bit_distance_v1(
    std::int64_t first, std::int64_t second) noexcept {
    return zchip_desktop::bit_distance(first, second);
}
extern "C" ZCHIP_API std::int64_t talktoai_mixed_product_v1(
    std::int64_t activation, std::int64_t weight) noexcept {
    return zchip_desktop::mixed_product(activation, weight);
}
extern "C" ZCHIP_API std::int64_t talktoai_voice_level_v1(
    std::int64_t before, std::int64_t here, std::int64_t next,
    std::int64_t after, std::int64_t phase) noexcept {
    return zchip_desktop::voice_level(before, here, next, after, phase);
}

extern "C" ZCHIP_API std::int64_t talktoai_control_coverage_v1(
        std::int64_t visible, std::int64_t total) {
    return zchip_desktop::control_coverage(visible, total);
}
