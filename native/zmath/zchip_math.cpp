// In-process C ABI for TalkToAi Code. See ZMath-Code/PORTABLE-NOTICE.txt.
#include "zmath_calculate.hpp"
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
