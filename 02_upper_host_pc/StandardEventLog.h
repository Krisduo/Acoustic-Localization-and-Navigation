// 标准人工事件区间及轮次快照：仅记录 PC 确认，不控制设备，不推断物理动作。
#pragma once
#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QHash>
#include <QJsonDocument>
#include <QJsonObject>
#include <QRegularExpression>
#include <QSaveFile>
#include <QSet>
#include <QStringList>
#include <QUuid>
#include <cmath>
#include <limits>

class StandardEventLog {
    using Rows = QList<QStringList>;
    QString session_, directory_, notes_, uncertainty_;
    QHash<QString, QString> addresses_;
    Rows events_, rounds_;
    bool started_ = false;
    int open_ = -1;
    qint64 lastUs_ = 0;

    static bool fail(QString& error, const QString& text) { error = text; return false; }
    static bool validText(const QString& text) {
        for (qsizetype i = 0; i < text.size(); ++i) {
            const QChar c = text[i];
            if (c.isHighSurrogate()) {
                if (++i >= text.size() || !text[i].isLowSurrogate()) return false;
            } else if (c.isLowSurrogate() || (c.category() == QChar::Other_Control
                       && c != '\n' && c != '\r' && c != '\t')) return false;
        }
        return true;
    }
    bool loadConfig(QString& error) {
        QFile file(QDir::currentPath() + "/events_config.json");
        if (!file.open(QIODevice::ReadOnly))
            return fail(error, "无法读取当前运行目录 events_config.json：" + file.errorString());
        if (file.size() > 65536) return fail(error, "events_config.json 超过64KiB");
        QJsonParseError parse;
        const auto doc = QJsonDocument::fromJson(file.readAll(), &parse);
        if (parse.error != QJsonParseError::NoError || !doc.isObject())
            return fail(error, "events_config.json 必须是有效 JSON 对象：" + parse.errorString());
        const auto obj = doc.object();
        for (auto it = obj.begin(); it != obj.end(); ++it)
            if (it.key() != "anchor_addresses" && it.key() != "time_uncert_ms" && it.key() != "notes")
                return fail(error, "events_config.json 未知字段：" + it.key());
        if (!obj.value("anchor_addresses").isObject())
            return fail(error, "anchor_addresses 必须显式配置 BS1/BS2 地址");
        const auto anchors = obj.value("anchor_addresses").toObject();
        QHash<QString, QString> addresses;
        QSet<uint> used;
        const QRegularExpression indexPattern("^BS([1-9][0-9]{0,2})$");
        const QRegularExpression addressPattern("^0[xX][0-9a-fA-F]{1,4}$");
        for (auto it = anchors.begin(); it != anchors.end(); ++it) {
            const auto match = indexPattern.match(it.key());
            if (!match.hasMatch() || match.captured(1).toInt() > 255)
                return fail(error, "基站索引必须为 BS1..BS255：" + it.key());
            const QString value = it.value().toString();
            if (!it.value().isString() || !addressPattern.match(value).hasMatch())
                return fail(error, "基站地址必须是非零16位十六进制字符串：" + it.key());
            const uint address = value.mid(2).toUInt(nullptr, 16);
            if (!address || used.contains(address)) return fail(error, "基站地址不得为零或重复");
            used.insert(address);
            addresses.insert(it.key(), QString("0x%1").arg(address, 4, 16, QChar('0')));
        }
        if (!addresses.contains("BS1") || !addresses.contains("BS2"))
            return fail(error, "anchor_addresses 缺少 BS1 或 BS2");
        const auto uncertainty = obj.value("time_uncert_ms");
        if (!uncertainty.isDouble() || !std::isfinite(uncertainty.toDouble()) || uncertainty.toDouble() < 0 || uncertainty.toDouble() > 1e12)
            return fail(error, "time_uncert_ms 必须显式指定0至1e12的有限数值（毫秒）");
        if (obj.contains("notes") && (!obj.value("notes").isString() || !validText(obj.value("notes").toString())))
            return fail(error, "notes 必须是有效文本，不得含非法控制字符");
        addresses_ = addresses;
        uncertainty_ = QString::number(uncertainty.toDouble(), 'g', 17);
        notes_ = obj.value("notes").toString();
        return true;
    }
    bool timestamp(const QString& wall, qint64& us, QString& error) const {
        // 复用原按钮 UTC 墙钟；只做整数单位转换，分辨率仍为1ms，不是设备校准时间。
        const auto time = QDateTime::fromString(wall, Qt::ISODateWithMs);
        const qint64 ms = time.toMSecsSinceEpoch();
        if (!time.isValid() || !wall.endsWith('Z') || ms <= 0
            || ms > std::numeric_limits<qint64>::max() / 1000)
            return fail(error, "无效 PC UTC 时间；拒绝记录标准事件");
        us = ms * 1000;
        if (us < lastUs_) return fail(error, "PC UTC 时钟回退；拒绝记录倒序区间，请检查系统时钟");
        return true;
    }
    static QByteArray encode(const QStringList& fields) {
        QStringList out;
        for (QString field : fields) { field.replace('"', "\"\""); out << '"' + field + '"'; }
        return (out.join(',') + '\n').toUtf8();
    }
    bool snapshot(const QString& name, const QString& header, const Rows& rows, QString& error) const {
        QSaveFile file(directory_ + '/' + name);
        // 不允许退化成直接写：读者只看到完整快照，历史/外部路径不进入此 API。
        file.setDirectWriteFallback(false);
        if (!file.open(QIODevice::WriteOnly)) return fail(error, name + "：" + file.errorString());
        const QByteArray first = (header + '\n').toUtf8();
        if (file.write(first) != first.size()) return fail(error, name + "：" + file.errorString());
        for (const auto& row : rows) {
            const QByteArray bytes = encode(row);
            if (file.write(bytes) != bytes.size()) return fail(error, name + "：" + file.errorString());
        }
        if (!file.commit()) return fail(error, name + "：" + file.errorString());
        return true;
    }
    bool saveEvents(const Rows& rows, QString& error) const {
        return snapshot("events.csv", "event_id,session_id,round_id,event_type,target_bs_idx,target_bs_addr,start_ts_pc_us,end_ts_pc_us,confirm_source,time_uncert_ms,notes", rows, error);
    }
    bool saveRounds(const Rows& rows, QString& error) const {
        return snapshot("rounds.csv", "session_id,round_id,start_ts_pc_us,end_ts_pc_us", rows, error);
    }
public:
    explicit StandardEventLog(const QString& session) : session_(session),
        directory_(QDir::currentPath() + "/p03_logs/" + session) {}
    static QStringList eventTypes() {
        return {"OCCLUSION", "STOP_TX", "POWER_OFF", "COMM_DROP", "NODE_REBOOT"};
    }
    bool begin(const QString& wall, QString& error) {
        if (started_) return fail(error, "本session标准事件已初始化，禁止覆盖");
        if (QUuid(session_).isNull() || QUuid(session_).toString(QUuid::WithoutBraces) != session_
            || !QDir(directory_).exists() || QFileInfo(directory_).isSymLink())
            return fail(error, "标准事件必须写入本程序创建的 UUID session 目录");
        qint64 us;
        if (!loadConfig(error) || !timestamp(wall, us, error)) return false;
        const QStringList names{"events.csv", "rounds.csv"};
        for (const auto& name : names) {
            const QFileInfo info(directory_ + '/' + name);
            if (info.exists() || info.isSymLink()) return fail(error, name + " 已存在；拒绝初始覆盖");
        }
        QStringList owned;
        for (const auto& name : names) {
            QFile reserve(directory_ + '/' + name);
            if (!reserve.open(QIODevice::WriteOnly | QIODevice::NewOnly)) {
                for (const auto& path : owned) QFile::remove(path);
                return fail(error, name + " 无法独占创建：" + reserve.errorString());
            }
            owned << reserve.fileName();
        }
        Rows rounds{{session_, "R1", QString::number(us), ""}};
        if (!saveEvents({}, error) || !saveRounds(rounds, error)) {
            for (const auto& path : owned) QFile::remove(path);
            return false;
        }
        rounds_ = rounds; started_ = true; lastUs_ = us;
        return true;
    }
    bool openEvent(const QString& type, const QString& anchor, const QString& wall,
                   const QString& operationId, QString& error) {
        if (!started_ || open_ >= 0 || rounds_.last()[3] != "" || !eventTypes().contains(type)
            || !addresses_.contains(anchor) || (anchor != "BS1" && anchor != "BS2"))
            return fail(error, "非法或重复事件 ON；未记录");
        qint64 us;
        if (!timestamp(wall, us, error)) return false;
        Rows rows = events_;
        const QString note = notes_ + (notes_.isEmpty() ? "" : "\n")
            + "pc_clock=UTC;pc_resolution_ms=1;on_action_id=" + operationId;
        rows.append({QString::number(events_.size()+1), session_,
            rounds_.last()[1], type, anchor.mid(2), addresses_[anchor], QString::number(us), "",
            "MANUAL_BTN", uncertainty_, note + ";confirmation_semantics=operator_confirmation_after_physical_action"});
        if (!saveEvents(rows, error)) return false;
        events_ = rows; open_ = int(rows.size()-1); lastUs_ = us;
        return true;
    }
    bool closeEvent(const QString& wall, const QString& operationId, QString& error) {
        if (!started_ || open_ < 0 || rounds_.last()[3] != "") return fail(error, "无开放事件可确认 OFF");
        qint64 us;
        if (!timestamp(wall, us, error)) return false;
        Rows rows = events_;
        rows[open_][7] = QString::number(us);
        rows[open_][10] += ";off_action_id=" + operationId;
        if (!saveEvents(rows, error)) return false;
        events_ = rows; open_ = -1; lastUs_ = us;
        return true;
    }
    bool finishRound(const QString& wall, QString& error, bool next = false) {
        if (!started_ || rounds_.isEmpty() || rounds_.last()[3] != ""
            || (next && (open_ >= 0 || rounds_.size() >= 3))) return fail(error, "非法轮次确认");
        qint64 us;
        if (!timestamp(wall, us, error)) return false;
        Rows rows = rounds_;
        rows.last()[3] = QString::number(us);
        if (next) rows.append({session_, QString("R%1").arg(rows.size()+1), QString::number(us), ""});
        if (!saveRounds(rows, error)) return false;
        // 结束/退出只关闭观测轮次，不补写物理事件 OFF。
        rounds_ = rows; lastUs_ = us;
        return true;
    }
};
