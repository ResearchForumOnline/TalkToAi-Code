// Portable PCM analysis for Zero's microphone and speaking face. No GPU or allocator.
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>

#ifdef _WIN32
#define EXPORT extern "C" __declspec(dllexport)
#else
#define EXPORT extern "C" __attribute__((visibility("default")))
#endif

#include "face_surface.h"
#include "live_portrait.h"
#include "live_hands.h"

template <typename T> static T read_sample(const unsigned char* data) {
    T value;
    std::memcpy(&value, data, sizeof(value));
    return value;
}

// Accept native-endian Qt PCM. Results are RMS and positive-going zero crossings per second.
EXPORT int zero_pcm_stats(const unsigned char* bytes, size_t length, int format, int channels,
                          int sample_rate, double* rms, double* crossings) {
    if (!bytes || !rms || !crossings || format < 0 || format > 3 ||
        channels < 1 || channels > 8 || sample_rate < 1) return 0;
    const int widths[] = {1, 2, 4, 4};
    const size_t width = widths[format];
    const size_t frames = length / (width * channels);
    if (!frames) return 0;
    double energy = 0.0;
    size_t rises = 0;
    double previous[8] = {};
    for (size_t i = 0; i < frames; ++i) {
        for (int ch = 0; ch < channels; ++ch) {
            const unsigned char* p = bytes + (i * channels + ch) * width;
            double value;
            switch (format) {
                case 0: value = (static_cast<int>(*p) - 128) / 128.0; break;
                case 1: value = read_sample<int16_t>(p) / 32768.0; break;
                case 2: value = read_sample<int32_t>(p) / 2147483648.0; break;
                default: value = read_sample<float>(p);
                    if (!std::isfinite(value)) value = 0.0;
                    value = std::fmax(-1.0, std::fmin(1.0, value));
            }
            energy += value * value;
            if (i && previous[ch] <= 0.0 && value > 0.0) ++rises;
            previous[ch] = value;
        }
    }
    const double count = static_cast<double>(frames) * channels;
    *rms = std::sqrt(energy / count);
    *crossings = rises * static_cast<double>(sample_rate) / count;
    return 1;
}
