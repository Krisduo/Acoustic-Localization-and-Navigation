// NEW: UI-neutral E2 command/status channel. It never touches ranging algorithms.
#pragma once

#include <QObject>
#include <QString>
#include "../../StandardEventLog.h"

class E2Control : public QObject {
    Q_OBJECT
    QString eventType_ = "OCCLUSION";
    bool eventTypeLocked_ = false;
public:
    QString eventType() const { return eventType_; }
    bool eventTypeLocked() const { return eventTypeLocked_; }
    // ON后冻结类型；OFF只能结束原事件，不能重新解释既有物理确认。
    bool setEventType(const QString& type) {
        if (eventTypeLocked_ || !StandardEventLog::eventTypes().contains(type)) {
            publishNotice("事件类型无效或已锁定；请先确认当前事件OFF", true);
            return false;
        }
        eventType_ = type;
        emit eventTypeChanged(eventType_, eventTypeLocked_);
        return true;
    }
    void lockEventType(bool locked) {
        eventTypeLocked_ = locked;
        emit eventTypeChanged(eventType_, eventTypeLocked_);
    }
    explicit E2Control(QObject* parent = nullptr) : QObject(parent) {}

    // NEW: called only by explicit UI actions.
    void requestStart() { emit startRequested(); }
    void requestEnd() { emit endRequested(); }
    void requestNextRound() { emit nextRoundRequested(); }
    void requestAction(int key) { emit actionRequested(key); }

    // NEW: controller-to-UI updates; no event is inferred from these displays.
    void publishStatus(const QString& round, const QString& state,
                       const QString& target, const QString& phase,
                       double elapsedSeconds, bool active, bool attention,
                       bool canAdvance, bool canStart) {
        emit statusChanged(round, state, target, phase, elapsedSeconds,
                           active, attention, canAdvance, canStart);
    }
    void publishNotice(const QString& message, bool error = false) {
        emit noticeRaised(message, error);
    }

signals:
    void eventTypeChanged(const QString& type, bool locked);
    void startRequested();
    void endRequested();
    void nextRoundRequested();
    void actionRequested(int key);
    void statusChanged(const QString& round, const QString& state,
                       const QString& target, const QString& phase,
                       double elapsedSeconds, bool active, bool attention,
                       bool canAdvance, bool canStart);
    void noticeRaised(const QString& message, bool error);
};
