// NEW: P0-3 observation only. No algorithm calls or event labels enter the solver.
#pragma once
#include "GatewayBridge.h"
#include "E2Control.h" // NEW: explicit E2 UI commands/status only.
#include <QApplication>
#include <QDateTime>
#include <QDir>
#include <QEvent>
#include <QFile>
#include <QSaveFile> // NEW: atomic waveform files.
#include <QJsonDocument> // NEW: immutable per-session configuration snapshot.
#include <QJsonObject>
#include <QKeyEvent>
#include <QLineEdit>
#include <QComboBox>
#include <QAbstractSpinBox>
#include <QTextEdit>
#include <QPlainTextEdit>
#include <QDebug>
#include <QUuid>
#include <QStringList> // NEW
#include <QTimer> // NEW
#include <QHash> // NEW
#include <chrono>
#include <condition_variable>
#include <deque>
#include <future> // MODIFIED: acknowledge durable-to-QFile event flushes.
#include <memory> // MODIFIED
#include <mutex>
#include <thread>
#include <stdexcept>

// NEW: shared clock; timestamps describe host callback/input observation, not sampling.
struct ExperimentStamp {
    qint64 ns;
    QString wall;
};
inline ExperimentStamp experimentStamp() {
    return {std::chrono::duration_cast<std::chrono::nanoseconds>(
        std::chrono::steady_clock::now().time_since_epoch()).count(),
        QDateTime::currentDateTimeUtc().toString(Qt::ISODateWithMs)};
}

// NEW: single consumer, bounded memory, explicit fail rather than silent loss.
class CsvSink {
    // MODIFIED: operator events carry a completion acknowledged after QFile::flush().
    struct Row {
        int file;
        QStringList fields;
        std::shared_ptr<std::promise<void>> flushed;
    };
    std::mutex mutex_;
    std::condition_variable ready_;
    std::deque<Row> events_, data_;
    bool stopping_ = false;
    QString directory_;
    QList<QStringList> headers_;
    std::thread worker_; // MODIFIED: declared after state consumed by the worker.
    static QByteArray encode(const QStringList& fields) {
        QStringList escaped;
        for (QString field : fields) {
            field.replace('"', "\"\"");
            escaped << '"' + field + '"';
        }
        return (escaped.join(',') + '\n').toUtf8();
    }
    void work() {
        QFile files[8]; // MODIFIED: add raw TOF and scheduler-cycle status.
        const QStringList names{"event_log.csv", "cycle_log.csv", "position_log.csv",
                                "waveform_index.csv", "status_log.csv", "p03_events.csv",
                                "tof_raw.csv", "cycle_status.csv"};
        for (int i = 0; i < names.size(); ++i) {
            files[i].setFileName(directory_ + '/' + names[i]);
            if (!files[i].open(QIODevice::WriteOnly | QIODevice::NewOnly))
                qFatal("P0-3 cannot create %s: %s", qPrintable(files[i].fileName()),
                       qPrintable(files[i].errorString())); // MODIFIED: actionable failure
            auto bytes = encode(headers_[i]);
            if (files[i].write(bytes) != bytes.size() || !files[i].flush())
                qFatal("P0-3 header write failed for %s: %s",
                       qPrintable(files[i].fileName()), qPrintable(files[i].errorString()));
        }
        for (;;) {
            Row row;
            {
                std::unique_lock<std::mutex> lock(mutex_);
                ready_.wait_for(lock, std::chrono::milliseconds(250), [this] {
                    return stopping_ || !events_.empty() || !data_.empty();
                });
                if (events_.empty() && data_.empty()) {
                    for (auto& file : files) if (!file.flush())
                        qFatal("P0-3 flush failed for %s: %s", qPrintable(file.fileName()),
                               qPrintable(file.errorString())); // MODIFIED
                    if (stopping_) break;
                    continue;
                }
                auto& queue = events_.empty() ? data_ : events_;
                row = std::move(queue.front()); queue.pop_front();
            }
            auto bytes = encode(row.fields);
            if (files[row.file].write(bytes) != bytes.size())
                qFatal("P0-3 write failed for %s: %s",
                       qPrintable(files[row.file].fileName()),
                       qPrintable(files[row.file].errorString())); // MODIFIED
            // MODIFIED: flush every row; acknowledge an event only after flush succeeds.
            if (!files[row.file].flush())
                qFatal("P0-3 flush failed for %s: %s",
                       qPrintable(files[row.file].fileName()),
                       qPrintable(files[row.file].errorString())); // MODIFIED
            if (row.flushed) row.flushed->set_value();
        }
    }
public:
    CsvSink(QString directory, QList<QStringList> headers)
        : directory_(std::move(directory)), headers_(std::move(headers)), worker_() {
        worker_ = std::thread([this] { work(); });
    }
    ~CsvSink() {
        { std::lock_guard<std::mutex> lock(mutex_); stopping_ = true; }
        ready_.notify_one(); worker_.join();
    }
    void append(int file, QStringList fields, bool waitForFlush = false) {
        if (file < 0 || file >= headers_.size()) qFatal("P0-3 invalid CSV file index");
        if (fields.size() != headers_[file].size()) qFatal("P0-3 CSV schema mismatch");
        // MODIFIED: only seven low-rate manual events wait; acquisition rows stay async.
        auto completion = waitForFlush ? std::make_shared<std::promise<void>>() : nullptr;
        std::future<void> flushed;
        if (completion) flushed = completion->get_future();
        { std::lock_guard<std::mutex> lock(mutex_);
          if (data_.size() + events_.size() >= 100000) qFatal("P0-3 log queue overflow");
          ((file == 0 || file == 5) ? events_ : data_).push_back( // MODIFIED: E2 priority
              {file, std::move(fields), std::move(completion)}); }
        ready_.notify_one();
        if (waitForFlush) flushed.get();
    }
    QString directory() const { return directory_; } // NEW
};

// NEW: waveform disk I/O is isolated from socket parsing and the GUI thread.
class WaveformWriter {
    struct Job { QString path; QByteArray pcm; };
    CsvSink& sink_;
    std::mutex mutex_;
    std::condition_variable ready_;
    std::deque<Job> queue_;
    bool stopping_ = false;
    std::thread worker_;
    void work() {
        for (;;) {
            Job job;
            {
                std::unique_lock<std::mutex> lock(mutex_);
                ready_.wait(lock,[this]{return stopping_ || !queue_.empty();});
                if(queue_.empty()){if(stopping_)break;continue;}
                job=std::move(queue_.front());queue_.pop_front();
            }
            QSaveFile file(job.path);
            if(!file.open(QIODevice::WriteOnly)
               || file.write(job.pcm)!=job.pcm.size() || !file.commit())
                qFatal("waveform write failed for %s: %s",qPrintable(job.path),
                       qPrintable(file.errorString()));
        }
    }
public:
    explicit WaveformWriter(CsvSink& sink):sink_(sink),worker_([this]{work();}){
        if(!QDir().mkpath(sink_.directory()+"/waveforms"))
            qFatal("cannot create waveform directory");
    }
    ~WaveformWriter(){
        {std::lock_guard<std::mutex> lock(mutex_);stopping_=true;}
        ready_.notify_one();worker_.join();
    }
    bool enqueue(QString path,QByteArray pcm){
        std::lock_guard<std::mutex> lock(mutex_);
        if(queue_.size()>=8u)return false;
        queue_.push_back({std::move(path),std::move(pcm)});
        ready_.notify_one();return true;
    }
};

// NEW: EventLogger accepts only operator keys. CycleLogger has no event-label input.
class EventLogger {
    CsvSink& sink_;
    QString session_, run_;
    quint64 id_ = 0;
    int next_ = 0; // MODIFIED: next accepted key in the fixed P0-3 sequence.
public:
    EventLogger(CsvSink& sink, QString session) : sink_(sink), session_(session) {}
    QString run() const { return run_; }
    bool key(int key, const ExperimentStamp& t) {
        const QList<int> keys{Qt::Key_S, Qt::Key_L, Qt::Key_1, Qt::Key_2,
                              Qt::Key_3, Qt::Key_4, Qt::Key_E};
        int i = keys.indexOf(key); if (i < 0) return false;
        const QStringList codes{"100","110","201","202","211","212","900"};
        const QStringList names{"RUN_START","LOS_START","BS1_BLOCK_ON","BS1_BLOCK_OFF",
                                "BS2_BLOCK_ON","BS2_BLOCK_OFF","RUN_END"};
        if (i == 0) {
            if (!run_.isEmpty()) { qWarning("P0-3 run already active"); return true; }
            run_ = QUuid::createUuid().toString(QUuid::WithoutBraces);
        }
        if (run_.isEmpty()) { qWarning("P0-3 press s before markers"); return true; }
        // MODIFIED: reject accidental/repeated stage keys instead of recording bad truth.
        if (i != next_) {
            qWarning().noquote() << "P0-3 unexpected marker" << names[i]
                                 << "; expected" << names[next_];
            return true;
        }
        sink_.append(0, {session_, run_, QString("E%1").arg(++id_,4,10,QChar('0')),
            codes[i], names[i], i==2 || i==3 ? "BS1" : i==4 || i==5 ? "BS2" : "",
            QString::number(t.ns), t.wall, ""}, true);
        qInfo().noquote() << "P0-3 marker flushed:" << names[i] << t.wall;
        if (i == 6) { run_.clear(); next_ = 0; }
        else ++next_;
        return true;
    }
};

class CycleLogger {
    CsvSink& sink_;
    QString session_;
    quint64 cycle_ = 0;
public:
    static QStringList header() {
        return QString("session_id,run_id,cycle_id,timestamp_monotonic_ns,timestamp_wall_iso8601,anchor_logical_id,anchor_physical_id,raw_valid,fresh,timeout,stale,tof_ms,range_m,sound_speed_m_s,mad_ms,jump_rate,innovation_m,risk_mad,risk_jump,risk_innovation,health_range,health_state,reason_bit,reject_mask,fusion_weight,used_anchor_mask,solver_used,position_x_m,position_y_m,node_addr,reported_valid_mask,timestamp_source,device_boot_id,measurement_id,device_tick_us,acoustic_slot,waveform_available").split(',');
    }
    CycleLogger(CsvSink& sink, QString session) : sink_(sink), session_(session) {}
    void tof(QString run, quint16 node, quint16 bs, float tof, quint8 idx,
             quint8 mask, ExperimentStamp t) {
        if (run.isEmpty()) return;
        QStringList row; for (int i=0;i<header().size();++i) row << "";
        row[0]=session_; row[1]=run; row[2]=QString::number(++cycle_);
        row[3]=QString::number(t.ns); row[4]=t.wall;
        if (idx != 0xff) row[5]=QString::number(idx); // existing group index, no BS renumbering
        row[6]=QString::number(bs); row[7]="1"; // parsed communication report, NOT solver validity
        row[11]=QString::number(double(tof),'g',9);
        row[29]=QString::number(node); row[30]=QString::number(mask);
        row[31]="host_callback";
        sink_.append(1, row);
    }
    // NEW: device identity fields do not enter the solver.  Availability is
    // false at range arrival; waveform_index.csv records a later completion.
    void tofV2(QString run,const WaveStream::Meta& m,float tof,ExperimentStamp t){
        if(run.isEmpty())return;
        QStringList row;for(int i=0;i<header().size();++i)row<<"";
        row[0]=session_;row[1]=run;row[2]=QString::number(m.cycleId);
        row[3]=QString::number(t.ns);row[4]=t.wall;
        if(m.groupIdx!=0xff)row[5]=QString::number(m.groupIdx);
        row[6]=QString::number(m.bsAddr);row[7]="1";
        row[11]=QString::number(double(tof),'g',9);
        row[29]=QString::number(m.nodeAddr);row[30]=QString::number(m.freshMask);
        row[31]="host_callback";row[32]=QString::number(m.bootId);
        row[33]=QString::number(m.measurementId);row[34]=QString::number(m.deviceTickUs);
        row[35]=QString::number(m.acousticSlot);row[36]="false";
        sink_.append(1,row);
        sink_.append(6,{session_,run,QString::number(t.ns),t.wall,
            QString::number(m.bootId),QString::number(m.measurementId),
            QString::number(m.cycleId),QString::number(m.nodeAddr),
            QString::number(m.bsAddr),QString::number(m.groupIdx),
            QString::number(m.acousticSlot),QString::number(m.deviceTickUs),
            "BRAM_COMPLETE_ISR",QString::number(m.slotStatus),
            QString::number(double(tof),'g',9),"true",
            QString::number(m.cycleAligned),QString::number(m.expectedMask),
            QString::number(m.receivedMask),QString::number(m.freshMask),
            QString::number(m.timeoutMask),QString::number(m.errorMask),
            QString::number(m.staleMask),QString::number(m.neverSeenMask),
            QString::number(m.cycleComplete),"host_receive_callback"});
    }
    void errorV3(QString run,const WaveStream::Meta& m,ExperimentStamp t){
        if(run.isEmpty())return;
        sink_.append(6,{session_,run,QString::number(t.ns),t.wall,
            QString::number(m.bootId),QString::number(m.measurementId),
            QString::number(m.cycleId),QString::number(m.nodeAddr),
            QString::number(m.bsAddr),QString::number(m.groupIdx),
            QString::number(m.acousticSlot),QString::number(m.deviceTickUs),
            "BRAM_COMPLETE_ISR",QString::number(m.slotStatus),"","false",
            QString::number(m.cycleAligned),QString::number(m.expectedMask),
            QString::number(m.receivedMask),QString::number(m.freshMask),
            QString::number(m.timeoutMask),QString::number(m.errorMask),
            QString::number(m.staleMask),QString::number(m.neverSeenMask),
            QString::number(m.cycleComplete),"host_receive_callback"});
    }
};

// MODIFIED: observer-only wiring plus an isolated, operator-driven E2 state machine.
class ExperimentLog : public QObject {
    QString session_ = QUuid::createUuid().toString(QUuid::WithoutBraces);
    CsvSink sink_;
    WaveformWriter waveformWriter_; // NEW: destroyed/drained before sink_.
    GatewayBridge& bridge_; // NEW
    EventLogger events_;
    CycleLogger cycles_;
    E2Control& e2Control_; // NEW
    StandardEventLog standardEvents_{session_};
    QString nextOperationId() const { return QString("E2E%1").arg(e2EventId_+1,5,10,QChar('0')); }
    bool standardResult(bool ok, const QString& error) {
        if (!ok) {
            e2Control_.publishNotice("标准events/rounds写出失败，操作未记录：" + error, true);
            qWarning().noquote() << "E2 standard export:" << error;
        }
        return ok;
    }
    QTimer e2Timer_; // NEW: reminder only; never changes experiment state.
    QString e2Run_, e2BlockedAnchor_;
    quint64 e2EventId_ = 0;
    qint64 e2StartNs_ = 0, e2PhaseStartNs_ = 0;
    qint64 e2DurationNs_ = 120LL * 1000 * 1000 * 1000; // NEW: production default.
    int e2Round_ = 0; // 0=R1, 1=R2, 2=R3
    int e2Stage_ = 0; // baseline, first block, recovery, second block, final recovery
    bool e2Active_ = false, e2Completed_ = false;
    bool e2DueNotified_ = false, e2RoundReady_ = false;
    QHash<QString,QString> measurementRuns_; // NEW: delayed wave -> original run.
    quint64 waveformQueueOverflow_=0; // NEW
    QString eventUncertainty_="UNKNOWN"; // NEW: copied from frozen config if supplied.
    qint64 last_ = 0;
    ExperimentStamp stamp() {
        auto t=experimentStamp();
        if (t.ns < last_) qFatal("P0-3 non-monotonic clock");
        last_=t.ns; return t;
    }
    static QString directory(const QString& session) {
        QString path=QDir::currentPath()+"/p03_logs/"+session;
        if (!QDir().mkpath(path)) qFatal("P0-3 cannot create session directory");
        qInfo().noquote()<<"P0-3 output:"<<path; return path;
    }
    QString activeRun() const { // NEW: E2 and P0-3 are mutually exclusive.
        return e2Active_ ? e2Run_ : events_.run();
    }
    void writeConfigSnapshot() { // NEW: never invent unknown physical parameters.
        QJsonObject input;
        QFile source(QDir::currentPath()+"/siteb_config_input.json");
        if (source.open(QIODevice::ReadOnly)) {
            const auto parsed=QJsonDocument::fromJson(source.readAll());
            if (parsed.isObject()) input=parsed.object();
            else qWarning("Site B config input is not a JSON object; UNKNOWN retained");
        }
        const QStringList required{"site_id","firmware_version","firmware_sha256",
            "anchor_mapping","anchor_coordinates_m","anchor_acoustic_center_height_m",
            "node_measurement_height_m","sound_speed_m_s","tof_delay_compensation",
            "measurement_period_s"};
        for(const auto& key:required) if(!input.contains(key)) input[key]="UNKNOWN";
        input["session_id"]=session_; input["protocol_version"]="USW3";
        input["device_tick_semantics"]="BRAM_COMPLETE_ISR_NOT_WAVEFORM_FIRST_SAMPLE";
        input["host_receive_time_semantics"]="GUI_CALLBACK_TIME_NOT_DEVICE_SAMPLE_TIME";
        input["operator_event_semantics"]="CONFIRMATION_AFTER_PHYSICAL_ACTION";
        if(!input.contains("operator_event_uncertainty_s"))
            input["operator_event_uncertainty_s"]="UNKNOWN";
        const auto uncertainty=input.value("operator_event_uncertainty_s");
        if(uncertainty.isDouble()) eventUncertainty_=QString::number(uncertainty.toDouble(),'g',9);
        else if(uncertainty.isString()&&!uncertainty.toString().isEmpty())
            eventUncertainty_=uncertainty.toString();
        input["waveform_enabled_default"]=false;
        QSaveFile out(sink_.directory()+"/config_snapshot.json");
        const QByteArray bytes=QJsonDocument(input).toJson(QJsonDocument::Indented);
        if(!out.open(QIODevice::WriteOnly)||out.write(bytes)!=bytes.size()||!out.commit())
            qFatal("Site B config snapshot write failed: %s",qPrintable(out.errorString()));
    }
    static QString measurementKey(const WaveStream::Meta& m){
        return QString("%1:%2:%3:%4").arg(m.bootId).arg(m.measurementId)
            .arg(m.bsAddr).arg(m.acousticSlot);
    }
    QString roundName() const { return QString("R%1").arg(e2Round_+1); }
    QString plannedAnchor(int order) const { // NEW: fixed prompts, not algorithm input.
        static const char* plans[3][2] = {{"BS1","BS2"},{"BS2","BS1"},{"BS1","BS2"}};
        return plans[e2Round_][order];
    }
    QString expectedAnchor() const {
        if (e2Stage_ == 0) return plannedAnchor(0);
        if (e2Stage_ == 2) return plannedAnchor(1);
        return e2BlockedAnchor_.isEmpty() ? "—" : e2BlockedAnchor_;
    }
    QString phasePrompt() const { // NEW: display guidance never generates events.
        if (!e2Active_) return e2Completed_
            ? "本次E2采集已结束；新测量请重启程序以创建独立session"
            : "点击“开始E2采集”；E2激活后数字键1/2/0生效";
        switch (e2Stage_) {
        case 0: return QString("基线；满120秒后选择事件类型，确认%1物理事件已发生并按%2（ON）")
                    .arg(plannedAnchor(0), plannedAnchor(0)=="BS1" ? "1" : "2");
        case 1:
        case 3: return QString("%1 %2进行中；满120秒后确认该物理事件已结束并按0（OFF）")
                    .arg(e2BlockedAnchor_,e2Control_.eventType());
        case 2: return QString("恢复段；满120秒后选择事件类型，确认%1物理事件已发生并按%2（ON）")
                    .arg(plannedAnchor(1), plannedAnchor(1)=="BS1" ? "1" : "2");
        default: return "最终恢复段；满120秒后人工确认下一轮或结束";
        }
    }
    void publishE2(const ExperimentStamp& t) { // NEW
        const double elapsed = e2Active_ && e2PhaseStartNs_ > 0
            ? double(t.ns-e2PhaseStartNs_)/1e9 : 0.0;
        const QString state = e2Active_
            ? (e2BlockedAnchor_.isEmpty() ? "无活动事件" : e2BlockedAnchor_+" "+e2Control_.eventType())
            : (e2Completed_ ? "已结束" : "未开始");
        e2Control_.publishStatus(e2Active_ ? roundName() : "—", state,
            e2Active_ ? expectedAnchor() : "—", phasePrompt(), elapsed,
            e2Active_, e2DueNotified_, e2Active_ && e2RoundReady_ && e2Round_<2,
            !e2Active_ && !e2Completed_);
    }
    void appendE2(const QString& name, const QString& target, const ExperimentStamp& t) {
        // NEW: elapsed_s is from acquisition start, never frame-count-derived.
        const double elapsed=e2StartNs_>0 ? double(t.ns-e2StartNs_)/1e9 : 0.0;
        sink_.append(5,{session_,roundName(),
            QString("E2E%1").arg(++e2EventId_,5,10,QChar('0')),
            QString::number(t.ns),t.wall,name,target,QString::number(elapsed,'f',6),
            "true","operator_confirmation_after_physical_action",eventUncertainty_},true);
        qInfo().noquote()<<"E2 event queued:" <<name<<target<<t.wall;
    }
    void resetE2Phase(const ExperimentStamp& t) { // NEW: valid operations only.
        e2PhaseStartNs_=t.ns; e2DueNotified_=false; e2RoundReady_=false;
    }
    void startE2() { // NEW: explicit UI start only.
        if (e2Active_) { e2Control_.publishNotice("E2采集已经开始",true); return; }
        if (e2Completed_) { e2Control_.publishNotice("本session已完成E2；请重启程序开始新测量",true); return; }
        if (!events_.run().isEmpty()) {
            e2Control_.publishNotice("P0-3 run仍在进行，请先按e结束后再启动E2",true); return;
        }
        auto t=stamp();
        QString error;
        if (!standardEvents_.begin(t.wall,error)) {
            e2Control_.publishNotice("E2启动拒绝：" + error + "；普通P0-3采集仍可使用",true);
            qWarning().noquote() << "E2 start refused:" << error;
            return;
        }
        e2Active_=true; e2Round_=0; e2Stage_=0; e2BlockedAnchor_.clear();
        e2Run_=QUuid::createUuid().toString(QUuid::WithoutBraces);
        e2StartNs_=t.ns; resetE2Phase(t);
        appendE2("ACQUISITION_START","",t); appendE2("ROUND_START","",t);
        e2Timer_.start(); publishE2(t);
    }
    bool handleE2Action(int key,const ExperimentStamp& t) { // NEW
        if (!e2Active_ || (key!=Qt::Key_0 && key!=Qt::Key_1 && key!=Qt::Key_2)) return false;
        if (key==Qt::Key_0) {
            if (e2BlockedAnchor_.isEmpty()) {
                e2Control_.publishNotice("当前无活动事件；按0不记录事件且不重置计时",true);
                return true;
            }
            const QString target=e2BlockedAnchor_;
            QString error;
            if (!standardResult(standardEvents_.closeEvent(t.wall,nextOperationId(),error),error)) return true;
            appendE2("BLOCK_OFF",target,t); e2BlockedAnchor_.clear(); ++e2Stage_;
            e2Control_.lockEventType(false);
            resetE2Phase(t); publishE2(t); return true;
        }
        const QString target=key==Qt::Key_1 ? "BS1" : "BS2";
        if (!e2BlockedAnchor_.isEmpty()) {
            e2Control_.publishNotice(e2BlockedAnchor_==target
                ? target+"已有活动事件；重复按键不记录且不重置计时"
                : e2BlockedAnchor_+"事件仍进行中；请先确认结束并按0，禁止直接切换",true);
            return true;
        }
        if (e2Stage_==4) {
            e2Control_.publishNotice("本轮事件序列已完成；请等待提示后确认下一轮或结束",true);
            return true;
        }
        const QString expected=expectedAnchor();
        if (target!=expected) {
            e2Control_.publishNotice(QString("当前计划目标为%1；%2按键未记录").arg(expected,target),true);
            return true;
        }
        QString error;
        if (!standardResult(standardEvents_.openEvent(e2Control_.eventType(),target,t.wall,
                                                     nextOperationId(),error),error)) return true;
        e2BlockedAnchor_=target; appendE2("BLOCK_ON",target,t); ++e2Stage_;
        e2Control_.lockEventType(true);
        resetE2Phase(t); publishE2(t); return true;
    }
    void nextE2Round() { // NEW: no implicit BLOCK_ON/OFF.
        if (!e2Active_) { e2Control_.publishNotice("E2采集未开始",true); return; }
        if (!e2RoundReady_) { e2Control_.publishNotice("最终恢复段尚未满120秒，不能确认下一轮",true); return; }
        if (e2Round_>=2) { e2Control_.publishNotice("R3已完成，请人工点击“结束E2采集”",true); return; }
        auto t=stamp();
        QString error;
        if (!standardResult(standardEvents_.finishRound(t.wall,error,true),error)) return;
        appendE2("ROUND_END","",t);
        ++e2Round_; e2Stage_=0; e2BlockedAnchor_.clear(); resetE2Phase(t);
        appendE2("ROUND_START","",t); publishE2(t);
    }
    void endE2(bool applicationExit=false) { // NEW
        if (!e2Active_) return;
        auto t=stamp();
        QString error;
        if (!standardResult(standardEvents_.finishRound(t.wall,error),error)) {
            if (!applicationExit) return;
            // 退出时仍保留原操作审计；标准快照保留上次成功值并明确告警。
            qCritical().noquote() << "E2 exit: rounds.csv end not saved:" << error;
        }
        appendE2(e2RoundReady_ ? "ROUND_END" : "ROUND_END_INCOMPLETE","",t);
        appendE2(applicationExit ? "ACQUISITION_END_ON_EXIT" : "ACQUISITION_END","",t);
        e2Timer_.stop(); e2Active_=false; e2Completed_=true; e2Run_.clear();
        e2BlockedAnchor_.clear(); e2DueNotified_=false; e2RoundReady_=false;
        publishE2(t);
    }
    void onE2Tick() { // NEW: one reminder per phase; collection continues.
        if (!e2Active_) return;
        auto t=stamp();
        if (t.ns-e2PhaseStartNs_>=e2DurationNs_ && !e2DueNotified_) {
            e2DueNotified_=true; if (e2Stage_==4) e2RoundReady_=true;
            const double seconds=double(e2DurationNs_)/1e9;
            e2Control_.publishNotice(QString("%1 阶段已满%2秒；继续采集，等待人工操作")
                .arg(roundName()).arg(seconds,0,'f',seconds<1.0?1:0),false);
        }
        publishE2(t);
    }
protected:
    bool eventFilter(QObject* object, QEvent* event) override {
        if (event->type()!=QEvent::KeyPress) return false;
        auto* key=static_cast<QKeyEvent*>(event);
        // MODIFIED: edited fields, modifiers and auto-repeat never create P0-3/E2 events.
        if (key->isAutoRepeat() || key->modifiers()!=Qt::NoModifier) return false;
        // 下拉框弹出视图及编辑器的子控件也必须隔离数字键，避免选择类型时产生事件。
        for (QWidget* focus=QApplication::focusWidget(); focus; focus=focus->parentWidget()) {
            if (qobject_cast<QLineEdit*>(focus) || qobject_cast<QComboBox*>(focus)
                || qobject_cast<QAbstractSpinBox*>(focus) || qobject_cast<QTextEdit*>(focus)
                || qobject_cast<QPlainTextEdit*>(focus)) return false;
        }
        Q_UNUSED(object);
        if (e2Active_) {
            if (handleE2Action(key->key(),stamp())) return true;
            const QList<int> p03Keys{Qt::Key_S,Qt::Key_L,Qt::Key_3,Qt::Key_4,Qt::Key_E};
            if (p03Keys.contains(key->key())) {
                e2Control_.publishNotice("E2模式进行中；P0-3快捷键已暂时隔离",true);
                return true;
            }
        }
        return events_.key(key->key(), stamp());
    }
public:
    ExperimentLog(QApplication& app, GatewayBridge& bridge, E2Control& e2Control,
                  qint64 e2DurationMs=120000)
        : sink_(directory(session_), {
            QString("session_id,run_id,event_id,event_code,event_name,target_anchor,timestamp_monotonic_ns,timestamp_wall_iso8601,operator_note").split(','),
            CycleLogger::header(),
            QString("session_id,run_id,timestamp_monotonic_ns,timestamp_wall_iso8601,node_addr,position_x_m,position_y_m,position_z_m,timestamp_source").split(','),
            QString("session_id,run_id,waveform_frame_id,anchor_id,timestamp_monotonic_ns,timestamp_wall_iso8601,sample_rate_hz,sample_count,waveform_file,valid,device_boot_id,measurement_id,device_tick_us,acoustic_slot,timestamp_source,device_capture_drop,device_tx_drop,transport_packet_missing,crc_failures,host_rx_overflow,host_disk_queue_overflow,incomplete,detail").split(','),
            QString("session_id,run_id,timestamp_monotonic_ns,timestamp_wall_iso8601,data_source,node_addr,anchor_physical_id,value,detail").split(','),
            QString("session_id,round_id,event_id,t_mono_ns,t_wall_iso,event,target_anchor,elapsed_s,operator_confirmed,event_time_semantics,event_uncertainty_s").split(','),
            QString("session_id,run_id,host_rx_monotonic_ns,host_rx_wall_iso8601,boot_id,measurement_id,cycle_id,node_addr,bs_addr,group_idx,raw_acoustic_slot,device_tick_us,device_tick_semantics,slot_status,tof_ms,range_valid,cycle_aligned,expected_mask,received_mask,fresh_mask,timeout_mask,error_mask,stale_mask,never_seen_mask,cycle_complete,timestamp_source").split(','),
            QString("session_id,run_id,host_rx_monotonic_ns,host_rx_wall_iso8601,boot_id,cycle_id,node_addr,expected_mask,received_mask,fresh_mask,timeout_mask,error_mask,stale_mask,never_seen_mask,cycle_complete,cycle_aligned,measurement_count,captured_count,measurement_drop_count,capture_drop_count,tx_drop_count,invalid_slot_count,duplicate_count,out_of_order_count,forward_queue_drop_count,priority_queue_drop_count,wave_queue_drop_count,transport_packet_missing,crc_failures,host_rx_overflow").split(',')}),
          waveformWriter_(sink_),bridge_(bridge),events_(sink_,session_), cycles_(sink_,session_), e2Control_(e2Control) {
        if (session_.isEmpty()) qFatal("P0-3 empty session");
        writeConfigSnapshot(); // NEW: atomic, one snapshot per unique session.
        e2DurationNs_=qMax<qint64>(1,e2DurationMs)*1000*1000;
        e2Timer_.setInterval(100);
        connect(&e2Timer_,&QTimer::timeout,this,[this]{onE2Tick();});
        connect(&e2Control_,&E2Control::startRequested,this,[this]{startE2();});
        connect(&e2Control_,&E2Control::endRequested,this,[this]{endE2(false);});
        connect(&e2Control_,&E2Control::nextRoundRequested,this,[this]{nextE2Round();});
        connect(&e2Control_,&E2Control::actionRequested,this,[this](int key){
            if (!e2Active_) { e2Control_.publishNotice("请先点击“开始E2采集”",true); return; }
            handleE2Action(key,stamp());
        });
        stamp(); stamp(); publishE2(stamp());
        qInfo("P0-3/E2 schema: shared host monotonic clock; graceful exit drains queues.");
        qInfo("E2: click Start, then keys 1/2/0 only while E2 is active; 120-second expiry is reminder-only.");
        qInfo("Site B: USW3 device fresh/timeout/stale masks are logged only; Health and positioning decisions are unchanged.");
        app.installEventFilter(this);
        connect(&bridge,&GatewayBridge::rawTofReported,this,[this](quint16 n,quint16 b,float t,quint8 i,quint8 m){cycles_.tof(activeRun(),n,b,t,i,m,stamp());});
        connect(&bridge,&GatewayBridge::rawTofV2Reported,this,
            [this](const WaveStream::Meta& m,float tof){
                auto t=stamp();const QString run=activeRun();
                cycles_.tofV2(run,m,tof,t);
                if(!run.isEmpty()){
                    measurementRuns_.insert(measurementKey(m),run);
                    if(measurementRuns_.size()>4096)
                        measurementRuns_.erase(measurementRuns_.begin());
                }
            });
        connect(&bridge,&GatewayBridge::measurementErrorReported,this,
            [this](const WaveStream::Meta& m){cycles_.errorV3(activeRun(),m,stamp());});
        connect(&bridge,&GatewayBridge::cycleStatusReported,this,
            [this](const WaveStream::Meta& m,quint32 measurements,quint32 captured,
                   quint32 measurementDrops,quint32 captureDrops,quint32 txDrops,
                   quint32 invalidSlots,quint32 duplicates,quint32 outOfOrder,
                   quint32 forwardDrops,quint32 priorityDrops,quint32 waveDrops,
                   quint64 missing,quint64 crc,quint64 rxOverflow){
                auto t=stamp();const QString run=activeRun();if(run.isEmpty())return;
                sink_.append(7,{session_,run,QString::number(t.ns),t.wall,
                    QString::number(m.bootId),QString::number(m.cycleId),
                    QString::number(m.nodeAddr),QString::number(m.expectedMask),
                    QString::number(m.receivedMask),QString::number(m.freshMask),
                    QString::number(m.timeoutMask),QString::number(m.errorMask),
                    QString::number(m.staleMask),QString::number(m.neverSeenMask),
                    QString::number(m.cycleComplete),QString::number(m.cycleAligned),
                    QString::number(measurements),QString::number(captured),
                    QString::number(measurementDrops),QString::number(captureDrops),
                    QString::number(txDrops),QString::number(invalidSlots),
                    QString::number(duplicates),QString::number(outOfOrder),
                    QString::number(forwardDrops),QString::number(priorityDrops),
                    QString::number(waveDrops),
                    QString::number(missing),QString::number(crc),
                    QString::number(rxOverflow)});
            });
        connect(&bridge,&GatewayBridge::waveformCompleted,this,
            [this](const WaveStream::Meta& m,const QByteArray& pcm,quint64 missing,
                   quint64 crc,quint64 rxOverflow){
                auto t=stamp();const QString key=measurementKey(m);
                const QString run=measurementRuns_.take(key);if(run.isEmpty())return;
                const QString base=QString("%1_%2_bs%3_slot%4.pcm24le")
                    .arg(m.bootId).arg(m.measurementId).arg(m.bsAddr).arg(m.acousticSlot);
                QStringList row{session_,run,key,QString::number(m.bsAddr),
                    QString::number(t.ns),t.wall,QString::number(WaveStream::SampleRateHz),
                    QString::number(m.totalSamples),"waveforms/"+base,"1",
                    QString::number(m.bootId),QString::number(m.measurementId),
                    QString::number(m.deviceTickUs),QString::number(m.acousticSlot),
                    "host_complete_callback",QString::number(m.deviceCaptureDrop),
                    QString::number(m.deviceTxDrop),QString::number(missing),
                    QString::number(crc),QString::number(rxOverflow),
                    QString::number(waveformQueueOverflow_),"0",""};
                if(!waveformWriter_.enqueue(sink_.directory()+"/waveforms/"+base,pcm)){
                    ++waveformQueueOverflow_;row[8]="";row[9]="0";
                    row[20]=QString::number(waveformQueueOverflow_);row[21]="1";
                    row[22]="host_disk_queue_overflow";sink_.append(3,row);
                }else sink_.append(3,row); // NEW: preserve callback timestamp order.
            });
        connect(&bridge,&GatewayBridge::waveformIncomplete,this,
            [this](const WaveStream::Meta& m,const QString& reason){
                auto t=stamp();const QString run=measurementRuns_.take(measurementKey(m));
                if(run.isEmpty())return;
                sink_.append(3,{session_,run,measurementKey(m),QString::number(m.bsAddr),
                    QString::number(t.ns),t.wall,QString::number(WaveStream::SampleRateHz),
                    QString::number(m.totalSamples),"","0",QString::number(m.bootId),
                    QString::number(m.measurementId),QString::number(m.deviceTickUs),
                    QString::number(m.acousticSlot),"host_incomplete_callback",
                    QString::number(m.deviceCaptureDrop),QString::number(m.deviceTxDrop),
                    "","","",QString::number(waveformQueueOverflow_),"1",reason});
            });
        connect(&bridge,&GatewayBridge::waveTransportStatus,this,
            [this](const WaveStream::Meta& m,quint32 measurements,quint32 captured,
                   quint32 measurementDrops,quint32 captureDrops,quint32 txDrops,
                   quint64 missing,quint64 crc,quint64 rxOverflow){
                auto t=stamp();const QString run=activeRun();if(run.isEmpty())return;
                const QString detail=QString("boot=%1 measurements=%2 captured=%3 measurement_drop=%4 capture_drop=%5 tx_drop=%6 transport_missing=%7 crc_fail=%8 host_rx_overflow=%9 host_disk_queue_overflow=%10")
                    .arg(m.bootId).arg(measurements).arg(captured).arg(measurementDrops)
                    .arg(captureDrops).arg(txDrops).arg(missing).arg(crc)
                    .arg(rxOverflow).arg(waveformQueueOverflow_);
                sink_.append(4,{session_,run,QString::number(t.ns),t.wall,
                    "wave_transport",QString::number(m.nodeAddr),"","",detail});
            });
        connect(&bridge,&GatewayBridge::positionReported,this,[this](quint16 n,float x,float y,float z){
            auto t=stamp(); const QString run=activeRun(); if(run.isEmpty())return;
            sink_.append(2,{session_,run,QString::number(t.ns),t.wall,QString::number(n),QString::number(double(x),'g',9),QString::number(double(y),'g',9),QString::number(double(z),'g',9),"host_callback"});
        });
        connect(&bridge,&GatewayBridge::rangingReported,this,[this](quint16 n,const QVector<BsSpeedEntry>& speeds){
            auto t=stamp(); const QString run=activeRun(); if(run.isEmpty())return;
            for(const auto& s:speeds) sink_.append(4,{session_,run,QString::number(t.ns),t.wall,"sound_speed",QString::number(n),QString::number(s.bs_addr),QString::number(double(s.speed),'g',9),"gateway_report"});
        });
        connect(&bridge,&GatewayBridge::logMessage,this,[this](const QString& message){
            auto t=stamp(); const QString run=activeRun(); if(run.isEmpty())return;
            sink_.append(4,{session_,run,QString::number(t.ns),t.wall,"gateway_log","","","",message});
        });
    }
    ~ExperimentLog() override {
        bridge_.finalizeWaveStream("logger_shutdown"); // NEW: persist partial waves.
        if(e2Active_) endE2(true);
    }
};
