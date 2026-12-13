/*
 * BsConfigDialog.cpp
 */

#include "BsConfigDialog.h"
#include <QTableWidget>
#include <QHeaderView>
#include <QPushButton>
#include <QHBoxLayout>
#include <QVBoxLayout>
#include <QLabel>
#include <QLineEdit>
#include <QFileDialog>
#include <QMessageBox>
#include <QTextStream>
#include <QFile>
#include <QJsonDocument>
#include <QJsonArray>
#include <QJsonObject>
#include "Protocol.h"

// 列索引
enum Col { COL_ADDR=0, COL_SLOT, COL_X, COL_Y, COL_Z, COL_COUNT };
static const char* COL_HEADERS[] = { "地址 (hex)", "声学时隙", "X (m)", "Y (m)", "Z (m)" };

BsConfigDialog::BsConfigDialog(QWidget* parent) : QDialog(parent)
{
    setWindowTitle("基站配置");
    setMinimumSize(640, 400);
    resize(700, 450);

    // ── 表格 ──────────────────────────────────────────────────
    table_ = new QTableWidget(0, COL_COUNT, this);
    table_->setHorizontalHeaderLabels(
        QStringList{"地址 (hex)", "声学时隙", "X (m)", "Y (m)", "Z (m)"});
    table_->horizontalHeader()->setSectionResizeMode(QHeaderView::Stretch);
    table_->setSelectionBehavior(QAbstractItemView::SelectRows);
    table_->setAlternatingRowColors(true);
    table_->setStyleSheet(
        "QTableWidget { background:#1a1a2e; color:#e0e0e0; gridline-color:#333; }"
        "QTableWidget::item:selected { background:#2e4057; }"
        "QHeaderView::section { background:#0f3460; color:#fff; padding:4px; }");

    // ── 按钮行 ────────────────────────────────────────────────
    btn_add_         = new QPushButton("＋ 添加行");
    btn_del_         = new QPushButton("－ 删除选中");
    btn_import_csv_  = new QPushButton("📂 导入 CSV");
    btn_import_json_ = new QPushButton("📂 导入 JSON");
    btn_export_csv_  = new QPushButton("💾 导出 CSV");

    auto* btn_row = new QHBoxLayout;
    btn_row->addWidget(btn_add_);
    btn_row->addWidget(btn_del_);
    btn_row->addStretch();
    btn_row->addWidget(btn_import_csv_);
    btn_row->addWidget(btn_import_json_);
    btn_row->addWidget(btn_export_csv_);

    // ── 说明标签 ──────────────────────────────────────────────
    auto* hint = new QLabel(
        QString("地址: 十六进制 (如 0001)   声学时隙: 0~%1   坐标: 米")
            .arg(GatewayConfig::ACOUSTIC_SLOT_COUNT - 1));
    hint->setStyleSheet("color:#888; font-size:11px;");

    // ── OK / Cancel ───────────────────────────────────────────
    btn_ok_     = new QPushButton("确定");
    btn_cancel_ = new QPushButton("取消");
    auto* ok_row = new QHBoxLayout;
    ok_row->addStretch();
    ok_row->addWidget(btn_ok_);
    ok_row->addWidget(btn_cancel_);

    // ── 布局 ──────────────────────────────────────────────────
    auto* vl = new QVBoxLayout(this);
    vl->addLayout(btn_row);
    vl->addWidget(table_);
    vl->addWidget(hint);
    vl->addLayout(ok_row);

    // ── 样式 ──────────────────────────────────────────────────
    setStyleSheet(
        "QDialog { background:#16213e; color:#e0e0e0; }"
        "QPushButton { background:#0f3460; color:#e0e0e0; border:1px solid #2a4a7f;"
        "  padding:5px 12px; border-radius:4px; }"
        "QPushButton:hover { background:#1a4a8a; }"
        "QPushButton:pressed { background:#0a2a50; }");

    // ── 连接 ──────────────────────────────────────────────────
    connect(btn_add_,         &QPushButton::clicked, this, &BsConfigDialog::onAddRow);
    connect(btn_del_,         &QPushButton::clicked, this, &BsConfigDialog::onDeleteRow);
    connect(btn_import_csv_,  &QPushButton::clicked, this, &BsConfigDialog::onImportCsv);
    connect(btn_import_json_, &QPushButton::clicked, this, &BsConfigDialog::onImportJson);
    connect(btn_export_csv_,  &QPushButton::clicked, this, &BsConfigDialog::onExportCsv);
    connect(btn_ok_,          &QPushButton::clicked, this, &BsConfigDialog::onAccept);
    connect(btn_cancel_,      &QPushButton::clicked, this, &QDialog::reject);

    // 默认填写示例行
    BsEntry demo[4] = {
                       BsEntry{0x0001, 0, 0,  0.f,  0.f, 0.f, false},
                       BsEntry{0x0002, 0, 1, 10.f,  0.f, 0.f, false},
                       BsEntry{0x0003, 0, 2, 10.f, 10.f, 0.f, false},
                       BsEntry{0x0004, 0, 3,  0.f, 10.f, 0.f, false},
                       };
    for (auto& d : demo) appendRow(d);
}

// ── 槽 ───────────────────────────────────────────────────────────

void BsConfigDialog::onAddRow()
{
    BsEntry empty{};
    appendRow(empty);
}

void BsConfigDialog::onDeleteRow()
{
    auto sel = table_->selectedItems();
    if (sel.isEmpty()) return;
    QSet<int> rows;
    for (auto* item : sel) rows.insert(item->row());
    QList<int> sorted(rows.begin(), rows.end());
    std::sort(sorted.rbegin(), sorted.rend());
    for (int r : sorted) table_->removeRow(r);
}

void BsConfigDialog::onImportCsv()
{
    QString path = QFileDialog::getOpenFileName(
        this, "导入 CSV", "", "CSV 文件 (*.csv);;所有文件 (*)");
    if (path.isEmpty()) return;

    QFile file(path);
    if (!file.open(QIODevice::ReadOnly | QIODevice::Text)) {
        QMessageBox::warning(this, "错误", "无法打开文件: " + path);
        return;
    }

    table_->setRowCount(0);
    QTextStream in(&file);
    bool first = true;
    while (!in.atEnd()) {
        QString line = in.readLine().trimmed();
        if (line.isEmpty()) continue;
        if (first) { first = false; if (line.startsWith("addr")) continue; }

        QStringList parts = line.split(',');
        if (parts.size() < 5) continue;

        BsEntry bs{};
        bool ok;
        bs.addr          = parts[0].trimmed().toUShort(&ok, 16);
        if (!ok) continue;
        bool slot_ok;
        uint slot_val    = parts[1].trimmed().toUInt(&slot_ok);
        if (!slot_ok || slot_val >= GatewayConfig::ACOUSTIC_SLOT_COUNT) continue;
        bs.acoustic_slot = static_cast<uint8_t>(slot_val);
        bs.x             = parts[2].trimmed().toFloat();
        bs.y             = parts[3].trimmed().toFloat();
        bs.z             = parts[4].trimmed().toFloat();
        appendRow(bs);
    }
}

void BsConfigDialog::onImportJson()
{
    QString path = QFileDialog::getOpenFileName(
        this, "导入 JSON", "", "JSON 文件 (*.json);;所有文件 (*)");
    if (path.isEmpty()) return;

    QFile file(path);
    if (!file.open(QIODevice::ReadOnly)) {
        QMessageBox::warning(this, "错误", "无法打开文件");
        return;
    }

    QJsonDocument doc = QJsonDocument::fromJson(file.readAll());
    if (!doc.isArray()) {
        QMessageBox::warning(this, "错误", "JSON 格式错误，顶层应为数组");
        return;
    }

    table_->setRowCount(0);
    for (const QJsonValue& v : doc.array()) {
        QJsonObject obj = v.toObject();
        BsEntry bs{};
        bs.addr          = static_cast<uint16_t>(obj["addr"].toString().toUInt(nullptr, 16));
        bs.acoustic_slot = static_cast<uint8_t>(obj["acoustic_slot"].toInt());
        bs.x             = static_cast<float>(obj["x"].toDouble());
        bs.y             = static_cast<float>(obj["y"].toDouble());
        bs.z             = static_cast<float>(obj["z"].toDouble());
        appendRow(bs);
    }
}

void BsConfigDialog::onExportCsv()
{
    QString path = QFileDialog::getSaveFileName(
        this, "导出 CSV", "bs_config.csv", "CSV 文件 (*.csv)");
    if (path.isEmpty()) return;

    QFile file(path);
    if (!file.open(QIODevice::WriteOnly | QIODevice::Text)) return;
    QTextStream out(&file);
    out << "addr,acoustic_slot,x,y,z\n";
    for (int r = 0; r < table_->rowCount(); r++) {
        BsEntry bs = rowToEntry(r);
        out << QString("%1,%2,%3,%4,%5\n")
                   .arg(bs.addr, 4, 16, QChar('0'))
                   .arg(bs.acoustic_slot)
                   .arg(static_cast<double>(bs.x), 0, 'f', 3)
                   .arg(static_cast<double>(bs.y), 0, 'f', 3)
                   .arg(static_cast<double>(bs.z), 0, 'f', 3);
    }
    QMessageBox::information(this, "导出完成", "已保存到: " + path);
}

void BsConfigDialog::onAccept()
{
    if (!validateTable()) return;
    accept();
}

// ── 辅助 ─────────────────────────────────────────────────────────

void BsConfigDialog::appendRow(const BsEntry& bs)
{
    int row = table_->rowCount();
    table_->insertRow(row);

    auto* addr_item = new QTableWidgetItem(
        QString("%1").arg(bs.addr, 4, 16, QChar('0')).toUpper());
    auto* slot_item = new QTableWidgetItem(QString::number(bs.acoustic_slot));
    auto* x_item    = new QTableWidgetItem(QString::number(static_cast<double>(bs.x), 'f', 3));
    auto* y_item    = new QTableWidgetItem(QString::number(static_cast<double>(bs.y), 'f', 3));
    auto* z_item    = new QTableWidgetItem(QString::number(static_cast<double>(bs.z), 'f', 3));

    addr_item->setTextAlignment(Qt::AlignCenter);
    slot_item->setTextAlignment(Qt::AlignCenter);
    x_item->setTextAlignment(Qt::AlignCenter);
    y_item->setTextAlignment(Qt::AlignCenter);
    z_item->setTextAlignment(Qt::AlignCenter);

    table_->setItem(row, COL_ADDR, addr_item);
    table_->setItem(row, COL_SLOT, slot_item);
    table_->setItem(row, COL_X,    x_item);
    table_->setItem(row, COL_Y,    y_item);
    table_->setItem(row, COL_Z,    z_item);
}

BsEntry BsConfigDialog::rowToEntry(int row) const
{
    BsEntry bs{};
    if (row < 0 || row >= table_->rowCount()) return bs;
    bool ok;
    bs.addr          = static_cast<uint16_t>(
        table_->item(row, COL_ADDR)->text().trimmed().toUInt(&ok, 16));
    bs.acoustic_slot = static_cast<uint8_t>(
        table_->item(row, COL_SLOT)->text().trimmed().toUInt());
    bs.x = table_->item(row, COL_X)->text().trimmed().toFloat();
    bs.y = table_->item(row, COL_Y)->text().trimmed().toFloat();
    bs.z = table_->item(row, COL_Z)->text().trimmed().toFloat();
    return bs;
}

bool BsConfigDialog::validateTable()
{
    for (int r = 0; r < table_->rowCount(); r++) {
        for (int c = 0; c < COL_COUNT; c++) {
            if (!table_->item(r, c) || table_->item(r, c)->text().trimmed().isEmpty()) {
                QMessageBox::warning(this, "验证失败",
                                     QString("第 %1 行第 %2 列不能为空").arg(r+1).arg(c+1));
                return false;
            }
        }
        bool ok;
        uint16_t addr = static_cast<uint16_t>(
            table_->item(r, COL_ADDR)->text().trimmed().toUInt(&ok, 16));
        if (!ok || addr == 0) {
            QMessageBox::warning(this, "验证失败",
                                 QString("第 %1 行地址格式错误").arg(r+1));
            return false;
        }
        bool slot_ok = false;
        uint val = table_->item(r, COL_SLOT)->text().trimmed().toUInt(&slot_ok);
        uint8_t slot = static_cast<uint8_t>(val);
        if (!slot_ok || val > 255 || slot >= GatewayConfig::ACOUSTIC_SLOT_COUNT) {
            QMessageBox::warning(this, "验证失败",
                                 QString("第 %1 行声学时隙必须在 0~%2")
                                     .arg(r+1).arg(GatewayConfig::ACOUSTIC_SLOT_COUNT - 1));
            return false;
        }
    }
    return true;
}

QVector<BsEntry> BsConfigDialog::getConfig() const
{
    QVector<BsEntry> list;
    for (int r = 0; r < table_->rowCount(); r++)
        list.append(rowToEntry(r));
    return list;
}

void BsConfigDialog::setConfig(const QVector<BsEntry>& list)
{
    table_->setRowCount(0);
    for (const auto& bs : list) appendRow(bs);
}
