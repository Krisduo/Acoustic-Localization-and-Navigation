/*
 * MapView.h
 * 自定义 QWidget，绘制基站（固定正方形）和节点（带轨迹）的 2D 俯视图。
 * 支持鼠标滚轮缩放、拖拽平移、右键菜单清除轨迹。
 */

#pragma once

#include <QWidget>
#include <QMap>
#include <QVector>
#include <QPointF>
#include <QColor>
#include "GatewayBridge.h"

class MapView : public QWidget {
    Q_OBJECT

public:
    explicit MapView(QWidget* parent = nullptr);

    // 坐标范围（米），用于初始视口自适应
    void setWorldRange(float x_min, float x_max, float y_min, float y_max);

    // 最大轨迹长度
    void setMaxTrailLength(int n) { max_trail_ = n; }
    int  maxTrailLength()   const { return max_trail_; }

public slots:
    void updateNode(const NodeEntry& node);
    void removeNode(uint16_t addr);
    void updateBaseStation(const BsEntry& bs);
    void removeBaseStation(uint16_t addr);
    void clearAllTrails();
    void resetView();
    void fitView();     // 自动缩放以包含所有对象

signals:
    void nodeClicked(uint16_t addr);

protected:
    void paintEvent(QPaintEvent*) override;
    void wheelEvent(QWheelEvent*)  override;
    void mousePressEvent(QMouseEvent*) override;
    void mouseMoveEvent(QMouseEvent*)  override;
    void mouseReleaseEvent(QMouseEvent*) override;
    void contextMenuEvent(QContextMenuEvent*) override;
    void resizeEvent(QResizeEvent*) override;

private:
    // world → screen
    QPointF worldToScreen(float wx, float wy) const;
    // screen → world
    QPointF screenToWorld(QPointF sp) const;

    // 颜色循环（按节点地址分配固定颜色）
    QColor nodeColor(uint16_t addr) const;

    // ── 视口参数 ─────────────────────────────────────────────
    double  scale_     = 20.0;   // pixels per meter
    QPointF pan_offset_;          // screen offset (pixels)
    bool    panning_   = false;
    QPointF last_mouse_pos_;

    float world_x_min_ = -5.f,  world_x_max_ = 25.f;
    float world_y_min_ = -5.f,  world_y_max_ = 25.f;

    // ── 数据 ─────────────────────────────────────────────────
    struct NodeData {
        NodeEntry info;
        QVector<QPointF> trail;  // 历史坐标（世界坐标，XY平面）
    };

    QMap<uint16_t, NodeData>  node_data_;
    QMap<uint16_t, BsEntry>   bs_data_;

    int max_trail_ = 200;

    // 选中节点
    uint16_t selected_node_ = 0;
};
