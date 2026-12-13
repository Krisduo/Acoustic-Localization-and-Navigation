/*
 * MainWindow.h
 */

#pragma once

#include <QMainWindow>
#include <QVector>
#include <QDateTime>
#include "GatewayBridge.h"

// ── 历史数据条目 ──────────────────────────────────────────────────
struct PositionRecord {
    QString   timestamp;
    uint16_t  node_addr;
    float     x, y, z;
};

struct RangingRecord {
    QString   timestamp;
    uint16_t  node_addr;
    uint16_t  bs_addr;
    float     speed;          // m/s
    uint8_t   acoustic_slot;
};

// 原始测距：测距时间(tof) + 对应基站
struct RawTofRecord {
    QString   timestamp;
    uint16_t  node_addr;
    uint16_t  bs_addr;
    float     tof_ms;         // 飞行时间(ms)
    uint8_t   found_idx;      // bs_group 编号，0xFF=未知
    uint8_t   valid_mask;     // 有效基站位掩码
};

QT_BEGIN_NAMESPACE
class QLabel;
class QPushButton;
class QLineEdit;
class QPlainTextEdit;
class QTableWidget;
class QSplitter;
class QGroupBox;
class QCheckBox;
class QIntValidator;
QT_END_NAMESPACE

class MapView;
class BsConfigDialog;
class E2Control; // NEW

class MainWindow : public QMainWindow {
    Q_OBJECT

public:
    // NEW: observation-only access for experiment logging.
    GatewayBridge& experimentBridge() { return *bridge_; }
    E2Control& e2Control() { return *e2_control_; } // NEW: explicit E2 UI channel.
    explicit MainWindow(QWidget* parent = nullptr);
    ~MainWindow() override;

private slots:
    void onConnectClicked();
    void onDisconnectClicked();
    void onBsConfigClicked();
    void onFitViewClicked();
    void onClearTrailClicked();
    void onSaveDataClicked();

    void onConnectionStateChanged(bool connected, const QString& info);
    void onNodeUpdated(const NodeEntry& node);
    void onNodeOffline(uint16_t addr);
    void onBaseStationUpdated(const BsEntry& bs);
    void onBaseStationOffline(uint16_t addr);
    void onLogMessage(const QString& msg);
    void onNodeClicked(uint16_t addr);
    void onRawFrame(const QByteArray& frame);
    void onPositionReported(uint16_t addr, float x, float y, float z);
    void onRangingReported(uint16_t addr, const QVector<BsSpeedEntry>& speeds);
    void onRawTofReported(uint16_t node_addr, uint16_t bs_addr, float tof_ms,
                          uint8_t found_idx, uint8_t valid_mask);

private:
    void buildUi();
    void applyStyleSheet();
    void updateNodeTable(const NodeEntry& node);
    void updateBsTable(const BsEntry& bs);
    void updateDetailPanel(uint16_t addr);
    void addLog(const QString& msg);

    // ── 地图 + 日志 + 表格 ────────────────────────────────────
    MapView*        map_view_;
    QPlainTextEdit* log_edit_;
    QTableWidget*   node_table_;
    QTableWidget*   bs_table_;

    // ── 节点详情面板 ──────────────────────────────────────────
    QLabel*       detail_addr_label_;
    QLabel*       detail_slot_label_;
    QTableWidget* detail_speed_table_;

    // ── 连接面板 ──────────────────────────────────────────────
    QLineEdit*   ip_edit_;
    QLineEdit*   port_edit_;
    QPushButton* btn_connect_;
    QPushButton* btn_disconnect_;
    QLabel*      status_label_;
    QLabel*      conn_indicator_;

    // ── 工具面板 ──────────────────────────────────────────────
    QPushButton* btn_bs_config_;
    QPushButton* btn_fit_view_;
    QPushButton* btn_clear_trail_;
    QPushButton* btn_save_data_;
    QLineEdit*   trail_len_edit_;
    QCheckBox*   chk_raw_log_;

    // NEW: E2 operator-only controls and status display.
    QLabel*      e2_round_label_;
    QLabel*      e2_state_label_;
    QLabel*      e2_target_label_;
    QLabel*      e2_elapsed_label_;
    QLabel*      e2_phase_label_;
    QPushButton* btn_e2_start_;
    QPushButton* btn_e2_end_;
    QPushButton* btn_e2_next_;
    QPushButton* btn_e2_bs1_;
    QPushButton* btn_e2_bs2_;
    QPushButton* btn_e2_clear_;

    // ── 逻辑 ──────────────────────────────────────────────────
    GatewayBridge*   bridge_;
    E2Control*       e2_control_; // NEW
    QVector<BsEntry> bs_config_;
    uint16_t         selected_node_addr_ = 0;

    // ── 历史数据（启动后持续累积） ────────────────────────────
    QVector<PositionRecord>  pos_history_;
    QVector<RangingRecord>   rng_history_;
    QVector<RawTofRecord>    tof_history_;

    int node_table_col_count_ = 6;
    int bs_table_col_count_   = 6;
};
