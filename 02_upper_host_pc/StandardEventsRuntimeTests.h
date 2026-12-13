// 仅合成测试：实际 Qt 控件、标准 CSV、配置拒绝及文件保护；不代表实测不确定度。
#pragma once
#include "MainWindow.h"
#include <QAbstractItemView>
#include <QComboBox>
#include <QJsonArray>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTemporaryDir>
#include <QTest>

namespace StandardEventsTests {
inline void require(bool ok, const char* message) { if (!ok) qFatal("STANDARD TEST: %s", message); }
inline QJsonObject fixture() {
    return {{"anchor_addresses",QJsonObject{{"BS1","0x1234"},{"BS2","0xabcd"}}},
            {"time_uncert_ms",12.5},
            {"notes",QString::fromUtf8("SYNTHETIC ONLY 非实测,含\"引号\"\n第二行")}};
}
inline void writeBytes(const QString& path, const QByteArray& bytes, bool fresh = true) {
    require(QDir::currentPath().startsWith("/tmp/"),"test outputs must be under /tmp");
    QFile file(path);
    require(file.open(QIODevice::WriteOnly | (fresh ? QIODevice::NewOnly : QIODevice::Truncate)),"create test file");
    require(file.write(bytes)==bytes.size(),"write test file");
}
inline void writeSyntheticConfig() {
    writeBytes(QDir::currentPath()+"/events_config.json",QJsonDocument(fixture()).toJson());
}
inline QByteArray bytes(const QString& path) {
    QFile file(path); require(file.open(QIODevice::ReadOnly),"read CSV"); return file.readAll();
}
inline QList<QStringList> csv(const QString& path, int width) {
    const QString text = QString::fromUtf8(bytes(path));
    QList<QStringList> rows; QStringList row; QString field; bool quoted=false;
    for (qsizetype i=0; i<text.size(); ++i) {
        const QChar c=text[i];
        if (c=='"') {
            if (quoted && i+1<text.size() && text[i+1]=='"') { field+='"'; ++i; }
            else quoted=!quoted;
        } else if (!quoted && (c==',' || c=='\n')) {
            row<<field; field.clear();
            if (c=='\n') { require(row.size()==width,"CSV exact width"); rows<<row; row.clear(); }
        } else field+=c;
    }
    require(!quoted && row.isEmpty() && field.isEmpty(),"CSV quoting/newline");
    return rows;
}
inline QString sessionPath() {
    const QDir logs(QDir::currentPath()+"/p03_logs");
    const auto names=logs.entryList(QDir::Dirs|QDir::NoDotAndDotDot);
    require(names.size()==1,"one session per case"); return logs.filePath(names[0]);
}
inline void key(QWidget* target, int keyCode) { QTest::keyClick(target,Qt::Key(keyCode)); }
inline QPushButton* button(MainWindow& window, const char* name) {
    auto* result=window.findChild<QPushButton*>(name); require(result,"button exists"); return result;
}
inline void click(MainWindow& window, const char* name) {
    auto* b=button(window,name); require(b->isEnabled(),"button enabled");
    QTest::mouseClick(b,Qt::LeftButton); QApplication::processEvents();
}
inline void choose(MainWindow& window, int index) {
    auto* combo=window.findChild<QComboBox*>("e2EventType");
    require(combo && combo->isEnabled(),"type combo enabled");
    QTest::mouseClick(combo,Qt::LeftButton); QApplication::processEvents();
    auto* view=combo->view();
    require(view->isVisible(),"real dropdown popup visible");
    // offscreen 平台无系统鼠标抓取；在已打开的真实列表内用键盘选择，仍走控件事件链。
    QTest::keyClick(view,Qt::Key_Home);
    for (int i=0; i<index; ++i) QTest::keyClick(view,Qt::Key_Down);
    QTest::keyClick(view,Qt::Key_Return);
    QApplication::processEvents();
    require(combo->currentIndex()==index,"real dropdown selection");
    require(window.e2Control().eventType()==StandardEventLog::eventTypes()[index],"UI type wired to E2");
}
inline void verifyStandard(const QString& path, int count, int roundCount, bool openLast) {
    auto rows=csv(path+"/events.csv",11);
    require(rows.takeFirst().join(',')=="event_id,session_id,round_id,event_type,target_bs_idx,target_bs_addr,start_ts_pc_us,end_ts_pc_us,confirm_source,time_uncert_ms,notes","exact events header");
    require(rows.size()==count,"interval count, no duplicate ON/OFF rows");
    auto rounds=csv(path+"/rounds.csv",4);
    require(rounds.takeFirst().join(',')=="session_id,round_id,start_ts_pc_us,end_ts_pc_us","exact rounds header");
    require(rounds.size()==roundCount,"round count");
    QSet<QString> ids;
    for (int i=0; i<rows.size(); ++i) {
        const auto& row=rows[i];
        require(row[0] == QString::number(i + 1) && !ids.contains(row[0]),"positive integer unique interval id"); ids.insert(row[0]);
        require(row[1]==QFileInfo(path).fileName(),"session identity");
        require(StandardEventLog::eventTypes().contains(row[3]),"event enum");
        require(row[4]=="1" || row[4]=="2","one-based event index");
        require(row[5]==(row[4]=="1" ? "0x1234" : "0xabcd"),"explicit addresses, not idx+1");
        require(row[6].toLongLong()>0 && row[6].toLongLong()%1000==0,"UTC integer us, 1ms resolution");
        const bool expectedOpen=openLast && i==rows.size()-1;
        require(row[7].isEmpty()==expectedOpen,"OFF vs unfinished event");
        if (!expectedOpen) require(row[7].toLongLong()>=row[6].toLongLong() && row[7].toLongLong()%1000==0,"valid end timestamp");
        require(row[8]=="MANUAL_BTN" && row[9]=="12.5","standard confirmation source and explicit uncertainty");
        require(row[10].startsWith(fixture()["notes"].toString()+"\n"),"Chinese/comma/quote/newline round trip");
        require(row[10].contains("pc_resolution_ms=1;on_action_id=E2E"),"resolution and original ON id");
        require(row[10].contains("off_action_id=E2E")==!expectedOpen,"original OFF id only after OFF");
        const int round=row[2].mid(1).toInt()-1;
        require(round>=0 && round<rounds.size(),"event round identity");
        require(row[6].toLongLong()>=rounds[round][2].toLongLong(),"event begins within round");
        if (!expectedOpen) require(row[7].toLongLong()<=rounds[round][3].toLongLong(),"event end within round");
    }
    for (int i=0; i<rounds.size(); ++i) {
        require(rounds[i][0]==QFileInfo(path).fileName() && rounds[i][1]==QString("R%1").arg(i+1),"round identities");
        require(rounds[i][3].toLongLong()>=rounds[i][2].toLongLong(),"observed round end");
        if (i) require(rounds[i-1][3]==rounds[i][2],"same button timestamp across round transition");
    }
    // 原审计的真实墙钟及操作ID与标准快照逐项配对，不能重新采样或补造OFF。
    const auto audit=csv(path+"/p03_events.csv",QString::fromUtf8(bytes(path+"/p03_events.csv")).section('\n',0,0).count(',')+1);
    for (const auto& row:rows) {
        int on=0,off=0;
        for (int i=1; i<audit.size(); ++i) {
            const auto& a=audit[i];
            const QString us=QString::number(QDateTime::fromString(a[4],Qt::ISODateWithMs).toMSecsSinceEpoch()*1000);
            if (row[10].contains("on_action_id="+a[2])) { require(a[5]=="BLOCK_ON" && row[6]==us,"original ON time"); ++on; }
            if (row[10].contains("off_action_id="+a[2])) { require(a[5]=="BLOCK_OFF" && row[7]==us,"original OFF time"); ++off; }
        }
        require(on==1 && off==(row[7].isEmpty()?0:1),"audit id pairing");
    }
    for (const auto& round:rounds) {
        int start=0,end=0;
        for (int i=1; i<audit.size(); ++i) {
            const auto& a=audit[i]; if(a[1]!=round[1]) continue;
            const QString us=QString::number(QDateTime::fromString(a[4],Qt::ISODateWithMs).toMSecsSinceEpoch()*1000);
            if(a[5]=="ROUND_START") { require(round[2]==us,"round actual START time"); ++start; }
            if(a[5].startsWith("ROUND_END")) { require(round[3]==us,"round actual END time"); ++end; }
        }
        require(start==1 && end==1,"round audit pairing");
    }
}
inline void uiCase(QApplication& app, bool exitOpen, bool explicitOpenEnd=false) {
    writeSyntheticConfig();
    {
        MainWindow window;
        ExperimentLog log(app,window.experimentBridge(),window.e2Control(),50);
        window.show(); window.activateWindow(); app.processEvents();
        click(window,"e2Start");
        const QString path=sessionPath();
        auto* combo=window.findChild<QComboBox*>("e2EventType");
        const QByteArray initial=bytes(path+"/events.csv");
        combo->setFocus(); app.processEvents(); key(combo,Qt::Key_1);
        auto* edit=window.findChild<QLineEdit*>(); edit->setFocus(); app.processEvents(); key(edit,Qt::Key_1);
        auto* text=window.findChild<QPlainTextEdit*>(); text->setFocus(); app.processEvents(); key(text,Qt::Key_1);
        require(bytes(path+"/events.csv")==initial,"editing/combo focus never triggers shortcut");
        click(window,"e2Bs2"); click(window,"e2Off");
        require(bytes(path+"/events.csv")==initial,"wrong target and OFF without ON rejected");
        require(!window.e2Control().setEventType("INVALID"),"invalid type rejected");
        const int total=exitOpen || explicitOpenEnd ? 1 : 6;
        for(int i=0; i<total; ++i) {
            choose(window,i%5);
            const char* target=(i==0 || i==3 || i==4)?"e2Bs1":"e2Bs2";
            click(window,target);
            const auto openRows=csv(path+"/events.csv",11);
            require(openRows.last()[3]==StandardEventLog::eventTypes()[i%5] && openRows.last()[7].isEmpty(),"ON stores selected type and blank end immediately");
            const QByteArray opened=bytes(path+"/events.csv");
            require(!combo->isEnabled(),"ON freezes actual selector");
            require(!window.e2Control().setEventType("POWER_OFF"),"locked type setter rejects");
            click(window,target); click(window,QString(target)=="e2Bs1"?"e2Bs2":"e2Bs1");
            require(bytes(path+"/events.csv")==opened,"duplicate/reverse actions preserve snapshot");
            if (exitOpen || explicitOpenEnd) {
                if(explicitOpenEnd) click(window,"e2End");
                break;
            }
            click(window,"e2Off");
            const auto closedRows=csv(path+"/events.csv",11);
            require(closedRows.last()[0]==openRows.last()[0] && !closedRows.last()[7].isEmpty(),"OFF updates same event id");
            require(combo->isEnabled(),"OFF unlocks selector");
            const QByteArray closed=bytes(path+"/events.csv"); click(window,"e2Off");
            require(bytes(path+"/events.csv")==closed,"duplicate OFF does not rewrite");
            if (i==1 || i==3) { QTest::qWait(160); click(window,"e2Next"); }
        }
        if (!exitOpen && !explicitOpenEnd) { QTest::qWait(160); click(window,"e2End"); }
        require(window.grab().save(QDir::currentPath()+"/qt-controls.png"),"Qt widget screenshot");
    }
    verifyStandard(sessionPath(),exitOpen||explicitOpenEnd?1:6,exitOpen||explicitOpenEnd?1:3,exitOpen||explicitOpenEnd);
}
inline void rejectedConfig(QApplication& app, const QByteArray& config, bool missing=false) {
    if (!missing) writeBytes(QDir::currentPath()+"/events_config.json",config);
    QString notice;
    {
        GatewayBridge bridge; E2Control control; QWidget surface;
        surface.show(); surface.setFocus(); app.processEvents();
        QObject::connect(&control,&E2Control::noticeRaised,&surface,[&](const QString& text,bool error){if(error)notice=text;});
        ExperimentLog log(app,bridge,control);
        control.requestStart();
        require(notice.startsWith("E2启动拒绝："),"invalid config visibly refuses E2");
        const QString path=sessionPath();
        require(!QFileInfo::exists(path+"/events.csv") && !QFileInfo::exists(path+"/rounds.csv"),"no fake standard data on invalid config");
        key(&surface,Qt::Key_S);
        bridge.rawTofReported(0x0102,0x1234,8.0f,0,1);
        for (int k:{Qt::Key_L,Qt::Key_1,Qt::Key_2,Qt::Key_3,Qt::Key_4,Qt::Key_E}) key(&surface,k);
    }
    require(csv(sessionPath()+"/event_log.csv",9).size()==8,"ordinary P03 still records complete seven-key sequence");
    require(bytes(sessionPath()+"/p03_events.csv").count('\n')==1,"invalid E2 emits no audit operations");
}
inline void writerGuards() {
    writeSyntheticConfig();
    const QString session=QUuid::createUuid().toString(QUuid::WithoutBraces);
    const QString path=QDir::currentPath()+"/p03_logs/"+session;
    require(QDir().mkpath(path),"writer test directory");
    const QString time="2026-12-09T12:34:56.789Z";
    QString error;
    for(const QString& name:{QString("events.csv"),QString("rounds.csv")}) {
        writeBytes(path+'/'+name,"SENTINEL\n");
        StandardEventLog writer(session);
        require(!writer.begin(time,error),"initial overwrite refused");
        require(bytes(path+'/'+name)=="SENTINEL\n","existing bytes preserved");
        require(QFile::remove(path+'/'+name),"remove owned sentinel");
    }
    StandardEventLog unsafe("../escape"); require(!unsafe.begin(time,error),"no arbitrary output path");
    StandardEventLog writer(session);
    require(!writer.begin("invalid",error),"invalid UTC refused");
    require(writer.begin(time,error),"valid begin");
    require(!writer.begin(time,error),"cannot reinitialize own files");
    require(!writer.openEvent("INVALID","BS1",time,"E2E1",error),"bad event enum");
    require(!writer.openEvent("OCCLUSION","BS255",time,"E2E1",error),"unconfigured target");
    require(writer.openEvent("OCCLUSION","BS1",time,"E2E1",error),"valid ON");
    require(!writer.openEvent("STOP_TX","BS2",time,"E2E2",error),"duplicate ON");
    const QByteArray opened=bytes(path+"/events.csv");
    require(!writer.closeEvent("2026-12-09T12:34:55.789Z","E2E2",error),"UTC clock regression rejected");
    require(bytes(path+"/events.csv")==opened,"clock error preserves open interval");
    require(writer.closeEvent(time,"E2E2",error),"same-ms OFF allowed, resolution not fabricated");
    require(!writer.closeEvent(time,"E2E3",error),"duplicate OFF");
    require(writer.finishRound(time,error),"round end");
    require(!writer.openEvent("OCCLUSION","BS1",time,"E2E4",error),"ON after round end");
}
inline int run(QApplication& app) {
    require(QDir::currentPath().startsWith("/tmp/"),"run tests in /tmp");
    const QString root=QDir::currentPath();
    auto enter=[&](const QString& name) {
        const QString path=root+'/'+name;
        require(!QFileInfo::exists(path) && QDir().mkpath(path),"fresh test case directory");
        require(QDir::setCurrent(path),"enter case");
    };
    enter("ui-all-types"); uiCase(app,false);
    enter("ui-exit-open"); uiCase(app,true);
    enter("ui-end-open"); uiCase(app,false,true);
    enter("missing-config"); rejectedConfig(app,{},true);
    QList<QByteArray> bad{"{", "[]", "{\"time_uncert_ms\":NaN}"};
    auto add=[&](QJsonObject obj){bad<<QJsonDocument(obj).toJson();};
    auto obj=fixture(); obj.remove("time_uncert_ms"); add(obj);
    for (const QJsonValue& value:QList<QJsonValue>{-1,1e12+1,"12.5",true,QJsonValue()}) { obj=fixture(); obj["time_uncert_ms"]=value; add(obj); }
    for (const QJsonValue& value:QList<QJsonValue>{42,QString(QChar(0)),QString(QChar(0xd800))}) { obj=fixture(); obj["notes"]=value; add(obj); }
    for (const QString& invalid:QStringList{"BS0","BS256","BS01","other"}) {
        obj=fixture(); auto anchors=obj["anchor_addresses"].toObject(); anchors[invalid]="0x5555"; obj["anchor_addresses"]=anchors; add(obj);
    }
    for (const QJsonValue& value:QList<QJsonValue>{"0x0000","0x10000","0x1234",23,"junk"}) {
        obj=fixture(); auto anchors=obj["anchor_addresses"].toObject(); anchors["BS2"]=value; obj["anchor_addresses"]=anchors; add(obj);
    }
    obj=fixture(); obj["anchor_addresses"]=QJsonObject{{"BS1","0x1234"}}; add(obj);
    obj=fixture(); obj["anchor_addresses"]="BS1"; add(obj);
    obj=fixture(); obj["unexpected"]=1; add(obj);
    for(int i=0;i<bad.size();++i) { enter(QString("invalid-%1").arg(i)); rejectedConfig(app,bad[i]); }
    enter("writer-guards"); writerGuards();
    enter("zero-uncertainty"); obj=fixture(); obj["time_uncert_ms"]=0;
    writeBytes(QDir::currentPath()+"/events_config.json",QJsonDocument(obj).toJson());
    { GatewayBridge bridge; E2Control control; ExperimentLog log(app,bridge,control); control.requestStart(); control.requestAction(Qt::Key_1); control.requestEnd(); }
    require(csv(sessionPath()+"/events.csv",11).last()[9]=="0","explicit zero uncertainty accepted");
    require(QDir::setCurrent(root),"restore test directory");
    qInfo().noquote()<<"PASS STANDARD: real Qt mouse dropdown/buttons, all 5 types, exact CSV, rounds, open exit/end, audit time/ID pairing, config rejection, file/clock guards"<<root;
    return 0;
}
} // namespace StandardEventsTests
