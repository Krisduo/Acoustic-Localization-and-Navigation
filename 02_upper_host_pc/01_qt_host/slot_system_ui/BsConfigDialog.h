/*
 * BsConfigDialog.h
 * 基站配置对话框：从 CSV / JSON 导入，或在表格中手动编辑。
 * 确认后，将配置注入 GatewayBridge 和 MapView。
 */

#pragma once

#include <QDialog>
#include <QVector>
#include "GatewayBridge.h"

QT_BEGIN_NAMESPACE
class QTableWidget;
class QPushButton;
class QLineEdit;
class QLabel;
QT_END_NAMESPACE

class BsConfigDialog : public QDialog {
    Q_OBJECT

public:
    explicit BsConfigDialog(QWidget* parent = nullptr);

    // 返回配置好的基站列表
    QVector<BsEntry> getConfig() const;

    // 从外部填充（重新编辑时回显）
    void setConfig(const QVector<BsEntry>& list);

private slots:
    void onAddRow();
    void onDeleteRow();
    void onImportCsv();
    void onImportJson();
    void onExportCsv();
    void onAccept();

private:
    void appendRow(const BsEntry& bs);
    BsEntry rowToEntry(int row) const;
    bool    validateTable();

    QTableWidget* table_;
    QPushButton*  btn_add_;
    QPushButton*  btn_del_;
    QPushButton*  btn_import_csv_;
    QPushButton*  btn_import_json_;
    QPushButton*  btn_export_csv_;
    QPushButton*  btn_ok_;
    QPushButton*  btn_cancel_;
};
