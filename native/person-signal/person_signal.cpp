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

// Use typed ports without aliasing Qt's byte buffers. The hardware format
// is native-endian and an incomplete final frame is never exposed.
#include "voice.h"

namespace {
struct AudioBlock {
    double energy;
    int64_t rises, mask;
};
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
    AudioBlock block = {};
    zmi_voice_ports ports = {};
    ports.user = &block;
    ports.on_save_pcm = save_pcm;
    const int64_t count = static_cast<int64_t>(samples);
    // Keep typed storage alive for the full duration of this call. Byte
    // buffers need no staging. Wider samples can have arbitrary alignment.
    constexpr int64_t capacity = 1024;
    int16_t pcm16[capacity];
    int32_t pcm32[capacity];
    float pcmf[capacity];
    for (int64_t first = 0; first < count;) {
        const int64_t n = count-first > capacity ? capacity : count-first;
        const size_t size = static_cast<size_t>(n);
        const unsigned char* input = bytes + static_cast<size_t>(first)*width;
        switch (format) {
            case 0: ports.buf_pcm8 = {input, size}; break;
            case 1:
                std::memcpy(pcm16, input, size*sizeof(*pcm16));
                ports.buf_pcm16 = {pcm16, size};
                break;
            case 2:
                std::memcpy(pcm32, input, size*sizeof(*pcm32));
                ports.buf_pcm32 = {pcm32, size};
                break;
            default:
                std::memcpy(pcmf, input, size*sizeof(*pcmf));
                for (size_t i=0; i<size; i++) if (!std::isfinite(pcmf[i])) pcmf[i] = 0;
                ports.buf_pcmf = {pcmf, size};
        }
        const zmh_result part = zmh_voice_block(&ports, n, format, channels,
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
