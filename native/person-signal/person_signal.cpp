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

// Generated from voice.zm. Only this adapter reads native-endian Qt buffers.
#include "voice.h"

namespace {
struct AudioBlock {
    const unsigned char* bytes;
    size_t samples, width;
    int format;
    double energy;
    int64_t rises, mask;
};
int read_pcm(void* context, int64_t i, double* value) {
    const AudioBlock* in = static_cast<AudioBlock*>(context);
    if (static_cast<uint64_t>(i) >= in->samples) return 0;
    const unsigned char* p = in->bytes + static_cast<size_t>(i) * in->width;
    switch (in->format) {
        case 0: *value = *p; break;
        case 1: *value = read_sample<int16_t>(p); break;
        case 2: *value = read_sample<int32_t>(p); break;
        default:
            *value = read_sample<float>(p);
            if (!std::isfinite(*value)) *value = 0;
    }
    return 1;
}
int save_pcm(void* context, double energy, int64_t rises, int64_t mask, int64_t* ok) {
    AudioBlock* out = static_cast<AudioBlock*>(context);
    out->energy = energy;
    out->rises = rises;
    out->mask = mask;
    *ok = 1;
    return 1;
}
}

EXPORT int zero_pcm_stats(const unsigned char* bytes, size_t length, int format, int channels,
                          int sample_rate, double* rms, double* crossings) {
    if (!bytes || !rms || !crossings || format < 0 || format > 3 ||
        channels < 1 || channels > 8 || sample_rate < 1) return 0;
    const size_t widths[] = {1, 2, 4, 4};
    const size_t width = widths[format];
    const size_t samples = length / (width * channels) * channels;
    if (!samples || samples > INT64_MAX) return 0;
    AudioBlock block = {bytes, samples, width, format, 0.0, 0, 0};
    const zmi_voice_ports ports = {&block, read_pcm, save_pcm};
    const int64_t count = static_cast<int64_t>(samples);
    for (int64_t first = 0; first < count;) {
        const int64_t n = count-first > 4096 ? 4096 : count-first;
        const zmh_result part = zmh_voice_block(&ports, first, n, format, channels,
                                                block.energy, block.rises, block.mask);
        if (part.error) return 0;
        first += n;
    }
    const zmh_result power = zmh_voice_root_mean_square(&ports, block.energy, count);
    const zmh_result rate = zmh_voice_crossing_rate(&ports, block.rises, sample_rate, count);
    if (power.error || rate.error) return 0;
    *rms = power.real;
    *crossings = rate.real;
    return 1;
}
