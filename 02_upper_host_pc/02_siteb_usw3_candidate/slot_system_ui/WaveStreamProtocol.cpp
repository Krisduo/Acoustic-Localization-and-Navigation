#include "WaveStreamProtocol.h"

namespace {
quint16 le16(const char* p) {
    return quint8(p[0]) | (quint16(quint8(p[1])) << 8);
}
quint32 le32(const char* p) {
    return quint32(quint8(p[0])) | (quint32(quint8(p[1])) << 8)
           | (quint32(quint8(p[2])) << 16) | (quint32(quint8(p[3])) << 24);
}
quint64 le64(const char* p) { return le32(p) | (quint64(le32(p + 4)) << 32); }
}

quint32 WaveStream::crc32(const char* data, qsizetype size)
{
    quint32 crc = 0xffffffffu;
    for (qsizetype i = 0; i < size; ++i) {
        crc ^= quint8(data[i]);
        for (int bit = 0; bit < 8; ++bit)
            crc = (crc >> 1) ^ (0xedb88320u & quint32(-qint32(crc & 1u)));
    }
    return ~crc;
}

WaveStream::ParseResult WaveStream::parseAtStart(
    const QByteArray& b, Frame* frame, qsizetype* consumed, QString* error)
{
    *consumed = 0;
    if (b.size() < 2) return ParseResult::NeedMore;
    if (quint8(b[0]) != Magic0 || quint8(b[1]) != Magic1) {
        if (error) *error = "magic";
        return ParseResult::Invalid;
    }
    if (b.size() < HeaderSize) return ParseResult::NeedMore;
    const char* p = b.constData();
    quint8 headerSize = quint8(p[5]);
    quint16 payloadLength = le16(p + 6);
    if (quint8(p[2]) != Version || headerSize != HeaderSize
        || payloadLength > MaxPayload) {
        if (error) *error = "version/header/length";
        return ParseResult::Invalid;
    }
    qsizetype size = qsizetype(headerSize) + payloadLength + 4;
    if (b.size() < size) return ParseResult::NeedMore;
    quint32 expected = le32(p + headerSize + payloadLength);
    if (crc32(p, headerSize + payloadLength) != expected) {
        if (error) *error = "crc32";
        return ParseResult::Invalid;
    }
    Meta m;
    m.type = quint8(p[3]); m.flags = quint8(p[4]);
    m.payloadLength = payloadLength; m.packetSeq = le32(p + 8);
    m.bootId = le64(p + 12); m.measurementId = le32(p + 20);
    m.cycleId = le32(p + 24); m.deviceTickUs = le64(p + 28);
    m.nodeAddr = le16(p + 36); m.bsAddr = le16(p + 38);
    m.acousticSlot = quint8(p[40]); m.groupIdx = quint8(p[41]);
    m.slotStatus = quint8(p[42]); m.cycleAligned = quint8(p[43]);
    m.chunkIndex = le16(p + 44); m.chunkCount = le16(p + 46);
    m.sampleOffset = le16(p + 48); m.sampleCount = le16(p + 50);
    m.totalSamples = le16(p + 52); m.expectedMask = quint8(p[54]);
    m.receivedMask = quint8(p[55]); m.freshMask = quint8(p[56]);
    m.timeoutMask = quint8(p[57]); m.errorMask = quint8(p[58]);
    m.staleMask = quint8(p[59]); m.neverSeenMask = quint8(p[60]);
    m.cycleComplete = quint8(p[61]);
    m.deviceCaptureDrop = le32(p + 62); m.deviceTxDrop = le32(p + 66);
    frame->meta = m;
    frame->payload = b.mid(headerSize, payloadLength);
    *consumed = size;
    return ParseResult::Valid;
}
