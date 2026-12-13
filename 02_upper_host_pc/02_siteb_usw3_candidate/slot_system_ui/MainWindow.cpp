/*
 * MainWindow.cpp
 */

#include "MainWindow.h"
#include "MapView.h"
#include "GatewayBridge.h"
#include "BsConfigDialog.h"
#include "E2Control.h" // NEW

#include <QApplication>
#include <QHBoxLayout>
#include <QVBoxLayout>
#include <QGroupBox>
#include <QLabel>
#include <QLineEdit>
#include <QPushButton>
#include <QPlainTextEdit>
#include <QTableWidget>
#include <QHeaderView>
#include <QSplitter>
#include <QStatusBar>
#include <QMenuBar>
#include <QMenu>
#include <QAction>
#include <QCheckBox>
#include <QScrollBar>
#include <QIntValidator>
#include <QDateTime>
#include <QMessageBox>
#include <QFileDialog>
#include <QFile>
#include <QTextStream>
#include <QDir>
#include <QComboBox>
#include <QSignalBlocker>

// ── 构造 ─────────────────────────────────────────────────────────

MainWindow::MainWindow(QWidget* parent)
    : QMainWindow(parent),
    bridge_(new GatewayBridge(this)),
    e2_control_(new E2Control(this)) // NEW
{
    setWindowTitle("LoRa 网关监控上位机");
    resize(1440, 900);
    buildUi();
    applyStyleSheet();

    // 默认基站配置
    bs_config_ = {
                  BsEntry{0x0001, 0, 0,  0.f,  0.f, 0.f, false},
                  BsEntry{0x0002, 0, 1, 10.f,  0.f, 0.f, false},
                  BsEntry{0x0003, 0, 2, 10.f, 10.f, 0.f, false},
                  BsEntry{0x0004, 0, 3,  0.f, 10.f, 0.f, false},
                  };
    for (const auto& bs : bs_config_) {
        bridge_->preConfigBaseStation(bs.addr, bs.acoustic_slot,
                                      bs.x, bs.y, bs.z);
        map_view_->updateBaseStation(bs);
        updateBsTable(bs);
    }

    connect(bridge_, &GatewayBridge::connectionStateChanged,
            this, &MainWindow::onConnectionStateChanged);
    connect(bridge_, &GatewayBridge::nodeUpdated,
            this, &MainWindow::onNodeUpdated);
    connect(bridge_, &GatewayBridge::nodeOffline,
            this, &MainWindow::onNodeOffline);
    connect(bridge_, &GatewayBridge::baseStationUpdated,
            this, &MainWindow::onBaseStationUpdated);
    connect(bridge_, &GatewayBridge::baseStationOffline,
            this, &MainWindow::onBaseStationOffline);
    connect(bridge_, &GatewayBridge::logMessage,
            this, &MainWindow::onLogMessage);
    connect(bridge_, &GatewayBridge::rawFrameReceived,
            this, &MainWindow::onRawFrame);
    connect(bridge_, &GatewayBridge::positionReported,
            this, &MainWindow::onPositionReported);
    connect(bridge_, &GatewayBridge::rangingReported,
            this, &MainWindow::onRangingReported);
    connect(bridge_, &GatewayBridge::rawTofReported,
            this, &MainWindow::onRawTofReported);
    // NEW: display versioned ranging through the unchanged UI slot.
    connect(bridge_, &GatewayBridge::rawTofV2Reported, this,
            [this](const WaveStream::Meta& m, float tof) {
                onRawTofReported(m.nodeAddr, m.bsAddr, tof,
                                 m.groupIdx, m.freshMask);
            });
    connect(map_view_, &MapView::nodeClicked,
            this, &MainWindow::onNodeClicked);
}

MainWindow::~MainWindow() {}

// ── UI 构建 ───────────────────────────────────────────────────────

void MainWindow::buildUi()
{
    // ── 菜单栏 ────────────────────────────────────────────────
    auto* fileMenu = menuBar()->addMenu("文件");
    auto* viewMenu = menuBar()->addMenu("视图");
    auto* helpMenu = menuBar()->addMenu("帮助");

    auto* actBsCfg = new QAction("基站配置...", this);
    actBsCfg->setShortcut(QKeySequence("Ctrl+B"));
    connect(actBsCfg, &QAction::triggered, this, &MainWindow::onBsConfigClicked);
    fileMenu->addAction(actBsCfg);
    fileMenu->addSeparator();

    auto* actSaveData = new QAction("保存数据...", this);
    actSaveData->setShortcut(QKeySequence("Ctrl+S"));
    connect(actSaveData, &QAction::triggered, this, &MainWindow::onSaveDataClicked);
    fileMenu->addAction(actSaveData);
    fileMenu->addSeparator();

    fileMenu->addAction("退出", qApp, &QApplication::quit);

    auto* actFit   = new QAction("自适应视图", this);
    auto* actClear = new QAction("清除轨迹",   this);
    connect(actFit,   &QAction::triggered, this, &MainWindow::onFitViewClicked);
    connect(actClear, &QAction::triggered, this, &MainWindow::onClearTrailClicked);
    viewMenu->addAction(actFit);
    viewMenu->addAction(actClear);

    helpMenu->addAction("关于", this, [this]() {
        QMessageBox::about(this, "关于",
                           "LoRa 网关监控上位机\nQt 6\n\n实时显示节点坐标与轨迹。");
    });

    // ── 连接面板 ──────────────────────────────────────────────
    auto* conn_group = new QGroupBox("连接");
    auto* conn_hl    = new QHBoxLayout(conn_group);
    conn_hl->setContentsMargins(8, 4, 8, 4);
    conn_hl->setSpacing(6);

    conn_indicator_ = new QLabel("●");
    conn_indicator_->setObjectName("connOff");
    conn_indicator_->setFixedWidth(18);

    ip_edit_ = new QLineEdit("127.101.0.1");
    ip_edit_->setFixedWidth(130);

    port_edit_ = new QLineEdit("9000");
    port_edit_->setFixedWidth(70);
    port_edit_->setValidator(new QIntValidator(1, 65535, this));

    btn_connect_    = new QPushButton("连接");
    btn_disconnect_ = new QPushButton("断开");
    btn_disconnect_->setEnabled(false);

    status_label_ = new QLabel("未连接");
    status_label_->setObjectName("statusLabel");

    conn_hl->addWidget(conn_indicator_);
    conn_hl->addWidget(new QLabel("IP:"));
    conn_hl->addWidget(ip_edit_);
    conn_hl->addWidget(new QLabel("端口:"));
    conn_hl->addWidget(port_edit_);
    conn_hl->addWidget(btn_connect_);
    conn_hl->addWidget(btn_disconnect_);
    conn_hl->addSpacing(12);
    conn_hl->addWidget(status_label_);
    conn_hl->addStretch();

    connect(btn_connect_,    &QPushButton::clicked,
            this, &MainWindow::onConnectClicked);
    connect(btn_disconnect_, &QPushButton::clicked,
            this, &MainWindow::onDisconnectClicked);

    // ── 工具面板 ──────────────────────────────────────────────
    auto* tool_group = new QGroupBox("视图控制");
    auto* tool_hl    = new QHBoxLayout(tool_group);
    tool_hl->setContentsMargins(8, 4, 8, 4);
    tool_hl->setSpacing(6);

    btn_bs_config_   = new QPushButton("⚙ 基站配置");
    btn_fit_view_    = new QPushButton("⊞ 自适应");
    btn_clear_trail_ = new QPushButton("✕ 清除轨迹");
    btn_save_data_   = new QPushButton("💾 保存数据");

    trail_len_edit_ = new QLineEdit("200");
    trail_len_edit_->setFixedWidth(55);
    trail_len_edit_->setValidator(new QIntValidator(10, 2000, this));
    connect(trail_len_edit_, &QLineEdit::editingFinished, this, [this]() {
        int v = trail_len_edit_->text().toInt();
        if (v >= 10 && v <= 2000) map_view_->setMaxTrailLength(v);
    });

    chk_raw_log_ = new QCheckBox("原始帧日志");

    tool_hl->addWidget(btn_bs_config_);
    tool_hl->addWidget(btn_fit_view_);
    tool_hl->addWidget(btn_clear_trail_);
    tool_hl->addSpacing(12);
    tool_hl->addWidget(new QLabel("轨迹长度:"));
    tool_hl->addWidget(trail_len_edit_);
    tool_hl->addSpacing(12);
    tool_hl->addWidget(chk_raw_log_);
    tool_hl->addSpacing(12);
    tool_hl->addWidget(btn_save_data_);
    tool_hl->addStretch();

    connect(btn_bs_config_,  &QPushButton::clicked,
            this, &MainWindow::onBsConfigClicked);
    connect(btn_fit_view_,   &QPushButton::clicked,
            this, &MainWindow::onFitViewClicked);
    connect(btn_clear_trail_,&QPushButton::clicked,
            this, &MainWindow::onClearTrailClicked);
    connect(btn_save_data_,  &QPushButton::clicked,
            this, &MainWindow::onSaveDataClicked);

    // ── 顶部工具条 ────────────────────────────────────────────
    auto* top_w  = new QWidget;
    auto* top_hl = new QHBoxLayout(top_w);
    top_hl->setContentsMargins(4, 4, 4, 4);
    top_hl->setSpacing(8);
    top_hl->addWidget(conn_group);
    top_hl->addWidget(tool_group);

    // NEW: explicit E2 mode avoids stealing P0-3 numeric keys outside E2 collection.
    auto* e2_group = new QGroupBox("E2 物理事件实验（仅人工确认）");
    auto* e2_vl = new QVBoxLayout(e2_group);
    e2_vl->setContentsMargins(8, 4, 8, 4);
    e2_vl->setSpacing(4);
    auto* e2_status_hl = new QHBoxLayout;
    e2_round_label_ = new QLabel("轮次: —");
    e2_state_label_ = new QLabel("状态: 未开始");
    e2_target_label_ = new QLabel("目标: —");
    e2_elapsed_label_ = new QLabel("阶段计时: 0.0 s / 120 s");
    e2_phase_label_ = new QLabel("点击“开始E2采集”；E2激活后数字键1/2/0生效");
    e2_phase_label_->setWordWrap(true);
    e2_status_hl->addWidget(e2_round_label_);
    e2_status_hl->addSpacing(12);
    e2_status_hl->addWidget(e2_state_label_);
    e2_status_hl->addSpacing(12);
    e2_status_hl->addWidget(e2_target_label_);
    e2_status_hl->addSpacing(12);
    e2_status_hl->addWidget(e2_elapsed_label_);
    e2_status_hl->addStretch();

    auto* e2_button_hl = new QHBoxLayout;
    btn_e2_start_ = new QPushButton("开始 E2 采集");
    btn_e2_end_ = new QPushButton("结束 E2 采集");
    btn_e2_next_ = new QPushButton("确认下一轮");
    btn_e2_bs1_ = new QPushButton("1：确认 BS1 事件 ON");
    btn_e2_bs2_ = new QPushButton("2：确认 BS2 事件 ON");
    btn_e2_clear_ = new QPushButton("0：确认当前事件 OFF");
    btn_e2_start_->setObjectName("e2Start");
    btn_e2_end_->setObjectName("e2End");
    btn_e2_next_->setObjectName("e2Next");
    btn_e2_bs1_->setObjectName("e2Bs1");
    btn_e2_bs2_->setObjectName("e2Bs2");
    btn_e2_clear_->setObjectName("e2Off");
    btn_e2_end_->setEnabled(false);
    btn_e2_next_->setEnabled(false);
    btn_e2_bs1_->setEnabled(false);
    btn_e2_bs2_->setEnabled(false);
    btn_e2_clear_->setEnabled(false);
    e2_button_hl->addWidget(btn_e2_start_);
    e2_button_hl->addWidget(btn_e2_end_);
    e2_button_hl->addWidget(btn_e2_next_);
    e2_button_hl->addSpacing(12);
    e2_button_hl->addWidget(btn_e2_bs1_);
    e2_button_hl->addWidget(btn_e2_bs2_);
    e2_button_hl->addWidget(btn_e2_clear_);
    e2_button_hl->addStretch();
    e2_vl->addLayout(e2_status_hl);
    e2_vl->addWidget(e2_phase_label_);
    auto* typeRow = new QHBoxLayout;
    auto* eventType = new QComboBox;
    eventType->setObjectName("e2EventType");
    const QStringList types = StandardEventLog::eventTypes();
    const QStringList labels{"遮挡", "停止发射", "断电", "通信中断", "节点重启"};
    for (int i=0; i<types.size(); ++i) eventType->addItem(labels[i]+" ("+types[i]+")",types[i]);
    typeRow->addWidget(new QLabel("ON前选择事件类型:"));
    typeRow->addWidget(eventType);
    typeRow->addWidget(new QLabel("仅确认已发生的物理操作，不发送设备命令；PC UTC 分辨率1ms"));
    typeRow->addStretch();
    e2_vl->addLayout(typeRow);
    e2_vl->addLayout(e2_button_hl);
    connect(eventType,&QComboBox::currentIndexChanged,this,[this,eventType](int index) {
        if (!e2_control_->setEventType(eventType->itemData(index).toString())) {
            const QSignalBlocker blocker(eventType);
            eventType->setCurrentIndex(eventType->findData(e2_control_->eventType()));
        }
    });
    connect(e2_control_,&E2Control::eventTypeChanged,this,[eventType](const QString& type,bool locked) {
        const QSignalBlocker blocker(eventType);
        eventType->setCurrentIndex(eventType->findData(type));
        eventType->setEnabled(!locked);
    });

    connect(btn_e2_start_, &QPushButton::clicked,
            e2_control_, &E2Control::requestStart);
    connect(btn_e2_end_, &QPushButton::clicked,
            e2_control_, &E2Control::requestEnd);
    connect(btn_e2_next_, &QPushButton::clicked,
            e2_control_, &E2Control::requestNextRound);
    connect(btn_e2_bs1_, &QPushButton::clicked, this,
            [this] { e2_control_->requestAction(Qt::Key_1); });
    connect(btn_e2_bs2_, &QPushButton::clicked, this,
            [this] { e2_control_->requestAction(Qt::Key_2); });
    connect(btn_e2_clear_, &QPushButton::clicked, this,
            [this] { e2_control_->requestAction(Qt::Key_0); });
    connect(e2_control_, &E2Control::statusChanged, this,
            [this](const QString& round, const QString& state,
                   const QString& target, const QString& phase, double elapsed,
                   bool active, bool attention, bool canAdvance, bool canStart) {
        e2_round_label_->setText("轮次: " + round);
        e2_state_label_->setText("状态: " + state);
        e2_target_label_->setText("目标: " + target);
        e2_elapsed_label_->setText(
            QString("阶段计时: %1 s / 120 s").arg(elapsed, 0, 'f', 1));
        e2_phase_label_->setText(phase);
        e2_phase_label_->setStyleSheet(attention
            ? "color:#ff5c5c;font-weight:bold;font-size:14px;"
            : "color:#7fc8f8;font-weight:bold;");
        btn_e2_start_->setEnabled(canStart);
        btn_e2_end_->setEnabled(active);
        btn_e2_next_->setEnabled(active && canAdvance);
        btn_e2_bs1_->setEnabled(active);
        btn_e2_bs2_->setEnabled(active);
        btn_e2_clear_->setEnabled(active);
    });
    connect(e2_control_, &E2Control::noticeRaised, this,
            [this](const QString& message, bool error) {
        addLog(QString(error ? "[E2警告] " : "[E2提示] ") + message);
        statusBar()->showMessage(message, 10000);
        if (!error) QApplication::beep();
    });

    // ── 地图 ──────────────────────────────────────────────────
    map_view_ = new MapView;

    // ── 节点详情面板 ──────────────────────────────────────────
    auto* detail_grp = new QGroupBox("节点详情");
    auto* detail_vl  = new QVBoxLayout(detail_grp);
    detail_vl->setContentsMargins(6, 6, 6, 6);
    detail_vl->setSpacing(4);

    detail_addr_label_ = new QLabel("点击地图上的节点查看详情");
    detail_addr_label_->setStyleSheet(
        "color:#7fc8f8; font-weight:bold; font-size:13px;");

    detail_slot_label_ = new QLabel("UWB 时隙: —");
    detail_slot_label_->setStyleSheet("color:#f0a500;");

    detail_speed_table_ = new QTableWidget(0, 3);
    detail_speed_table_->setHorizontalHeaderLabels(
        {"基站地址", "声速 (m/s)", "超声时隙"});
    detail_speed_table_->horizontalHeader()
        ->setSectionResizeMode(QHeaderView::Stretch);
    detail_speed_table_->setEditTriggers(
        QAbstractItemView::NoEditTriggers);
    detail_speed_table_->setAlternatingRowColors(true);
    detail_speed_table_->setMaximumHeight(150);

    detail_vl->addWidget(detail_addr_label_);
    detail_vl->addWidget(detail_slot_label_);
    detail_vl->addWidget(new QLabel("各基站声速与时隙："));
    detail_vl->addWidget(detail_speed_table_);

    // ── 节点表格 ──────────────────────────────────────────────
    node_table_ = new QTableWidget(0, node_table_col_count_);
    node_table_->setHorizontalHeaderLabels(
        {"地址", "设备ID", "X(m)", "Y(m)", "Z(m)", "最近更新"});
    node_table_->horizontalHeader()
        ->setSectionResizeMode(QHeaderView::Stretch);
    node_table_->setSelectionBehavior(QAbstractItemView::SelectRows);
    node_table_->setEditTriggers(QAbstractItemView::NoEditTriggers);
    node_table_->setSortingEnabled(true);
    node_table_->setAlternatingRowColors(true);

    auto* node_grp = new QGroupBox("节点列表");
    auto* node_vl  = new QVBoxLayout(node_grp);
    node_vl->setContentsMargins(4, 4, 4, 4);
    node_vl->addWidget(node_table_);

    // ── 基站表格 ──────────────────────────────────────────────
    bs_table_ = new QTableWidget(0, bs_table_col_count_);
    bs_table_->setHorizontalHeaderLabels(
        {"地址", "声学时隙", "X(m)", "Y(m)", "Z(m)", "状态"});
    bs_table_->horizontalHeader()
        ->setSectionResizeMode(QHeaderView::Stretch);
    bs_table_->setSelectionBehavior(QAbstractItemView::SelectRows);
    bs_table_->setEditTriggers(QAbstractItemView::NoEditTriggers);
    bs_table_->setAlternatingRowColors(true);

    auto* bs_grp = new QGroupBox("基站列表");
    auto* bs_vl  = new QVBoxLayout(bs_grp);
    bs_vl->setContentsMargins(4, 4, 4, 4);
    bs_vl->addWidget(bs_table_);

    // ── 日志 ──────────────────────────────────────────────────
    log_edit_ = new QPlainTextEdit;
    log_edit_->setReadOnly(true);
    log_edit_->setMaximumBlockCount(3000);
    log_edit_->setObjectName("logEdit");

    auto* log_grp    = new QGroupBox("日志");
    auto* log_vl     = new QVBoxLayout(log_grp);
    log_vl->setContentsMargins(4, 4, 4, 4);
    auto* log_btn_hl  = new QHBoxLayout;
    auto* btn_clr_log = new QPushButton("清空");
    btn_clr_log->setFixedWidth(55);
    connect(btn_clr_log, &QPushButton::clicked,
            log_edit_, &QPlainTextEdit::clear);
    log_btn_hl->addStretch();
    log_btn_hl->addWidget(btn_clr_log);
    log_vl->addLayout(log_btn_hl);
    log_vl->addWidget(log_edit_);

    // ── 右侧分割面板 ──────────────────────────────────────────
    auto* right_sp = new QSplitter(Qt::Vertical);
    right_sp->addWidget(detail_grp);
    right_sp->addWidget(node_grp);
    right_sp->addWidget(bs_grp);
    right_sp->addWidget(log_grp);
    right_sp->setSizes({210, 200, 140, 180});
    right_sp->setMinimumWidth(340);

    // ── 主分割 ────────────────────────────────────────────────
    auto* main_sp = new QSplitter(Qt::Horizontal);
    main_sp->addWidget(map_view_);
    main_sp->addWidget(right_sp);
    main_sp->setSizes({940, 400});
    main_sp->setStretchFactor(0, 3);
    main_sp->setStretchFactor(1, 1);

    // ── 中心布局 ──────────────────────────────────────────────
    auto* center    = new QWidget;
    auto* center_vl = new QVBoxLayout(center);
    center_vl->setContentsMargins(4, 4, 4, 4);
    center_vl->setSpacing(4);
    center_vl->addWidget(top_w);
    center_vl->addWidget(e2_group); // NEW
    center_vl->addWidget(main_sp, 1);
    setCentralWidget(center);

    statusBar()->showMessage("就绪");
}

// ── 样式 ─────────────────────────────────────────────────────────

void MainWindow::applyStyleSheet()
{
    setStyleSheet(
        "QMainWindow,QWidget{background:#16213e;color:#c8d6e5;"
        "font-family:'Segoe UI','Microsoft YaHei',sans-serif;font-size:13px;}"
        "QMenuBar{background:#0f3460;color:#e0e0e0;padding:2px;}"
        "QMenuBar::item:selected{background:#1a4a8a;}"
        "QMenu{background:#16213e;border:1px solid #2a4a7f;}"
        "QMenu::item:selected{background:#0f3460;}"
        "QGroupBox{border:1px solid #2a4a7f;border-radius:5px;margin-top:6px;"
        "  padding-top:4px;font-weight:bold;color:#7fc8f8;}"
        "QGroupBox::title{subcontrol-origin:margin;left:8px;padding:0 4px;}"
        "QPushButton{background:#0f3460;color:#e0e0e0;border:1px solid #2a5298;"
        "  border-radius:4px;padding:5px 14px;min-width:70px;}"
        "QPushButton:hover{background:#1a4a8a;border-color:#4a90d9;}"
        "QPushButton:pressed{background:#0a2048;}"
        "QPushButton:disabled{background:#1a1a2e;color:#555;border-color:#333;}"
        "QLineEdit,QSpinBox{background:#0f1e3d;border:1px solid #2a4a7f;"
        "  border-radius:3px;padding:3px 6px;color:#e0e0e0;}"
        "QLineEdit:focus,QSpinBox:focus{border-color:#4a90d9;}"
        "QTableWidget{background:#0f1e3d;alternate-background-color:#141e3c;"
        "  gridline-color:#1e2e5a;color:#c8d6e5;}"
        "QTableWidget::item:selected{background:#1a3a6a;}"
        "QHeaderView::section{background:#0f3460;color:#7fc8f8;"
        "  padding:4px;border:none;font-weight:bold;}"
        "QPlainTextEdit#logEdit{background:#0a0f1f;color:#88c9a0;"
        "  font-family:Consolas,monospace;font-size:11px;border:none;}"
        "QLabel#connOff{color:#e74c3c;font-size:16px;}"
        "QLabel#connOn{color:#2ecc71;font-size:16px;}"
        "QLabel#statusLabel{color:#7fc8f8;font-weight:bold;}"
        "QSplitter::handle{background:#2a4a7f;}"
        "QScrollBar:vertical{background:#0f1e3d;width:8px;}"
        "QScrollBar::handle:vertical{background:#2a4a7f;border-radius:4px;}"
        "QStatusBar{background:#0f3460;color:#7fc8f8;}"
        "QCheckBox{spacing:5px;}"
        "QCheckBox::indicator{width:14px;height:14px;border:1px solid #2a5298;"
        "  background:#0f1e3d;border-radius:3px;}"
        "QCheckBox::indicator:checked{background:#0f3460;border-color:#4a90d9;}"
        );
}

// ── 按钮槽 ───────────────────────────────────────────────────────

void MainWindow::onConnectClicked()
{
    bridge_->connectToGateway(ip_edit_->text().trimmed(),
                              static_cast<quint16>(port_edit_->text().toUInt()));
    btn_connect_->setEnabled(false);
    btn_disconnect_->setEnabled(true);
}

void MainWindow::onDisconnectClicked()
{
    bridge_->disconnectFromGateway();
    btn_connect_->setEnabled(true);
    btn_disconnect_->setEnabled(false);
}

void MainWindow::onBsConfigClicked()
{
    BsConfigDialog dlg(this);
    dlg.setConfig(bs_config_);
    if (dlg.exec() != QDialog::Accepted) return;

    QVector<BsEntry> new_config = dlg.getConfig();
    QSet<uint16_t> new_addrs;
    for (const auto& bs : std::as_const(new_config))
        new_addrs.insert(bs.addr);
    for (const auto& old_bs : std::as_const(bs_config_)) {
        if (!new_addrs.contains(old_bs.addr))
            bridge_->removePreConfigBaseStation(old_bs.addr);
    }

    bs_config_ = new_config;
    for (const auto& bs : std::as_const(bs_config_)) {
        bridge_->preConfigBaseStation(bs.addr, bs.acoustic_slot,
                                      bs.x, bs.y, bs.z);
        map_view_->updateBaseStation(bs);
    }
    bs_table_->setRowCount(0);
    for (const auto& bs : std::as_const(bs_config_))
        updateBsTable(bs);

    addLog(QString("[配置] 已更新 %1 个基站").arg(bs_config_.size()));
}

void MainWindow::onFitViewClicked()     { map_view_->fitView(); }
void MainWindow::onClearTrailClicked()  { map_view_->clearAllTrails(); }

void MainWindow::onSaveDataClicked()
{
    if (pos_history_.isEmpty() && rng_history_.isEmpty() && tof_history_.isEmpty()) {
        QMessageBox::information(this, "保存数据", "暂无数据，等待节点上报后再试。");
        return;
    }

    QString dir = QFileDialog::getExistingDirectory(
        this, "选择保存目录", QDir::homePath());
    if (dir.isEmpty()) return;

    QString ts = QDateTime::currentDateTime().toString("yyyyMMdd_HHmmss");
    int saved = 0;

    // ── 定位历史 CSV ──────────────────────────────────────────
    if (!pos_history_.isEmpty()) {
        QString path = dir + QString("/position_%1.csv").arg(ts);
        QFile f(path);
        if (f.open(QIODevice::WriteOnly | QIODevice::Text)) {
            QTextStream out(&f);
            out << "timestamp,node_addr,x_m,y_m,z_m\n";
            for (const auto& r : std::as_const(pos_history_)) {
                out << r.timestamp << ","
                    << QString("0x%1").arg(r.node_addr, 4, 16, QChar('0')) << ","
                    << QString::number(static_cast<double>(r.x), 'f', 4) << ","
                    << QString::number(static_cast<double>(r.y), 'f', 4) << ","
                    << QString::number(static_cast<double>(r.z), 'f', 4) << "\n";
            }
            f.close();
            addLog(QString("[保存] 定位数据 → %1  (%2 条)")
                       .arg(path).arg(pos_history_.size()));
            saved++;
        }
    }

    // ── 测距/声速历史 CSV ─────────────────────────────────────
    if (!rng_history_.isEmpty()) {
        QString path = dir + QString("/ranging_%1.csv").arg(ts);
        QFile f(path);
        if (f.open(QIODevice::WriteOnly | QIODevice::Text)) {
            QTextStream out(&f);
            out << "timestamp,node_addr,bs_addr,speed_m_s,acoustic_slot\n";
            for (const auto& r : std::as_const(rng_history_)) {
                out << r.timestamp << ","
                    << QString("0x%1").arg(r.node_addr, 4, 16, QChar('0')) << ","
                    << QString("0x%1").arg(r.bs_addr,   4, 16, QChar('0')) << ","
                    << QString::number(static_cast<double>(r.speed), 'f', 4) << ","
                    << (r.acoustic_slot != 0xFF
                            ? QString::number(r.acoustic_slot) : "N/A")
                    << "\n";
            }
            f.close();
            addLog(QString("[保存] 测距数据 → %1  (%2 条)")
                       .arg(path).arg(rng_history_.size()));
            saved++;
        }
    }

    // ── 原始测距（测距时间 tof）历史 CSV ──────────────────────
    if (!tof_history_.isEmpty()) {
        QString path = dir + QString("/tof_%1.csv").arg(ts);
        QFile f(path);
        if (f.open(QIODevice::WriteOnly | QIODevice::Text)) {
            QTextStream out(&f);
            out << "timestamp,node_addr,bs_addr,tof_ms,bs_group_idx,valid_mask\n";
            for (const auto& r : std::as_const(tof_history_)) {
                out << r.timestamp << ","
                    << QString("0x%1").arg(r.node_addr, 4, 16, QChar('0')) << ","
                    << QString("0x%1").arg(r.bs_addr,   4, 16, QChar('0')) << ","
                    << QString::number(static_cast<double>(r.tof_ms), 'f', 3) << ","
                    << (r.found_idx != 0xFF
                            ? QString::number(r.found_idx) : "N/A") << ","
                    << QString("0x%1").arg(r.valid_mask, 2, 16, QChar('0')) << "\n";
            }
            f.close();
            addLog(QString("[保存] 测距时间数据 → %1  (%2 条)")
                       .arg(path).arg(tof_history_.size()));
            saved++;
        }
    }

    if (saved > 0) {
        statusBar()->showMessage(
            QString("已保存 %1 个文件至 %2").arg(saved).arg(dir), 5000);
    }
}

// ── 桥接信号槽 ───────────────────────────────────────────────────

void MainWindow::onConnectionStateChanged(bool connected, const QString& info)
{
    status_label_->setText(info);
    conn_indicator_->setObjectName(connected ? "connOn" : "connOff");
    conn_indicator_->style()->unpolish(conn_indicator_);
    conn_indicator_->style()->polish(conn_indicator_);
    btn_connect_->setEnabled(!connected);
    btn_disconnect_->setEnabled(connected);
    statusBar()->showMessage(info);
}

void MainWindow::onNodeUpdated(const NodeEntry& node)
{
    map_view_->updateNode(node);
    updateNodeTable(node);

    if (selected_node_addr_ != 0 && selected_node_addr_ == node.addr)
        updateDetailPanel(node.addr);
}

// 仅在真实坐标上报时累积定位历史（避免心跳/服务组等事件重复写入）
void MainWindow::onPositionReported(uint16_t addr, float x, float y, float z)
{
    constexpr int kMaxHistory = 100000;

    PositionRecord pr;
    pr.timestamp = QDateTime::currentDateTime().toString("yyyy-MM-dd hh:mm:ss.zzz");
    pr.node_addr = addr;
    pr.x = x;  pr.y = y;  pr.z = z;
    pos_history_.append(pr);

    if (pos_history_.size() > kMaxHistory)
        pos_history_.remove(0, pos_history_.size() - kMaxHistory);
}

// 仅在网关下发声速时累积测距历史
void MainWindow::onRangingReported(uint16_t addr, const QVector<BsSpeedEntry>& speeds)
{
    constexpr int kMaxHistory = 100000;

    QString ts = QDateTime::currentDateTime().toString("yyyy-MM-dd hh:mm:ss.zzz");
    const auto& bs_map = bridge_->baseStations();
    for (const auto& se : speeds) {
        RangingRecord rr;
        rr.timestamp     = ts;
        rr.node_addr     = addr;
        rr.bs_addr       = se.bs_addr;
        rr.speed         = se.speed;
        rr.acoustic_slot = bs_map.contains(se.bs_addr)
                               ? bs_map[se.bs_addr].acoustic_slot : 0xFF;
        rng_history_.append(rr);
    }

    if (rng_history_.size() > kMaxHistory)
        rng_history_.remove(0, rng_history_.size() - kMaxHistory);
}

// 累积原始测距历史（测距时间 tof + 对应基站）
void MainWindow::onRawTofReported(uint16_t node_addr, uint16_t bs_addr,
                                  float tof_ms, uint8_t found_idx,
                                  uint8_t valid_mask)
{
    constexpr int kMaxHistory = 100000;

    RawTofRecord tr;
    tr.timestamp  = QDateTime::currentDateTime().toString("yyyy-MM-dd hh:mm:ss.zzz");
    tr.node_addr  = node_addr;
    tr.bs_addr    = bs_addr;
    tr.tof_ms     = tof_ms;
    tr.found_idx  = found_idx;
    tr.valid_mask = valid_mask;
    tof_history_.append(tr);

    if (tof_history_.size() > kMaxHistory)
        tof_history_.remove(0, tof_history_.size() - kMaxHistory);
}

void MainWindow::onNodeOffline(uint16_t addr)
{
    map_view_->removeNode(addr);
    for (int r = 0; r < node_table_->rowCount(); r++) {
        if (!node_table_->item(r, 0)) continue;
        bool ok;
        uint16_t a = static_cast<uint16_t>(
            node_table_->item(r, 0)->text().toUInt(&ok, 16));
        if (ok && a == addr) {
            for (int c = 0; c < node_table_->columnCount(); c++)
                if (node_table_->item(r, c))
                    node_table_->item(r, c)->setForeground(
                        QColor(0x80, 0x80, 0x80));
        }
    }
}

void MainWindow::onBaseStationUpdated(const BsEntry& bs)
{
    map_view_->updateBaseStation(bs);
    updateBsTable(bs);
}

void MainWindow::onBaseStationOffline(uint16_t addr)
{
    map_view_->removeBaseStation(addr);
    for (int r = 0; r < bs_table_->rowCount(); r++) {
        if (!bs_table_->item(r, 0)) continue;
        bool ok;
        uint16_t a = static_cast<uint16_t>(
            bs_table_->item(r, 0)->text().toUInt(&ok, 16));
        if (ok && a == addr) {
            auto* s = bs_table_->item(r, 5);
            if (s) {
                s->setText("离线");
                s->setForeground(QColor(0xe7, 0x4c, 0x3c));
            }
        }
    }
}

void MainWindow::onLogMessage(const QString& msg)
{
    addLog(msg);
}

void MainWindow::onNodeClicked(uint16_t addr)
{
    selected_node_addr_ = addr;
    for (int r = 0; r < node_table_->rowCount(); r++) {
        if (!node_table_->item(r, 0)) continue;
        bool ok;
        uint16_t a = static_cast<uint16_t>(
            node_table_->item(r, 0)->text().toUInt(&ok, 16));
        if (ok && a == addr) { node_table_->selectRow(r); break; }
    }
    updateDetailPanel(addr);
    statusBar()->showMessage(
        QString("选中节点 0x%1").arg(addr, 4, 16, QChar('0')));
}

void MainWindow::onRawFrame(const QByteArray& frame)
{
    if (!chk_raw_log_->isChecked()) return;
    QString hex;
    for (uchar b : frame)
        hex += QString("%1 ").arg(b, 2, 16, QChar('0'));
    addLog(QString("[RAW] %1").arg(hex.trimmed()));
}

// ── 详情面板 ─────────────────────────────────────────────────────

void MainWindow::updateDetailPanel(uint16_t addr)
{
    const auto& nodes = bridge_->nodes();
    if (!nodes.contains(addr)) return;
    const NodeEntry& node = nodes[addr];

    // 标题行
    detail_addr_label_->setText(
        QString("节点  0x%1    坐标 (%2, %3, %4)")
            .arg(addr, 4, 16, QChar('0'))
            .arg(static_cast<double>(node.x), 0, 'f', 2)
            .arg(static_cast<double>(node.y), 0, 'f', 2)
            .arg(static_cast<double>(node.z), 0, 'f', 2));

    // 时隙信息
    if (node.slot_desc.count > 0) {
        QString slots_str;
        for (int i = 0; i < node.slot_desc.count; i++) {
            int slot_no = node.slot_desc.first_slot
                          + i * node.slot_desc.step;
            if (i > 0) slots_str += ", ";
            slots_str += QString::number(slot_no);
        }
        detail_slot_label_->setText(
            QString("UWB 时隙: first=%1  step=%2  count=%3  →  [%4]")
                .arg(node.slot_desc.first_slot)
                .arg(node.slot_desc.step)
                .arg(node.slot_desc.count)
                .arg(slots_str));
    } else {
        detail_slot_label_->setText("UWB 时隙: 未分配");
    }

    // 声速表格
    detail_speed_table_->setRowCount(0);

    QMap<uint16_t, float> speed_map;
    for (const auto& se : node.bs_speeds)
        speed_map[se.bs_addr] = se.speed;

    int row_idx = 0;
    const auto& bs_map = bridge_->baseStations();
    for (uint16_t bs_addr : node.bound_bs) {
        detail_speed_table_->insertRow(row_idx);

        auto* addr_item = new QTableWidgetItem(
            QString("0x%1").arg(bs_addr, 4, 16, QChar('0')).toUpper());
        addr_item->setTextAlignment(Qt::AlignCenter);

        QString speed_str = speed_map.contains(bs_addr)
                                ? QString("%1 m/s").arg(
                                      static_cast<double>(speed_map[bs_addr]), 0, 'f', 2)
                                : "—";
        auto* speed_item = new QTableWidgetItem(speed_str);
        speed_item->setTextAlignment(Qt::AlignCenter);

        // 超声时隙：从基站表中查 acoustic_slot
        QString slot_str = "—";
        if (bs_map.contains(bs_addr)) {
            uint8_t aslot = bs_map[bs_addr].acoustic_slot;
            if (aslot != 0xFF)
                slot_str = QString::number(aslot);
        }
        auto* slot_item = new QTableWidgetItem(slot_str);
        slot_item->setTextAlignment(Qt::AlignCenter);

        // 声速颜色：320~380 m/s 为正常
        if (speed_map.contains(bs_addr)) {
            float spd = speed_map[bs_addr];
            QColor col = (spd >= 320.f && spd <= 380.f)
                             ? QColor(0x2E, 0xCC, 0x71)
                             : QColor(0xFF, 0xA5, 0x02);
            speed_item->setForeground(col);
        }

        detail_speed_table_->setItem(row_idx, 0, addr_item);
        detail_speed_table_->setItem(row_idx, 1, speed_item);
        detail_speed_table_->setItem(row_idx, 2, slot_item);
        row_idx++;
    }
}

// ── 辅助 ─────────────────────────────────────────────────────────

void MainWindow::updateNodeTable(const NodeEntry& node)
{
    // 排序开启时，setItem 会触发重排导致行索引漂移，更新期间临时关闭
    const bool sorting_was_on = node_table_->isSortingEnabled();
    node_table_->setSortingEnabled(false);

    int target_row = -1;
    for (int r = 0; r < node_table_->rowCount(); r++) {
        if (!node_table_->item(r, 0)) continue;
        bool ok;
        uint16_t a = static_cast<uint16_t>(
            node_table_->item(r, 0)->text().toUInt(&ok, 16));
        if (ok && a == node.addr) { target_row = r; break; }
    }
    if (target_row == -1) {
        target_row = node_table_->rowCount();
        node_table_->insertRow(target_row);
    }

    QColor row_col = node.online
                         ? QColor(0x2e, 0xcc, 0x71, 60)
                         : QColor(0x80, 0x80, 0x80, 40);

    auto setCell = [&](int col, const QString& text) {
        if (!node_table_->item(target_row, col))
            node_table_->setItem(target_row, col,
                                 new QTableWidgetItem(text));
        else
            node_table_->item(target_row, col)->setText(text);
        node_table_->item(target_row, col)
            ->setTextAlignment(Qt::AlignCenter);
        node_table_->item(target_row, col)->setBackground(row_col);
    };

    setCell(0, QString("0x%1").arg(node.addr, 4, 16, QChar('0')).toUpper());
    setCell(1, QString("0x%1").arg(node.device_id, 8, 16, QChar('0')));
    setCell(2, QString::number(static_cast<double>(node.x), 'f', 2));
    setCell(3, QString::number(static_cast<double>(node.y), 'f', 2));
    setCell(4, QString::number(static_cast<double>(node.z), 'f', 2));
    setCell(5, node.last_seen);

    node_table_->setSortingEnabled(sorting_was_on);
}

void MainWindow::updateBsTable(const BsEntry& bs)
{
    int target_row = -1;
    for (int r = 0; r < bs_table_->rowCount(); r++) {
        if (!bs_table_->item(r, 0)) continue;
        bool ok;
        uint16_t a = static_cast<uint16_t>(
            bs_table_->item(r, 0)->text().toUInt(&ok, 16));
        if (ok && a == bs.addr) { target_row = r; break; }
    }
    if (target_row == -1) {
        target_row = bs_table_->rowCount();
        bs_table_->insertRow(target_row);
    }

    QColor row_col = bs.online
                         ? QColor(0x00, 0xd2, 0xff, 40)
                         : QColor(0x80, 0x80, 0x80, 30);

    auto setCell = [&](int col, const QString& text) {
        if (!bs_table_->item(target_row, col))
            bs_table_->setItem(target_row, col,
                               new QTableWidgetItem(text));
        else
            bs_table_->item(target_row, col)->setText(text);
        bs_table_->item(target_row, col)
            ->setTextAlignment(Qt::AlignCenter);
        bs_table_->item(target_row, col)->setBackground(row_col);
    };

    setCell(0, QString("0x%1").arg(bs.addr, 4, 16, QChar('0')).toUpper());
    setCell(1, QString::number(bs.acoustic_slot));
    setCell(2, QString::number(static_cast<double>(bs.x), 'f', 2));
    setCell(3, QString::number(static_cast<double>(bs.y), 'f', 2));
    setCell(4, QString::number(static_cast<double>(bs.z), 'f', 2));

    QString status_str = bs.online ? "在线" : "预配置";
    QColor  status_col = bs.online
                            ? QColor(0x2e, 0xcc, 0x71)
                            : QColor(0x95, 0xa5, 0xa6);

    if (!bs_table_->item(target_row, 5))
        bs_table_->setItem(target_row, 5,
                           new QTableWidgetItem(status_str));
    else
        bs_table_->item(target_row, 5)->setText(status_str);
    bs_table_->item(target_row, 5)->setForeground(status_col);
    bs_table_->item(target_row, 5)->setTextAlignment(Qt::AlignCenter);
    bs_table_->item(target_row, 5)->setBackground(row_col);
}

void MainWindow::addLog(const QString& msg)
{
    QString ts = QDateTime::currentDateTime().toString("hh:mm:ss.zzz");
    log_edit_->appendPlainText(QString("[%1] %2").arg(ts).arg(msg));
    auto* sb = log_edit_->verticalScrollBar();
    sb->setValue(sb->maximum());
}
