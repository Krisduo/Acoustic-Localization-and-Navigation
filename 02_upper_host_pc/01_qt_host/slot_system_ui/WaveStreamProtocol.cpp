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
    m.bootId = le32(p + 12); m.measurementId = le32(p + 16);
    m.deviceTickUs = le64(p + 20); m.nodeAddr = le16(p + 28);
    m.bsAddr = le16(p + 30); m.acousticSlot = quint8(p[32]);
    m.foundIdx = quint8(p[33]); m.validMask = quint8(p[34]);
    m.chunkIndex = le16(p + 36); m.chunkCount = le16(p + 38);
    m.sampleOffset = le16(p + 40); m.sampleCount = le16(p + 42);
    m.totalSamples = le16(p + 44);
    m.deviceCaptureDrop = le32(p + 48); m.deviceTxDrop = le32(p + 52);
    frame->meta = m;
    frame->payload = b.mid(headerSize, payloadLength);
    *consumed = size;
    return ParseResult::Valid;
}
