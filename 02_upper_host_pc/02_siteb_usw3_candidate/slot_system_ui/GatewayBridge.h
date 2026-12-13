/*
 * GatewayBridge.h
 */

#pragma once

#include <QObject>
#include <QTcpSocket>
#include <QTimer>
#include <QByteArray>
#include <QString>
#include <QVector>
#include <QMap>
#include <QBitArray> // NEW
#include <QHash> // NEW
#include "Protocol.h"
#include "WaveStreamProtocol.h" // NEW

// ── UI 侧数据结构 ────────────────────────────────────────────────

struct BsEntry {
    uint16_t addr          = 0;
    uint32_t device_id     = 0;
    uint8_t  acoustic_slot = 0xFF;
    float    x = 0.f, y = 0.f, z = 0.f;
    bool     online        = false;
};

struct SlotInfo {
    uint8_t first_slot = 0;
    uint8_t step       = 0;
    uint8_t count      = 0;
};

struct BsSpeedEntry {
    uint16_t bs_addr = 0;
    float    speed   = 340.f;
};

struct NodeEntry {
    uint16_t addr      = 0;
    uint32_t device_id = 0;
    float    x = 0.f, y = 0.f, z = 0.f;
    bool     online    = false;
    QString  last_seen;
    QVector<uint16_t>     bound_bs;
    SlotInfo              slot_desc;
    QVector<BsSpeedEntry> bs_speeds;
};

// ── 网关通信桥接器 ───────────────────────────────────────────────

class GatewayBridge : public QObject {
    Q_OBJECT

public:
    explicit GatewayBridge(QObject* parent = nullptr);
    ~GatewayBridge() override;

    void connectToGateway(const QString& ip, quint16 port);
    void disconnectFromGateway();
    bool isConnected() const;

    void preConfigBaseStation(uint16_t addr, uint8_t acoustic_slot,
                              float x, float y, float z);
    void removePreConfigBaseStation(uint16_t addr);

    const QMap<uint16_t, BsEntry>&   baseStations() const { return base_stations_; }
    const QMap<uint16_t, NodeEntry>& nodes()         const { return nodes_; }

    // NEW: same parser used by QTcpSocket and deterministic replay tests.
    void ingestBytesForTest(const QByteArray& bytes);
    void finalizeWaveStream(const QString& reason); // NEW: flush incomplete IDs.

signals:
    void connectionStateChanged(bool connected, const QString& info);
    void nodeUpdated(const NodeEntry& node);
    void nodeOffline(uint16_t addr);
    void baseStationUpdated(const BsEntry& bs);
    void baseStationOffline(uint16_t addr);
    void logMessage(const QString& msg);
    void rawFrameReceived(const QByteArray& frame);

    // 仅在真实坐标上报 / 声速下发时发出，供上层累积历史数据
    void positionReported(uint16_t addr, float x, float y, float z);
    void rangingReported(uint16_t addr, const QVector<BsSpeedEntry>& speeds);

    // 原始测距上报（测距时间 tof + 对应基站），供上层累积历史数据
    void rawTofReported(uint16_t node_addr, uint16_t bs_addr, float tof_ms,
                        uint8_t found_idx, uint8_t valid_mask);
    // NEW: device measurement identity; host arrival time is added by logger.
    void rawTofV2Reported(const WaveStream::Meta& meta, float tof_ms);
    // NEW: invalid/unmapped/duplicate/unaligned observations are logged only.
    void measurementErrorReported(const WaveStream::Meta& meta);
    void cycleStatusReported(const WaveStream::Meta& meta,
                             quint32 measurements, quint32 captured,
                             quint32 measurementDrops, quint32 captureDrops,
                             quint32 txDrops, quint32 invalidSlots,
                             quint32 duplicates, quint32 outOfOrder,
                             quint32 forwardQueueDrops, quint32 priorityQueueDrops,
                             quint32 waveQueueDrops,
                             quint64 transportMissing, quint64 crcFailures,
                             quint64 hostRxOverflow);
    void waveformCompleted(const WaveStream::Meta& meta, const QByteArray& pcm24le,
                           quint64 transportMissing, quint64 crcFailures,
                           quint64 hostRxOverflow);
    void waveformIncomplete(const WaveStream::Meta& meta, const QString& reason);
    void waveTransportStatus(const WaveStream::Meta& meta,
                             quint32 measurements, quint32 captured,
                             quint32 measurementDrops, quint32 captureDrops,
                             quint32 txDrops, quint64 transportMissing,
                             quint64 crcFailures, quint64 hostRxOverflow);

private slots:
    void onConnected();
    void onDisconnected();
    void onReadyRead();
    void onSocketError(QAbstractSocket::SocketError err);
    void onReconnectTimer();

private:
    void processFrame(const QByteArray& frame);
    void handleJoinRequest   (uint16_t src, const QByteArray& payload);
    void handleCoordReport   (uint16_t src, const QByteArray& payload);
    void handleHeartbeat     (uint16_t src, const QByteArray& payload);
    void handleLeaveRequest  (uint16_t src, const QByteArray& payload);
    void handleSoundMeasure  (uint16_t src, const QByteArray& payload);
    void handleBsServiceGroup(uint16_t src, const QByteArray& payload);
    void handleSoundSpeed    (uint16_t src, const QByteArray& payload);
    void handleRawTof        (uint16_t src, const QByteArray& payload);
    void processReceiveBuffer(); // NEW
    void processWaveFrame(const WaveStream::Frame& frame); // NEW
    void clearIncompleteWaves(const QString& reason); // NEW

    QString nowStr() const;

    QTcpSocket* socket_;
    QByteArray  recv_buf_;

    struct WaveAssembly { // NEW: bounded, ID-keyed reassembly; never "latest frame".
        WaveStream::Meta meta;
        QByteArray pcm;
        QBitArray received;
    };
    QHash<QString, WaveAssembly> wave_assemblies_;
    quint32 last_wave_packet_seq_ = 0;
    quint64 last_wave_boot_id_ = 0; // MODIFIED: USW3 boot identity is 64-bit.
    bool have_wave_packet_seq_ = false;
    quint64 transport_missing_ = 0;
    quint64 crc_failures_ = 0;
    quint64 host_rx_overflow_ = 0;

    QString  host_;
    quint16  port_         = 0;
    bool     want_connect_ = false;

    QTimer* reconnect_timer_;

    QMap<uint16_t, NodeEntry> nodes_;
    QMap<uint16_t, BsEntry>   base_stations_;
};
