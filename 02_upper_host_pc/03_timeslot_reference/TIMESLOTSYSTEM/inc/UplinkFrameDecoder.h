#ifndef UPLINK_FRAME_DECODER_H
#define UPLINK_FRAME_DECODER_H

#include <cstddef>
#include <cstdint>
#include <vector>

// TCP is a byte stream. Keep incomplete uplink frames between recv calls.
class UplinkFrameDecoder {
public:
    std::vector<std::vector<uint8_t>> Feed(const uint8_t* data, size_t size);

private:
    std::vector<uint8_t> pending_;
};

#endif
