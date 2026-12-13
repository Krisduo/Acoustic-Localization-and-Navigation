// NEW: SYNTHETIC TEST ONLY. Exercises real ExperimentLog/CsvSink and GatewayBridge.
#include "ExperimentLog.h"
#include "../../StandardEventsRuntimeTests.h"

#include <QApplication>
#include <QDir>
#include <QEventLoop>
#include <QKeyEvent>
#include <QLineEdit>
#include <QSet>
#include <QTcpServer>
#include <QTcpSocket>
#include <QTimer>
#include <QWidget>
#include <cstring>
#include <memory>

namespace {

QSet<QString> sessions()
{
    const QStringList names = QDir(QDir::currentPath() + "/p03_logs")
        .entryList(QDir::Dirs | QDir::NoDotAndDotDot);
    return QSet<QString>(names.cbegin(), names.cend());
}

// NEW: return the single session made by one test mode.
QString newSession(const QSet<QString>& before)
{
    const auto after = sessions();
    const auto made = after - before;
    if (made.size() != 1) qFatal("SYNTHETIC test did not create exactly one session");
    return *made.cbegin();
}

void sendKey(QObject& target, int key, Qt::KeyboardModifiers modifiers = Qt::NoModifier,
             bool autoRepeat = false)
{
    QKeyEvent event(QEvent::KeyPress, key, modifiers, QString(), autoRepeat, 1);
    QApplication::sendEvent(&target, &event);
}

void sendRemainingSequence(QObject& target)
{
    for (int key : {Qt::Key_L, Qt::Key_1, Qt::Key_2, Qt::Key_3, Qt::Key_4, Qt::Key_E})
        sendKey(target, key);
}

void waitMs(int milliseconds) // NEW: test event-loop wait, never production blocking input.
{
    QEventLoop loop;
    QTimer::singleShot(milliseconds, &loop, &QEventLoop::quit);
    loop.exec();
}

int e2LoggerTest(QApplication& app)
{
    const auto before=sessions();
    GatewayBridge bridge;
    E2Control e2;
    QWidget surface;
    QLineEdit editor(&surface); // NEW: exercise focus protection in the real filter.
    surface.show(); surface.setFocus(); app.processEvents();
    int reminders=0;
    QObject::connect(&e2,&E2Control::noticeRaised,&surface,
        [&](const QString&,bool error){if(!error)++reminders;});
    {
        ExperimentLog log(app,bridge,e2,300); // NEW: 300 ms test threshold; production is 120 s.
        QTimer measurements;
        int sample=0;
        QObject::connect(&measurements,&QTimer::timeout,&surface,[&]{
            bridge.rawTofReported(0x0102,quint16(1+sample%4),8.0f+sample*0.001f,
                                  quint8(sample%4),0x0f);
            ++sample;
        });
        measurements.start(5);
        e2.requestStart();

        editor.setFocus(); app.processEvents();
        sendKey(editor,Qt::Key_1); // NEW: editing a field must not label or reset E2.
        surface.setFocus(); app.processEvents();

        // NEW: baseline expiry is reminder-only; collection continues and no event is inferred.
        waitMs(500);
        waitMs(250);
        if(reminders!=1) qFatal("E2 baseline reminder count=%d",reminders);

        // NEW: R1 acceptance path 1->0->2->0 plus duplicate/reverse/no-op rejection.
        sendKey(surface,Qt::Key_1);
        waitMs(180);
        sendKey(surface,Qt::Key_1,Qt::NoModifier,true); // NEW: long-press repeat ignored.
        sendKey(surface,Qt::Key_1); // duplicate: no event and must not reset timer
        sendKey(surface,Qt::Key_2); // reverse switch: rejected until 0
        waitMs(220);                // crosses 300 ms from valid Key_1, not from duplicate
        if(reminders!=2) qFatal("E2 duplicate key reset timer; reminder count=%d",reminders);
        sendKey(surface,Qt::Key_0);
        sendKey(surface,Qt::Key_0); // already clear: no event/no reset
        sendKey(surface,Qt::Key_2);
        sendKey(surface,Qt::Key_0);
        waitMs(500);
        if(reminders!=3) qFatal("E2 R1 final recovery reminder count=%d",reminders);
        e2.requestNextRound();

        // NEW: R2 reverse plan.
        for(int key:{Qt::Key_2,Qt::Key_0,Qt::Key_1,Qt::Key_0}) sendKey(surface,key);
        waitMs(500);
        if(reminders!=4) qFatal("E2 R2 final recovery reminder count=%d",reminders);
        e2.requestNextRound();

        // NEW: R3 repeats R1; final confirmation is explicit End.
        for(int key:{Qt::Key_1,Qt::Key_0,Qt::Key_2,Qt::Key_0}) sendKey(surface,key);
        waitMs(500);
        waitMs(250); // expiry remains a single reminder while measurement timer continues
        if(reminders!=5) qFatal("E2 R3 reminder count=%d",reminders);
        e2.requestEnd();
        measurements.stop();
        if(sample<100) qFatal("E2 reminder test did not continue measurement reception");
    }
    qInfo().noquote()<<"SYNTHETIC_E2_SESSION"
                     <<QDir::currentPath()+"/p03_logs/"+newSession(before);
    return 0;
}

int e2ExitLoggerTest(QApplication& app) // NEW: verify destructor flush without explicit End.
{
    const auto before=sessions();
    GatewayBridge bridge;
    E2Control e2;
    QWidget surface;
    surface.show(); surface.setFocus(); app.processEvents();
    {
        ExperimentLog log(app,bridge,e2,50);
        e2.requestStart();
        sendKey(surface,Qt::Key_1);
        bridge.rawTofReported(0x0102,1,8.125f,0,0x01);
        waitMs(20);
    } // NEW: active E2 is closed as incomplete; CsvSink destructor must drain it.
    qInfo().noquote()<<"SYNTHETIC_E2_EXIT_SESSION"
                     <<QDir::currentPath()+"/p03_logs/"+newSession(before);
    return 0;
}

int completeLoggerTest(QApplication& app)
{
    const auto before = sessions();
    GatewayBridge bridge;
    E2Control e2;
    QWidget surface;
    QLineEdit editor(&surface);
    surface.show();
    app.processEvents();
    {
        ExperimentLog log(app, bridge, e2);
        editor.setFocus();
        app.processEvents();
        sendKey(editor, Qt::Key_S); // ignored while editing

        surface.setFocus();
        app.processEvents();
        sendKey(surface, Qt::Key_S, Qt::ControlModifier); // ignored modifier
        sendKey(surface, Qt::Key_S, Qt::NoModifier, true); // ignored autorepeat
        sendKey(surface, Qt::Key_L); // rejected before RUN_START
        sendKey(surface, Qt::Key_S);
        for (int i = 0; i < 2000; ++i) {
            bridge.rawTofReported(0x0102, quint16(1 + i % 4),
                                  float(8.0 + i * 0.0001), quint8(i % 4), 0x0f);
        }
        bridge.positionReported(0x0102, 1.25f, -2.5f, 0.75f);
        QVector<BsSpeedEntry> speeds{{1, 340.25f}, {2, 341.5f}};
        bridge.rangingReported(0x0102, speeds);
        bridge.logMessage("SYNTHETIC, quoted \"status\"");
        sendKey(surface, Qt::Key_L);
        sendKey(surface, Qt::Key_1);
        sendKey(surface, Qt::Key_1); // rejected duplicate; next remains Key_2
        for (int key : {Qt::Key_2, Qt::Key_3, Qt::Key_4, Qt::Key_E})
            sendKey(surface, key);

        sendKey(surface, Qt::Key_S); // second independent run
        bridge.rawTofReported(0x0203, 4, 12.5f, 0xff, 0x05);
        sendRemainingSequence(surface);
        bridge.rawTofReported(0x0203, 4, 99.0f, 0, 0xff); // ignored after RUN_END
    } // real destructor drains the 2001 queued cycle rows
    qInfo().noquote() << "SYNTHETIC_COMPLETE_SESSION"
                      << QDir::currentPath() + "/p03_logs/" + newSession(before);
    return 0;
}

int incompleteLoggerTest(QApplication& app)
{
    const auto before = sessions();
    GatewayBridge bridge;
    E2Control e2;
    QWidget surface;
    surface.show();
    surface.setFocus();
    app.processEvents();
    {
        ExperimentLog log(app, bridge, e2);
        sendKey(surface, Qt::Key_S);
        bridge.rawTofReported(0x0102, 1, 8.125f, 0, 0x01);
        sendKey(surface, Qt::Key_L);
    } // no RUN_END: rows must still be drained and remain visibly incomplete
    qInfo().noquote() << "SYNTHETIC_INCOMPLETE_SESSION"
                      << QDir::currentPath() + "/p03_logs/" + newSession(before);
    return 0;
}

void appendU16(QByteArray& bytes, quint16 value)
{
    bytes.append(char(value & 0xff));
    bytes.append(char(value >> 8));
}

void setU16(QByteArray& bytes,int at,quint16 v){bytes[at]=char(v);bytes[at+1]=char(v>>8);}
void setU32(QByteArray& bytes,int at,quint32 v){
    for(int i=0;i<4;++i)bytes[at+i]=char(v>>(8*i));
}
void setU64(QByteArray& bytes,int at,quint64 v){
    setU32(bytes,at,quint32(v));setU32(bytes,at+4,quint32(v>>32));
}

QByteArray uswPacket(WaveStream::Meta m,const QByteArray& payload,quint32 seq)
{
    QByteArray packet(WaveStream::HeaderSize,0);
    packet[0]=char(WaveStream::Magic0);packet[1]=char(WaveStream::Magic1);
    packet[2]=char(WaveStream::Version);packet[3]=char(m.type);
    packet[4]=char(m.flags);packet[5]=char(WaveStream::HeaderSize);
    setU16(packet,6,quint16(payload.size()));setU32(packet,8,seq);
    setU64(packet,12,m.bootId);setU32(packet,20,m.measurementId);
    setU32(packet,24,m.cycleId);setU64(packet,28,m.deviceTickUs);
    setU16(packet,36,m.nodeAddr);setU16(packet,38,m.bsAddr);
    packet[40]=char(m.acousticSlot);packet[41]=char(m.groupIdx);
    packet[42]=char(m.slotStatus);packet[43]=char(m.cycleAligned);
    setU16(packet,44,m.chunkIndex);setU16(packet,46,m.chunkCount);
    setU16(packet,48,m.sampleOffset);setU16(packet,50,m.sampleCount);
    setU16(packet,52,m.totalSamples);packet[54]=char(m.expectedMask);
    packet[55]=char(m.receivedMask);packet[56]=char(m.freshMask);
    packet[57]=char(m.timeoutMask);packet[58]=char(m.errorMask);
    packet[59]=char(m.staleMask);packet[60]=char(m.neverSeenMask);
    packet[61]=char(m.cycleComplete);setU32(packet,62,m.deviceCaptureDrop);
    setU32(packet,66,m.deviceTxDrop);packet+=payload;
    quint32 crc=WaveStream::crc32(packet.constData(),packet.size());
    QByteArray tail(4,0);setU32(tail,0,crc);packet+=tail;return packet;
}

void appendFloat(QByteArray& bytes, float value)
{
    char raw[sizeof value];
    std::memcpy(raw, &value, sizeof value);
    bytes.append(raw, sizeof value);
}

void appendHeader(QByteArray& bytes, quint16 dst, quint16 src, MessageType type)
{
    appendU16(bytes, dst);
    appendU16(bytes, src);
    bytes.append(char(static_cast<quint8>(type)));
}

QByteArray gatewayFixture()
{
    // MODIFIED: clean captured-stream equivalent; parser resynchronization is out of scope.
    QByteArray bytes;
    appendHeader(bytes, 0x0000, 0x0102, MessageType::MSG_RAW_TOF);
    appendU16(bytes, 0x0002); appendFloat(bytes, 8.0548f);
    bytes.append(char(1)); bytes.append(char(0x0d));
    appendHeader(bytes, 0x0000, 0x0102, MessageType::MSG_COORD_REPORT);
    appendFloat(bytes, 1.25f); appendFloat(bytes, -2.5f); appendFloat(bytes, 0.75f);
    bytes.append(char(1));
    appendHeader(bytes, 0x0000, 0x0102, MessageType::MSG_RAW_TOF);
    appendU16(bytes, 0x0004); appendFloat(bytes, 12.5f);
    bytes.append(char(0xff)); bytes.append(char(0x05));
    return bytes;
}

quint32 bits(float value)
{
    quint32 result;
    std::memcpy(&result, &value, sizeof result);
    return result;
}

struct TofCapture { quint16 node, anchor; quint32 tofBits; quint8 logical, mask; };
struct PositionCapture { quint16 node; quint32 xBits, yBits, zBits; };
struct Capture { QVector<TofCapture> tof; QVector<PositionCapture> position; };

bool same(const Capture& left, const Capture& right)
{
    if (left.tof.size() != right.tof.size()
        || left.position.size() != right.position.size()) return false;
    for (int i = 0; i < left.tof.size(); ++i) {
        const auto& a = left.tof[i]; const auto& b = right.tof[i];
        if (a.node != b.node || a.anchor != b.anchor || a.tofBits != b.tofBits
            || a.logical != b.logical || a.mask != b.mask) return false;
    }
    for (int i = 0; i < left.position.size(); ++i) {
        const auto& a = left.position[i]; const auto& b = right.position[i];
        if (a.node != b.node || a.xBits != b.xBits || a.yBits != b.yBits
            || a.zBits != b.zBits) return false;
    }
    return true;
}

Capture replayOnce(QApplication& app, const QByteArray& fixture, bool withLogger)
{
    GatewayBridge bridge;
    E2Control e2;
    QWidget surface;
    surface.show(); surface.setFocus(); app.processEvents();
    std::unique_ptr<ExperimentLog> log;
    if (withLogger) {
        log = std::make_unique<ExperimentLog>(app, bridge, e2);
        sendKey(surface, Qt::Key_S);
    }

    Capture capture;
    QObject::connect(&bridge, &GatewayBridge::rawTofReported, &surface,
        [&](quint16 node, quint16 anchor, float tof, quint8 logical, quint8 mask) {
            capture.tof.push_back({node, anchor, bits(tof), logical, mask});
        });
    QObject::connect(&bridge, &GatewayBridge::positionReported, &surface,
        [&](quint16 node, float x, float y, float z) {
            capture.position.push_back({node, bits(x), bits(y), bits(z)});
        });
    // MODIFIED: exact production parser, deterministic partial/sticky delivery,
    // without depending on network namespace availability in the test runner.
    bridge.ingestBytesForTest(fixture.left(23));
    bridge.ingestBytesForTest(fixture.mid(23));
    if (withLogger) sendRemainingSequence(surface);
    return capture;
}

int replayTest(QApplication& app)
{
    const auto before = sessions();
    const QByteArray fixture = gatewayFixture();
    const Capture baseline = replayOnce(app, fixture, false);
    const Capture observed = replayOnce(app, fixture, true);
    if (baseline.tof.size() != 2 || baseline.position.size() != 1)
        qFatal("SYNTHETIC replay did not exercise all expected gateway reports");
    if (!same(baseline, observed)) qFatal("P0-3 observer changed replay outputs");
    for (const auto& row : observed.tof)
        qInfo("SYNTHETIC_REPLAY TOF node=%u anchor=%u logical=%u mask=%u bits=0x%08x",
              row.node, row.anchor, row.logical, row.mask, row.tofBits);
    for (const auto& row : observed.position)
        qInfo("SYNTHETIC_REPLAY POS node=%u x=0x%08x y=0x%08x z=0x%08x",
              row.node, row.xBits, row.yBits, row.zBits);
    qInfo("PASS: identical synthetic gateway bytes produced bit-identical outputs with/without logger");
    qInfo().noquote() << "SYNTHETIC_REPLAY_SESSION"
                      << QDir::currentPath() + "/p03_logs/" + newSession(before);
    return 0;
}

int waveStreamTest(QApplication& app)
{
    const auto before=sessions();GatewayBridge bridge;E2Control e2;QWidget surface;
    surface.show();surface.setFocus();app.processEvents();
    int rangeCount=0,completeCount=0,statusCount=0,incompleteCount=0;
    int errorCount=0,cycleStatusCount=0;quint32 completedId=0;
    QByteArray completedPcm;quint64 seenMissing=0,seenCrc=0;
    QObject::connect(&bridge,&GatewayBridge::rawTofV2Reported,&surface,
        [&](const WaveStream::Meta& m,float tof){
            if((m.measurementId!=100u && m.measurementId!=300u)
               || bits(tof)!=bits(8.0548f))
                qFatal("USW3 range identity/value mismatch");
            ++rangeCount;
        });
    QObject::connect(&bridge,&GatewayBridge::waveformCompleted,&surface,
        [&](const WaveStream::Meta& m,const QByteArray& pcm,quint64 missing,
            quint64 crc,quint64){++completeCount;completedId=m.measurementId;
                completedPcm=pcm;seenMissing=missing;seenCrc=crc;});
    QObject::connect(&bridge,&GatewayBridge::waveTransportStatus,&surface,
        [&](const WaveStream::Meta&,quint32,quint32,quint32,quint32,quint32,
            quint64 missing,quint64 crc,quint64){++statusCount;seenMissing=missing;seenCrc=crc;});
    QObject::connect(&bridge,&GatewayBridge::waveformIncomplete,&surface,
        [&](const WaveStream::Meta&,const QString&){++incompleteCount;});
    QObject::connect(&bridge,&GatewayBridge::measurementErrorReported,&surface,
        [&](const WaveStream::Meta&){++errorCount;});
    QObject::connect(&bridge,&GatewayBridge::cycleStatusReported,&surface,
        [&](const WaveStream::Meta&,quint32,quint32,quint32,quint32,quint32,
            quint32,quint32,quint32,quint32,quint32,quint32,
            quint64,quint64,quint64){++cycleStatusCount;});
    QString session;
    {
        ExperimentLog log(app,bridge,e2);sendKey(surface,Qt::Key_S);
        WaveStream::Meta base;base.bootId=77;base.measurementId=100;
        base.deviceTickUs=123456789;base.nodeAddr=0x1000;base.bsAddr=2;
        base.cycleId=7;base.acousticSlot=1;base.groupIdx=1;base.slotStatus=0;
        base.cycleAligned=1;base.expectedMask=15;base.receivedMask=2;
        base.freshMask=2;
        quint32 seq=1;
        QByteArray rangePayload;appendU16(rangePayload,2);appendFloat(rangePayload,8.0548f);
        rangePayload.append(char(1));rangePayload.append(char(2));
        auto range=uswPacket(WaveStream::Meta(base),rangePayload,seq++);
        range[3]=char(WaveStream::TypeRange);
        // Recompute after setting type.
        range=uswPacket([&]{auto m=base;m.type=WaveStream::TypeRange;return m;}(),rangePayload,1);
        bridge.ingestBytesForTest(QByteArray("debug\r\n")+range.left(17));
        bridge.ingestBytesForTest(range.mid(17));

        QByteArray expected(WaveStream::FullSampleCount*3,0);
        for(int i=0;i<expected.size();++i)expected[i]=char((i*37+11)&0xff);
        const quint16 chunks=(WaveStream::FullSampleCount+63)/64;
        for(quint16 c=0;c<chunks;++c){
            auto m=base;m.type=WaveStream::TypeWaveChunk;m.flags=WaveStream::FlagPcm24Le;
            m.chunkIndex=c;m.chunkCount=chunks;m.sampleOffset=c*64;
            m.sampleCount=qMin<int>(64,WaveStream::FullSampleCount-m.sampleOffset);
            m.totalSamples=WaveStream::FullSampleCount;
            QByteArray payload=expected.mid(m.sampleOffset*3,m.sampleCount*3);
            QByteArray packet=uswPacket(m,payload,seq++);
            if(c%7==0){bridge.ingestBytesForTest(packet.left(9));bridge.ingestBytesForTest(packet.mid(9));}
            else bridge.ingestBytesForTest(packet);
        }
        if(completeCount!=1 || completedId!=100u || completedPcm!=expected)
            qFatal("USW3 delayed waveform reassembly mismatch");

        // NEW: five concurrent incomplete IDs exceed the four-frame host bound;
        // the oldest is reported, never silently overwritten.
        for(quint32 id=200;id<205;++id){
            auto m=base;m.type=WaveStream::TypeWaveChunk;m.flags=WaveStream::FlagPcm24Le;
            m.measurementId=id;m.chunkIndex=0;m.chunkCount=chunks;m.sampleOffset=0;
            m.sampleCount=64;m.totalSamples=WaveStream::FullSampleCount;
            bridge.ingestBytesForTest(uswPacket(m,expected.left(192),seq++));
        }
        if(incompleteCount!=1)qFatal("USW2 bounded reassembly eviction not reported");

        // NEW: preserve a ranging row and mark its partial waveform incomplete
        // during logger shutdown instead of deleting the ranging observation.
        auto missingRange=base;missingRange.type=WaveStream::TypeRange;
        missingRange.measurementId=300;
        bridge.ingestBytesForTest(uswPacket(missingRange,rangePayload,seq++));
        auto partial=missingRange;partial.type=WaveStream::TypeWaveChunk;
        partial.flags=WaveStream::FlagPcm24Le;partial.chunkIndex=0;
        partial.chunkCount=chunks;partial.sampleOffset=0;partial.sampleCount=64;
        partial.totalSamples=WaveStream::FullSampleCount;
        bridge.ingestBytesForTest(uswPacket(partial,expected.left(192),seq++));

        auto status=base;status.type=WaveStream::TypeStatus;
        QByteArray statusPayload(44,0);setU32(statusPayload,0,101);setU32(statusPayload,4,1);
        QByteArray corrupt=uswPacket(status,statusPayload,seq++);corrupt[60]^=char(0x40);
        bridge.ingestBytesForTest(corrupt);
        bridge.ingestBytesForTest(uswPacket(status,statusPayload,seq++));
        auto invalid=base;invalid.type=WaveStream::TypeMeasurementError;
        invalid.measurementId=301;invalid.acousticSlot=4;invalid.groupIdx=0xff;
        invalid.bsAddr=0;invalid.slotStatus=1;invalid.errorMask=0x80;
        bridge.ingestBytesForTest(uswPacket(invalid,QByteArray(),seq++));
        auto cycle=base;cycle.type=WaveStream::TypeCycleStatus;
        cycle.cycleId=7;cycle.expectedMask=15;cycle.receivedMask=15;
        cycle.freshMask=15;cycle.cycleComplete=1;
        bridge.ingestBytesForTest(uswPacket(cycle,statusPayload,seq++));
        if(rangeCount!=2 || statusCount!=1 || errorCount!=1 || cycleStatusCount!=1
           || seenCrc<1 || seenMissing<1)
            qFatal("USW3 loss/CRC counters not traceable");
        sendRemainingSequence(surface);
    }
    session=QDir::currentPath()+"/p03_logs/"+newSession(before);
    QDir waves(session+"/waveforms");const auto files=waves.entryList({"*.pcm24le"},QDir::Files);
    if(files.size()!=1 || QFileInfo(waves.filePath(files[0])).size()!=46875)
        qFatal("USW3 saved PCM24 file missing/wrong size");
    qInfo()<<"PASS: SYNTHETIC USW3 partial/sticky parse, CRC, packet gap, delayed ID pairing, PCM save";
    qInfo().noquote()<<"SYNTHETIC_USW3_SESSION"<<session;
    return 0;
}

} // namespace

int main(int argc, char** argv)
{
    QApplication app(argc, argv);
    const QString mode = argc > 1 ? QString::fromLocal8Bit(argv[1]) : QString();
    if (mode == "standard") return StandardEventsTests::run(app);
    if (mode == "e2" || mode == "e2-exit") StandardEventsTests::writeSyntheticConfig();
    if (mode == "complete") return completeLoggerTest(app);
    if (mode == "incomplete") return incompleteLoggerTest(app);
    if (mode == "replay") return replayTest(app);
    if (mode == "e2") return e2LoggerTest(app);
    if (mode == "e2-exit") return e2ExitLoggerTest(app);
    if (mode == "wave") return waveStreamTest(app);
    qCritical("usage: p03_logger_runtime_test complete|incomplete|replay|e2|e2-exit|wave|standard (run in a fresh /tmp directory)");
    return 2;
}
