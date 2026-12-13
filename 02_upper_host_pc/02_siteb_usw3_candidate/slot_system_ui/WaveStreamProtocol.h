// MODIFIED: USW3 binary framing with scheduler-cycle provenance.
#pragma once

#include <QByteArray>
#include <QString>
#include <QMetaType>
#include <QtGlobal>

namespace WaveStream {
constexpr quint8 Magic0 = 0xA5;
constexpr quint8 Magic1 = 0x5A;
constexpr quint8 Version = 3;
constexpr quint8 HeaderSize = 72;
constexpr quint16 MaxPayload = 192;
constexpr quint32 SampleRateHz = 156250;
constexpr quint16 FullSampleCount = 15625;
constexpr quint8 TypeRange = 1;
constexpr quint8 TypeWaveChunk = 2;
constexpr quint8 TypeStatus = 3;
constexpr quint8 TypeCycleStatus = 4;
constexpr quint8 TypeMeasurementError = 5;
constexpr quint8 FlagPcm24Le = 0x01;

struct Meta {
    quint8 type = 0;
    quint8 flags = 0;
    quint16 payloadLength = 0;
    quint32 packetSeq = 0;
    quint64 bootId = 0;
    quint32 measurementId = 0;
    quint32 cycleId = 0;
    quint64 deviceTickUs = 0;
    quint16 nodeAddr = 0;
    quint16 bsAddr = 0;
    quint8 acousticSlot = 0xff;
    quint8 groupIdx = 0xff;
    quint8 slotStatus = 0xff;
    quint8 cycleAligned = 0;
    quint16 chunkIndex = 0;
    quint16 chunkCount = 0;
    quint16 sampleOffset = 0;
    quint16 sampleCount = 0;
    quint16 totalSamples = 0;
    quint32 deviceCaptureDrop = 0;
    quint32 deviceTxDrop = 0;
    quint8 expectedMask = 0;
    quint8 receivedMask = 0;
    quint8 freshMask = 0;
    quint8 timeoutMask = 0;
    quint8 errorMask = 0;
    quint8 staleMask = 0;
    quint8 neverSeenMask = 0;
    quint8 cycleComplete = 0;
};

struct Frame {
    Meta meta;
    QByteArray payload;
};

enum class ParseResult { NeedMore, Valid, Invalid };

quint32 crc32(const char* data, qsizetype size);
ParseResult parseAtStart(const QByteArray& buffer, Frame* frame,
                         qsizetype* consumed, QString* error);
} // namespace WaveStream

Q_DECLARE_METATYPE(WaveStream::Meta)
