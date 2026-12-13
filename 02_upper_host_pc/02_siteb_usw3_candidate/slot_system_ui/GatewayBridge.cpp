/*
 * GatewayBridge.cpp
 */

#include "GatewayBridge.h"
#include "Protocol.h"
#include <QDateTime>
#include <cstring>
#include <cmath> // NEW

static constexpr int HDR_LEN = 5;

GatewayBridge::GatewayBridge(QObject* parent)
    : QObject(parent),
    socket_(new QTcpSocket(this)),
    reconnect_timer_(new QTimer(this))
{
    reconnect_timer_->setInterval(5000);
    reconnect_timer_->setSingleShot(false);

    connect(socket_, &QTcpSocket::connected,    this, &GatewayBridge::onConnected);
    connect(socket_, &QTcpSocket::disconnected, this, &GatewayBridge::onDisconnected);
    connect(socket_, &QTcpSocket::readyRead,    this, &GatewayBridge::onReadyRead);
    connect(socket_,
            QOverload<QAbstractSocket::SocketError>::of(&QTcpSocket::errorOccurred),
            this, &GatewayBridge::onSocketError);
    connect(reconnect_timer_, &QTimer::timeout, this, &GatewayBridge::onReconnectTimer);
}

GatewayBridge::~GatewayBridge()
{
    disconnectFromGateway();
}

// ── 连接管理 ─────────────────────────────────────────────────────

void GatewayBridge::connectToGateway(const QString& ip, quint16 port)
{
    host_         = ip;
    port_         = port;
    want_connect_ = true;
    recv_buf_.clear();
    emit logMessage(QString("[连接] 正在连接 %1:%2 ...").arg(ip).arg(port));
    socket_->connectToHost(ip, port);
}

void GatewayBridge::disconnectFromGateway()
{
    want_connect_ = false;
    reconnect_timer_->stop();
    if (socket_->state() != QAbstractSocket::UnconnectedState)
        socket_->disconnectFromHost();
}

bool GatewayBridge::isConnected() const
{
    return socket_->state() == QAbstractSocket::ConnectedState;
}

void GatewayBridge::finalizeWaveStream(const QString& reason)
{
    clearIncompleteWaves(reason);
}

void GatewayBridge::preConfigBaseStation(uint16_t addr, uint8_t acoustic_slot,
                                         float x, float y, float z)
{
    BsEntry& bs      = base_stations_[addr];
    bs.addr          = addr;
    bs.acoustic_slot = acoustic_slot;
    bs.x = x; bs.y = y; bs.z = z;
    // 不重置 online / device_id，保留已知运行状态
    emit baseStationUpdated(bs);
}

void GatewayBridge::removePreConfigBaseStation(uint16_t addr)
{
    if (base_stations_.contains(addr)) {
        base_stations_.remove(addr);
        emit baseStationOffline(addr);
    }
}

// ── Slots ────────────────────────────────────────────────────────

void GatewayBridge::onConnected()
{
    reconnect_timer_->stop();
    emit connectionStateChanged(true,
                                QString("已连接 %1:%2").arg(host_).arg(port_));
    emit logMessage(QString("[连接] 成功 %1:%2").arg(host_).arg(port_));
}

void GatewayBridge::onDisconnected()
{
    clearIncompleteWaves("connection_closed"); // NEW
    emit connectionStateChanged(false, "已断开");
    emit logMessage("[连接] 断开");
    if (want_connect_) {
        emit logMessage("[连接] 5 秒后重连...");
        reconnect_timer_->start();
    }
}

void GatewayBridge::onSocketError(QAbstractSocket::SocketError)
{
    emit logMessage(QString("[错误] %1").arg(socket_->errorString()));
}

void GatewayBridge::onReconnectTimer()
{
    if (socket_->state() == QAbstractSocket::UnconnectedState) {
        emit logMessage(QString("[重连] %1:%2 ...").arg(host_).arg(port_));
        socket_->connectToHost(host_, port_);
    }
}

// ── 接收与解析 ───────────────────────────────────────────────────

// ── 帧同步辅助：计算指定偏移处的 payload 长度，-1=未知类型，-2=需要更多数据 ──
static int calcPayloadLen(const QByteArray& buf, int offset)
{
    if (buf.size() < offset + HDR_LEN) return -2;
    uint8_t msg = static_cast<uint8_t>(buf[offset + 4]);
    switch (static_cast<MessageType>(msg)) {
    case MessageType::MSG_JOIN_REQUEST:    return 5;
    case MessageType::MSG_JOIN_RESPONSE:   return 2;
    case MessageType::MSG_TIME_SYNC:       return 8;
    case MessageType::MSG_ACOUSTIC_SLOT:   return 1;
    case MessageType::MSG_COORD_REPORT:    return 13;
    case MessageType::MSG_RAW_TOF:         return static_cast<int>(RAW_TOF_PAYLOAD_LEN);
    case MessageType::MSG_HEARTBEAT:       return 1;
    case MessageType::MSG_LEAVE_REQUEST:   return 1;
    case MessageType::MSG_BS_SERVICE_GROUP:
    case MessageType::MSG_UWB_ALLOC_NODE:
        return static_cast<int>(BS_GROUP_PAYLOAD_LEN);
    case MessageType::MSG_BS_NEIGHBOR_LIST:
        if (buf.size() < offset + HDR_LEN + 1) return -2;
        return 1 + static_cast<uint8_t>(buf[offset + HDR_LEN])
                       * static_cast<int>(BS_NEIGHBOR_ENTRY_SIZE);
    case MessageType::MSG_SOUND_MEASURE:
        if (buf.size() < offset + HDR_LEN + 1) return -2;
        return 1 + static_cast<uint8_t>(buf[offset + HDR_LEN])
                       * static_cast<int>(SOUND_MEASURE_ENTRY_SIZE);
    case MessageType::MSG_SOUND_SPEED:
        if (buf.size() < offset + HDR_LEN + 1) return -2;
        return 1 + static_cast<uint8_t>(buf[offset + HDR_LEN])
                       * static_cast<int>(SOUND_SPEED_ENTRY_SIZE);
    default: return -1;
    }
}

static bool isFrameAddrValid(const QByteArray& buf, int offset)
{
    if (buf.size() < offset + HDR_LEN) return false;
    uint16_t dst = static_cast<uint8_t>(buf[offset + 0])
                   | (static_cast<uint16_t>(static_cast<uint8_t>(buf[offset + 1])) << 8);
    uint16_t src = static_cast<uint8_t>(buf[offset + 2])
                   | (static_cast<uint16_t>(static_cast<uint8_t>(buf[offset + 3])) << 8);
    uint8_t  msg = static_cast<uint8_t>(buf[offset + 4]);

    bool is_uplink = (msg == static_cast<uint8_t>(MessageType::MSG_JOIN_REQUEST)  ||
                      msg == static_cast<uint8_t>(MessageType::MSG_COORD_REPORT)  ||
                      msg == static_cast<uint8_t>(MessageType::MSG_HEARTBEAT)     ||
                      msg == static_cast<uint8_t>(MessageType::MSG_LEAVE_REQUEST) ||
                      msg == static_cast<uint8_t>(MessageType::MSG_SOUND_MEASURE) ||
                      msg == static_cast<uint8_t>(MessageType::MSG_UWB_REQUEST)   ||
                      msg == static_cast<uint8_t>(MessageType::MSG_RAW_TOF));
    bool is_downlink = (msg == static_cast<uint8_t>(MessageType::MSG_JOIN_RESPONSE)   ||
                        msg == static_cast<uint8_t>(MessageType::MSG_TIME_SYNC)        ||
                        msg == static_cast<uint8_t>(MessageType::MSG_ACOUSTIC_SLOT)    ||
                        msg == static_cast<uint8_t>(MessageType::MSG_UWB_ALLOC_NODE)   ||
                        msg == static_cast<uint8_t>(MessageType::MSG_BS_SERVICE_GROUP) ||
                        msg == static_cast<uint8_t>(MessageType::MSG_BS_NEIGHBOR_LIST) ||
                        msg == static_cast<uint8_t>(MessageType::MSG_SOUND_SPEED));

    using namespace GatewayConfig;
    if (is_uplink) {
        if (dst != ADDR_GATEWAY && dst != ADDR_BROADCAST) return false;
        return (src >= ADDR_BS_START   && src <= ADDR_BS_END) ||
               (src >= ADDR_NODE_START && src <= ADDR_NODE_END);
    }
    if (is_downlink) {
        if (src != ADDR_GATEWAY) return false;
        return (dst == ADDR_BROADCAST) ||
               (dst >= ADDR_BS_START   && dst <= ADDR_BS_END) ||
               (dst >= ADDR_NODE_START && dst <= ADDR_NODE_END);
    }
    return false;
}

void GatewayBridge::onReadyRead()
{
    ingestBytesForTest(socket_->readAll());
}

void GatewayBridge::ingestBytesForTest(const QByteArray& bytes)
{
    recv_buf_.append(bytes);
    // NEW: hard bound protects acquisition from an unparseable/noisy stream.
    constexpr qsizetype MaxReceiveBytes = 2 * 1024 * 1024;
    if (recv_buf_.size() > MaxReceiveBytes) {
        qsizetype remove = recv_buf_.size() - MaxReceiveBytes;
        recv_buf_.remove(0, remove);
        ++host_rx_overflow_;
        emit logMessage(QString("[USW2] host receive buffer overflow; discarded %1 bytes")
                            .arg(remove));
    }
    processReceiveBuffer();
}

void GatewayBridge::processReceiveBuffer()
{
    // MODIFIED: USW2 and existing LoRa frames can share the forwarded stream.
    while (!recv_buf_.isEmpty()) {
        if (quint8(recv_buf_[0]) == WaveStream::Magic0) {
            if (recv_buf_.size() < 2) break;
            if (quint8(recv_buf_[1]) == WaveStream::Magic1) {
                WaveStream::Frame wave;
                qsizetype consumed = 0;
                QString error;
                auto result = WaveStream::parseAtStart(recv_buf_, &wave,
                                                        &consumed, &error);
                if (result == WaveStream::ParseResult::NeedMore) break;
                if (result == WaveStream::ParseResult::Invalid) {
                    if (error == "crc32") ++crc_failures_;
                    recv_buf_.remove(0, 1); // resynchronize at next magic
                    continue;
                }
                QByteArray raw = recv_buf_.left(consumed);
                recv_buf_.remove(0, consumed);
                emit rawFrameReceived(raw);
                processWaveFrame(wave);
                continue;
            }
        }

        if (recv_buf_.size() < HDR_LEN) break;

        int  plen    = calcPayloadLen(recv_buf_, 0);
        bool addr_ok = isFrameAddrValid(recv_buf_, 0);

        if (plen == -2) break;

        if (plen == -1 || !addr_ok) {
            recv_buf_.remove(0, 1);
            continue;
        }

        if (recv_buf_.size() < HDR_LEN + plen) break;

        QByteArray frame = recv_buf_.left(HDR_LEN + plen);
        recv_buf_.remove(0, HDR_LEN + plen);
        emit rawFrameReceived(frame);
        processFrame(frame);
    }
}

static quint32 readLe32(const char* p)
{
    return quint32(quint8(p[0])) | (quint32(quint8(p[1])) << 8)
           | (quint32(quint8(p[2])) << 16) | (quint32(quint8(p[3])) << 24);
}

static QString waveKey(const WaveStream::Meta& m)
{
    return QString("%1:%2:%3:%4").arg(m.bootId).arg(m.measurementId)
        .arg(m.bsAddr).arg(m.acousticSlot);
}

void GatewayBridge::processWaveFrame(const WaveStream::Frame& frame)
{
    const auto& m = frame.meta;
    if (have_wave_packet_seq_ && m.bootId == last_wave_boot_id_) {
        quint32 expected = last_wave_packet_seq_ + 1u;
        quint32 gap = m.packetSeq - expected;
        if (m.packetSeq != expected && gap < 0x80000000u)
            transport_missing_ += gap;
    }
    last_wave_packet_seq_ = m.packetSeq;
    last_wave_boot_id_ = m.bootId;
    have_wave_packet_seq_ = true;

    if (m.type == WaveStream::TypeRange) {
        if (frame.payload.size() != 8) return;
        const char* p = frame.payload.constData();
        quint16 payloadBs = quint8(p[0]) | (quint16(quint8(p[1])) << 8);
        float tof = 0.f;
        memcpy(&tof, p + 2, sizeof(tof));
        const quint8 groupBit = m.groupIdx < 8u ? quint8(1u << m.groupIdx) : 0u;
        if (payloadBs != m.bsAddr || !std::isfinite(tof) || m.bsAddr == 0u
            || m.groupIdx >= 4u || m.acousticSlot >= 4u
            || m.slotStatus != 0u || !m.cycleAligned
            || !(m.expectedMask & groupBit) || !(m.receivedMask & groupBit)
            || !(m.freshMask & groupBit)) {
            emit logMessage("USW3 rejected inconsistent RANGE metadata");
            return;
        }
        emit rawTofV2Reported(m, tof); // NEW: do not duplicate legacy signal.
        return;
    }

    if (m.type == WaveStream::TypeMeasurementError) {
        if (!frame.payload.isEmpty()) return;
        emit measurementErrorReported(m);
        return;
    }

    if (m.type == WaveStream::TypeCycleStatus) {
        if (frame.payload.size() != 44) return;
        const char* p = frame.payload.constData();
        emit cycleStatusReported(m, readLe32(p), readLe32(p + 4),
            readLe32(p + 8), readLe32(p + 12), readLe32(p + 16),
            readLe32(p + 20), readLe32(p + 24), readLe32(p + 28),
            readLe32(p + 32), readLe32(p + 36), readLe32(p + 40),
            transport_missing_, crc_failures_, host_rx_overflow_);
        return;
    }

    if (m.type == WaveStream::TypeStatus) {
        if (frame.payload.size() != 44) return;
        const char* p = frame.payload.constData();
        emit waveTransportStatus(m, readLe32(p), readLe32(p + 4),
                                 readLe32(p + 8), readLe32(p + 12),
                                 readLe32(p + 16), transport_missing_,
                                 crc_failures_, host_rx_overflow_);
        return;
    }

    if (m.type != WaveStream::TypeWaveChunk
        || !(m.flags & WaveStream::FlagPcm24Le)
        || m.totalSamples != WaveStream::FullSampleCount
        || m.sampleCount == 0 || m.sampleCount > 64
        || m.payloadLength != m.sampleCount * 3u
        || m.chunkCount != (m.totalSamples + 63u) / 64u
        || m.chunkIndex >= m.chunkCount
        || m.sampleOffset != m.chunkIndex * 64u
        || m.sampleCount != qMin<quint32>(64u, m.totalSamples - m.sampleOffset)
        || quint32(m.sampleOffset) + m.sampleCount > m.totalSamples)
        return;

    const QString key = waveKey(m);
    if (!wave_assemblies_.contains(key)) {
        // NEW: at most four delayed frames; evicted data is explicitly incomplete.
        if (wave_assemblies_.size() >= 4) {
            auto oldest = wave_assemblies_.begin();
            emit waveformIncomplete(oldest->meta, "host_reassembly_capacity");
            wave_assemblies_.erase(oldest);
        }
        WaveAssembly a;
        a.meta = m;
        a.pcm.resize(m.totalSamples * 3u);
        a.received.resize(m.chunkCount);
        a.received.fill(false);
        wave_assemblies_.insert(key, a);
    }
    WaveAssembly& a = wave_assemblies_[key];
    if (a.meta.chunkCount != m.chunkCount || a.meta.totalSamples != m.totalSamples) {
        emit waveformIncomplete(a.meta, "metadata_changed");
        wave_assemblies_.remove(key);
        return;
    }
    if (!a.received.testBit(m.chunkIndex)) {
        memcpy(a.pcm.data() + m.sampleOffset * 3u,
               frame.payload.constData(), frame.payload.size());
        a.received.setBit(m.chunkIndex);
    }
    bool complete = true;
    for (qsizetype i = 0; i < a.received.size(); ++i)
        if (!a.received.testBit(i)) { complete = false; break; }
    if (complete) {
        emit waveformCompleted(a.meta, a.pcm, transport_missing_, crc_failures_,
                               host_rx_overflow_);
        wave_assemblies_.remove(key);
    }
}

void GatewayBridge::clearIncompleteWaves(const QString& reason)
{
    for (const auto& assembly : std::as_const(wave_assemblies_))
        emit waveformIncomplete(assembly.meta, reason);
    wave_assemblies_.clear();
}

void GatewayBridge::processFrame(const QByteArray& frame)
{
    if (frame.size() < HDR_LEN) return;

    uint16_t dst = static_cast<uint8_t>(frame[0])
                   | (static_cast<uint16_t>(static_cast<uint8_t>(frame[1])) << 8);
    uint16_t src = static_cast<uint8_t>(frame[2])
                   | (static_cast<uint16_t>(static_cast<uint8_t>(frame[3])) << 8);
    uint8_t  msg = static_cast<uint8_t>(frame[4]);
    QByteArray payload = frame.mid(HDR_LEN);

    switch (static_cast<MessageType>(msg)) {
    // 上行帧：src 是设备地址
    case MessageType::MSG_JOIN_REQUEST:
        handleJoinRequest(src, payload);
        break;
    case MessageType::MSG_COORD_REPORT:
        handleCoordReport(src, payload);
        break;
    case MessageType::MSG_HEARTBEAT:
        handleHeartbeat(src, payload);
        break;
    case MessageType::MSG_LEAVE_REQUEST:
        handleLeaveRequest(src, payload);
        break;
    case MessageType::MSG_SOUND_MEASURE:
        handleSoundMeasure(src, payload);
        break;
    case MessageType::MSG_RAW_TOF:
        handleRawTof(src, payload);
        break;

    // 下行帧：dst 是节点/基站地址
    case MessageType::MSG_BS_SERVICE_GROUP:
    case MessageType::MSG_UWB_ALLOC_NODE:
        handleBsServiceGroup(dst, payload);
        break;
    case MessageType::MSG_SOUND_SPEED:
        handleSoundSpeed(dst, payload);
        break;

    default:
        break;
    }
}

// ── 消息处理 ─────────────────────────────────────────────────────

void GatewayBridge::handleJoinRequest(uint16_t src, const QByteArray& payload)
{
    if (payload.size() < 5) return;

    if (src == GatewayConfig::ADDR_GATEWAY) {
        emit logMessage("[警告] 忽略来自 0x0000 的入网请求（帧同步异常）");
        return;
    }

    uint32_t device_id =
        static_cast<uint8_t>(payload[0]) |
        (static_cast<uint32_t>(static_cast<uint8_t>(payload[1])) <<  8) |
        (static_cast<uint32_t>(static_cast<uint8_t>(payload[2])) << 16) |
        (static_cast<uint32_t>(static_cast<uint8_t>(payload[3])) << 24);
    uint8_t device_type = static_cast<uint8_t>(payload[4]);

    if (device_type == GatewayConfig::DEVICE_TYPE_BS) {
        if (src < GatewayConfig::ADDR_BS_START || src > GatewayConfig::ADDR_BS_END) {
            emit logMessage(QString("[警告] 基站入网地址 0x%1 超出范围，忽略")
                                .arg(src, 4, 16, QChar('0')));
            return;
        }
        BsEntry& bs  = base_stations_[src];
        bs.addr      = src;
        bs.device_id = device_id;
        bs.online    = true;
        emit baseStationUpdated(bs);
        emit logMessage(QString("[入网] 基站 0x%1  ID=0x%2")
                            .arg(src, 4, 16, QChar('0'))
                            .arg(device_id, 8, 16, QChar('0')).toUpper());
    } else if (device_type == GatewayConfig::DEVICE_TYPE_NODE) {
        if (src < GatewayConfig::ADDR_NODE_START || src > GatewayConfig::ADDR_NODE_END) {
            emit logMessage(QString("[警告] 节点入网地址 0x%1 超出范围，忽略")
                                .arg(src, 4, 16, QChar('0')));
            return;
        }
        NodeEntry& node = nodes_[src];
        node.addr       = src;
        node.device_id  = device_id;
        node.online     = true;
        node.last_seen  = nowStr();
        emit nodeUpdated(node);
        emit logMessage(QString("[入网] 节点 0x%1  ID=0x%2")
                            .arg(src, 4, 16, QChar('0'))
                            .arg(device_id, 8, 16, QChar('0')).toUpper());
    } else {
        emit logMessage(QString("[警告] 未知设备类型 0x%1，src=0x%2，忽略")
                            .arg(device_type, 2, 16, QChar('0'))
                            .arg(src, 4, 16, QChar('0')));
    }
}

void GatewayBridge::handleCoordReport(uint16_t src, const QByteArray& payload)
{
    if (payload.size() < 13) return;
    float x, y, z;
    memcpy(&x, payload.constData() + 0, 4);
    memcpy(&y, payload.constData() + 4, 4);
    memcpy(&z, payload.constData() + 8, 4);

    if (src < GatewayConfig::ADDR_NODE_START || src > GatewayConfig::ADDR_NODE_END) {
        emit logMessage(QString("[警告] 坐标上报来自非节点地址 0x%1，忽略")
                            .arg(src, 4, 16, QChar('0')));
        return;
    }

    NodeEntry& node = nodes_[src];
    node.addr      = src;
    node.online    = true;
    node.x = x; node.y = y; node.z = z;
    node.last_seen = nowStr();
    emit nodeUpdated(node);
    emit positionReported(src, x, y, z);
    emit logMessage(QString("[坐标] 节点 0x%1  (%2, %3, %4)")
                        .arg(src, 4, 16, QChar('0'))
                        .arg(static_cast<double>(x), 0, 'f', 2)
                        .arg(static_cast<double>(y), 0, 'f', 2)
                        .arg(static_cast<double>(z), 0, 'f', 2));
}

void GatewayBridge::handleHeartbeat(uint16_t src, const QByteArray&)
{
    if (nodes_.contains(src)) {
        nodes_[src].online    = true;
        nodes_[src].last_seen = nowStr();
        emit nodeUpdated(nodes_[src]);
    } else if (base_stations_.contains(src)) {
        base_stations_[src].online = true;
        emit baseStationUpdated(base_stations_[src]);
    }
    emit logMessage(QString("[心跳] 0x%1").arg(src, 4, 16, QChar('0')));
}

void GatewayBridge::handleLeaveRequest(uint16_t src, const QByteArray&)
{
    if (nodes_.contains(src)) {
        nodes_[src].online = false;
        emit nodeOffline(src);
        emit logMessage(QString("[离网] 节点 0x%1").arg(src, 4, 16, QChar('0')));
    } else if (base_stations_.contains(src)) {
        base_stations_[src].online = false;
        emit baseStationOffline(src);
        emit baseStationUpdated(base_stations_[src]);
        emit logMessage(QString("[离网] 基站 0x%1").arg(src, 4, 16, QChar('0')));
    }
}

void GatewayBridge::handleSoundMeasure(uint16_t src, const QByteArray& payload)
{
    if (payload.size() < 1) return;
    uint8_t count = static_cast<uint8_t>(payload[0]);
    emit logMessage(QString("[声速测量] 基站 0x%1 上报 %2 条")
                        .arg(src, 4, 16, QChar('0')).arg(count));
}

void GatewayBridge::handleBsServiceGroup(uint16_t dst,
                                         const QByteArray& payload)
{
    if (payload.size() < static_cast<int>(BS_GROUP_PAYLOAD_LEN)) return;

    const uint8_t* p = reinterpret_cast<const uint8_t*>(payload.constData());
    uint8_t bs_count = p[0];
    p++;

    NodeEntry& node = nodes_[dst];
    node.addr = dst;
    node.bound_bs.clear();

    for (int i = 0; i < GatewayConfig::BS_GROUP_SIZE; i++) {
        uint16_t bs_addr = p[0] | (static_cast<uint16_t>(p[1]) << 8);
        float bx, by, bz;
        memcpy(&bx, p + 2,  4);
        memcpy(&by, p + 6,  4);
        memcpy(&bz, p + 10, 4);
        uint8_t acoustic_slot = p[14];  // BS_ENTRY_SIZE=15

        if (i < bs_count && bs_addr != 0) {
            node.bound_bs.append(bs_addr);
            // 反写基站坐标和声学时隙
            BsEntry& bs      = base_stations_[bs_addr];
            bs.addr          = bs_addr;
            bs.acoustic_slot = acoustic_slot;
            bs.x = bx; bs.y = by; bs.z = bz;
            emit baseStationUpdated(bs);
        }
        p += BS_ENTRY_SIZE;
    }

    node.slot_desc.first_slot = p[0];
    node.slot_desc.step       = p[1];
    node.slot_desc.count      = p[2];

    // 为每个绑定基站预填初始声速 340 m/s（未收到网关下发前的默认值）
    for (uint16_t bs_addr : std::as_const(node.bound_bs)) {
        bool found = false;
        for (const auto& se : std::as_const(node.bs_speeds)) {
            if (se.bs_addr == bs_addr) { found = true; break; }
        }
        if (!found) {
            BsSpeedEntry init;
            init.bs_addr = bs_addr;
            init.speed   = GatewayConfig::SOUND_SPEED_DEFAULT;
            node.bs_speeds.append(init);
        }
    }

    node.online    = true;
    node.last_seen = nowStr();
    emit nodeUpdated(node);

    emit logMessage(QString("[服务组] 节点 0x%1  基站数=%2  "
                            "时隙: first=%3 step=%4 count=%5")
                        .arg(dst, 4, 16, QChar('0'))
                        .arg(bs_count)
                        .arg(node.slot_desc.first_slot)
                        .arg(node.slot_desc.step)
                        .arg(node.slot_desc.count));
}

void GatewayBridge::handleSoundSpeed(uint16_t dst,
                                     const QByteArray& payload)
{
    if (payload.size() < 1) return;
    const uint8_t* p = reinterpret_cast<const uint8_t*>(payload.constData());
    uint8_t count = p[0];
    p++;

    if (payload.size() < 1 + count * static_cast<int>(SOUND_SPEED_ENTRY_SIZE)) return;

    if (!nodes_.contains(dst)) {
        emit logMessage(QString("[声速] 忽略未知节点 0x%1 的声速帧")
                            .arg(dst, 4, 16, QChar('0')));
        return;
    }

    NodeEntry& node = nodes_[dst];
    node.bs_speeds.clear();

    for (int i = 0; i < count; i++) {
        BsSpeedEntry entry;
        entry.bs_addr = p[0] | (static_cast<uint16_t>(p[1]) << 8);
        memcpy(&entry.speed, p + 2, 4);
        node.bs_speeds.append(entry);
        p += SOUND_SPEED_ENTRY_SIZE;

        emit logMessage(QString("[声速] 节点 0x%1  BS 0x%2 → %3 m/s")
                            .arg(dst,           4, 16, QChar('0'))
                            .arg(entry.bs_addr, 4, 16, QChar('0'))
                            .arg(static_cast<double>(entry.speed), 0, 'f', 2));
    }

    node.last_seen = nowStr();
    emit nodeUpdated(node);
    emit rangingReported(dst, node.bs_speeds);
}

void GatewayBridge::handleRawTof(uint16_t src, const QByteArray& payload)
{
    if (payload.size() < static_cast<int>(RAW_TOF_PAYLOAD_LEN)) return;

    if (src < GatewayConfig::ADDR_NODE_START || src > GatewayConfig::ADDR_NODE_END) {
        emit logMessage(QString("[警告] 原始测距来自非节点地址 0x%1，忽略")
                            .arg(src, 4, 16, QChar('0')));
        return;
    }

    const uint8_t* p = reinterpret_cast<const uint8_t*>(payload.constData());
    uint16_t bs_addr = p[0] | (static_cast<uint16_t>(p[1]) << 8);
    float    tof_ms;
    memcpy(&tof_ms, p + 2, 4);
    uint8_t  found_idx  = p[6];
    uint8_t  valid_mask = p[7];

    emit logMessage(QString("[原始测距] 节点 0x%1  BS 0x%2  tof=%3 ms  idx=%4  mask=0x%5")
                        .arg(src,     4, 16, QChar('0'))
                        .arg(bs_addr, 4, 16, QChar('0'))
                        .arg(static_cast<double>(tof_ms), 0, 'f', 3)
                        .arg(found_idx == 0xFF ? QString("未知") : QString::number(found_idx))
                        .arg(valid_mask, 2, 16, QChar('0')));

    emit rawTofReported(src, bs_addr, tof_ms, found_idx, valid_mask);
}

QString GatewayBridge::nowStr() const
{
    return QDateTime::currentDateTime().toString("hh:mm:ss.zzz");
}
