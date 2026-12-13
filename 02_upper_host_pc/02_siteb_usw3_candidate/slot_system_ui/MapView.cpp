/*
 * MapView.cpp
 */

#include "MapView.h"
#include <QPainter>
#include <QPainterPath>
#include <QWheelEvent>
#include <QMouseEvent>
#include <QContextMenuEvent>
#include <QMenu>
#include <QAction>
#include <QtMath>
#include <QFontMetrics>

// ── 颜色表 ───────────────────────────────────────────────────────
static const QColor NODE_COLORS[] = {
    {0x2E, 0x86, 0xDE},  // 蓝
    {0xFF, 0x6B, 0x6B},  // 红
    {0x1D, 0xD1, 0xA1},  // 绿
    {0xFF, 0xA5, 0x02},  // 橙
    {0xA2, 0x9B, 0xFB},  // 紫
    {0xFE, 0xCE, 0x2B},  // 黄
    {0xFF, 0x9F, 0x43},  // 橙褐
    {0x48, 0xDB, 0xFB},  // 青
};
static constexpr int COLOR_COUNT = sizeof(NODE_COLORS) / sizeof(NODE_COLORS[0]);

// ── 绘制常量 ─────────────────────────────────────────────────────
static constexpr double BS_SIZE_PX   = 14.0;
static constexpr double NODE_RADIUS  = 6.0;
static constexpr double TRAIL_WIDTH  = 1.5;

// ── 构造 ─────────────────────────────────────────────────────────
MapView::MapView(QWidget* parent) : QWidget(parent)
{
    setMinimumSize(400, 400);
    setMouseTracking(true);
    setBackgroundRole(QPalette::Base);
    setAutoFillBackground(true);

    // 初始居中
    pan_offset_ = QPointF(width() / 2.0, height() / 2.0);
}

void MapView::setWorldRange(float x_min, float x_max, float y_min, float y_max)
{
    world_x_min_ = x_min; world_x_max_ = x_max;
    world_y_min_ = y_min; world_y_max_ = y_max;
}

// ── 槽 ───────────────────────────────────────────────────────────

void MapView::updateNode(const NodeEntry& node)
{
    NodeData& nd    = node_data_[node.addr];
    nd.info         = node;
    if (node.online) {
        QPointF wp(node.x, node.y);
        if (nd.trail.isEmpty() || nd.trail.last() != wp)
            nd.trail.append(wp);
        while (nd.trail.size() > max_trail_)
            nd.trail.removeFirst();
    }
    update();
}

void MapView::removeNode(uint16_t addr)
{
    if (node_data_.contains(addr)) {
        node_data_[addr].info.online = false;
        update();
    }
}

void MapView::updateBaseStation(const BsEntry& bs)
{
    bs_data_[bs.addr] = bs;
    update();
}

void MapView::removeBaseStation(uint16_t addr)
{
    if (bs_data_.contains(addr)) {
        bs_data_[addr].online = false;
        update();
    }
}

void MapView::clearAllTrails()
{
    for (auto& nd : node_data_)
        nd.trail.clear();
    update();
}

void MapView::resetView()
{
    scale_      = 20.0;
    pan_offset_ = QPointF(width() / 2.0, height() / 2.0);
    update();
}

void MapView::fitView()
{
    if (node_data_.isEmpty() && bs_data_.isEmpty()) { resetView(); return; }

    float xmin = 1e9f, xmax = -1e9f, ymin = 1e9f, ymax = -1e9f;
    for (const auto& nd : node_data_) {
        xmin = qMin(xmin, nd.info.x); xmax = qMax(xmax, nd.info.x);
        ymin = qMin(ymin, nd.info.y); ymax = qMax(ymax, nd.info.y);
    }
    for (const auto& bs : bs_data_) {
        xmin = qMin(xmin, bs.x); xmax = qMax(xmax, bs.x);
        ymin = qMin(ymin, bs.y); ymax = qMax(ymax, bs.y);
    }

    float dx = xmax - xmin + 10.f;
    float dy = ymax - ymin + 10.f;
    double sx = (dx > 0) ? width()  / dx : 20.0;
    double sy = (dy > 0) ? height() / dy : 20.0;
    scale_ = qMin(sx, sy) * 0.85;

    float cx = (xmin + xmax) / 2.f;
    float cy = (ymin + ymax) / 2.f;
    pan_offset_ = QPointF(width()  / 2.0 - cx * scale_,
                          height() / 2.0 + cy * scale_);
    update();
}

// ── 绘制 ─────────────────────────────────────────────────────────

QPointF MapView::worldToScreen(float wx, float wy) const
{
    // Y轴翻转（世界坐标 Y 向上，屏幕 Y 向下）
    return QPointF(pan_offset_.x() + wx * scale_,
                   pan_offset_.y() - wy * scale_);
}

QPointF MapView::screenToWorld(QPointF sp) const
{
    return QPointF((sp.x() - pan_offset_.x()) / scale_,
                   (pan_offset_.y() - sp.y()) / scale_);
}

QColor MapView::nodeColor(uint16_t addr) const
{
    return NODE_COLORS[addr % COLOR_COUNT];
}

void MapView::paintEvent(QPaintEvent*)
{
    QPainter p(this);
    p.setRenderHint(QPainter::Antialiasing);

    // ── 背景 ──────────────────────────────────────────────────
    p.fillRect(rect(), QColor(0x1A, 0x1A, 0x2E));

    // ── 网格 ──────────────────────────────────────────────────
    {
        double grid_step_m = 1.0;  // 1m 一格
        if (scale_ < 5)  grid_step_m = 5.0;
        if (scale_ < 2)  grid_step_m = 10.0;
        if (scale_ > 60) grid_step_m = 0.5;

        QPen grid_pen(QColor(0x2F, 0x2F, 0x5A), 0.5);
        p.setPen(grid_pen);

        QPointF tl = screenToWorld(QPointF(0, 0));
        QPointF br = screenToWorld(QPointF(width(), height()));

        double x0 = qFloor(tl.x() / grid_step_m) * grid_step_m;
        double y0 = qFloor(br.y() / grid_step_m) * grid_step_m;

        for (double gx = x0; gx < br.x() + grid_step_m; gx += grid_step_m) {
            QPointF s1 = worldToScreen(gx, tl.y());
            QPointF s2 = worldToScreen(gx, br.y());
            p.drawLine(s1, s2);
        }
        for (double gy = y0; gy < tl.y() + grid_step_m; gy += grid_step_m) {
            QPointF s1 = worldToScreen(tl.x(), gy);
            QPointF s2 = worldToScreen(br.x(), gy);
            p.drawLine(s1, s2);
        }

        // 轴
        p.setPen(QPen(QColor(0x4A, 0x4A, 0x9A), 1.0));
        QPointF ox = worldToScreen(0, 0);
        p.drawLine(QPointF(0, ox.y()), QPointF(width(), ox.y()));
        p.drawLine(QPointF(ox.x(), 0), QPointF(ox.x(), height()));
    }

    // ── 基站 ──────────────────────────────────────────────────
    QFont bs_font = p.font();
    bs_font.setPointSize(8);
    bs_font.setBold(true);
    p.setFont(bs_font);

    for (const auto& bs : bs_data_) {
        QPointF sp = worldToScreen(bs.x, bs.y);
        QColor  col = bs.online ? QColor(0x00, 0xD2, 0xFF) : QColor(0x80, 0x80, 0x80);

        // 菱形
        double half = BS_SIZE_PX;
        QPainterPath diamond;
        diamond.moveTo(sp.x(),        sp.y() - half);
        diamond.lineTo(sp.x() + half, sp.y());
        diamond.lineTo(sp.x(),        sp.y() + half);
        diamond.lineTo(sp.x() - half, sp.y());
        diamond.closeSubpath();

        p.setBrush(col.darker(180));
        p.setPen(QPen(col, 2.0));
        p.drawPath(diamond);

        // 十字
        p.drawLine(QPointF(sp.x() - half * 0.5, sp.y()),
                   QPointF(sp.x() + half * 0.5, sp.y()));
        p.drawLine(QPointF(sp.x(), sp.y() - half * 0.5),
                   QPointF(sp.x(), sp.y() + half * 0.5));

        // 标签
        QString label = QString("BS\n0x%1").arg(bs.addr, 4, 16, QChar('0'));
        p.setPen(col.lighter(150));
        p.drawText(QRectF(sp.x() + half + 3, sp.y() - half, 80, 36), label);
    }

    // ── 节点轨迹 + 节点 ───────────────────────────────────────
    QFont node_font = p.font();
    node_font.setPointSize(8);
    node_font.setBold(false);
    p.setFont(node_font);

    for (const auto& nd : node_data_) {
        if (!nd.info.online && nd.trail.isEmpty()) continue;

        QColor col = nodeColor(nd.info.addr);

        // 轨迹
        if (nd.trail.size() >= 2) {
            QPainterPath trail_path;
            QPointF first = worldToScreen(nd.trail[0].x(), nd.trail[0].y());
            trail_path.moveTo(first);
            for (int i = 1; i < nd.trail.size(); i++) {
                trail_path.lineTo(worldToScreen(nd.trail[i].x(), nd.trail[i].y()));
            }
            // 渐变透明轨迹（用线段逐段变色）
            int n = nd.trail.size();
            for (int i = 1; i < n; i++) {
                double alpha = 30.0 + 220.0 * i / n;
                QColor tc = col;
                tc.setAlpha(static_cast<int>(alpha));
                p.setPen(QPen(tc, TRAIL_WIDTH, Qt::SolidLine, Qt::RoundCap));
                QPointF pa = worldToScreen(nd.trail[i-1].x(), nd.trail[i-1].y());
                QPointF pb = worldToScreen(nd.trail[i].x(),   nd.trail[i].y());
                p.drawLine(pa, pb);
            }
        }

        // 节点圆
        if (!nd.trail.isEmpty()) {
            QPointF sp = worldToScreen(nd.trail.last().x(), nd.trail.last().y());

            bool is_selected = (nd.info.addr == selected_node_);
            if (is_selected) {
                p.setPen(QPen(Qt::white, 2.0));
                p.setBrush(Qt::NoBrush);
                p.drawEllipse(sp, NODE_RADIUS + 4, NODE_RADIUS + 4);
            }

            QColor inner = nd.info.online ? col : col.darker(200);
            p.setBrush(inner);
            p.setPen(QPen(Qt::white, 1.5));
            p.drawEllipse(sp, NODE_RADIUS, NODE_RADIUS);

            // 地址标签
            QString label = QString("0x%1").arg(nd.info.addr, 4, 16, QChar('0'));
            p.setPen(col.lighter(160));
            p.drawText(QPointF(sp.x() + NODE_RADIUS + 3, sp.y() - 2), label);

            // 坐标文字
            if (is_selected || scale_ > 30) {
                QString coord = QString("(%1, %2)")
                .arg(static_cast<double>(nd.info.x), 0, 'f', 1)
                    .arg(static_cast<double>(nd.info.y), 0, 'f', 1);
                QColor cc = col.lighter(160);
                cc.setAlpha(200);
                p.setPen(cc);
                QFont cf = p.font();
                cf.setPointSize(7);
                p.setFont(cf);
                p.drawText(QPointF(sp.x() + NODE_RADIUS + 3, sp.y() + 12), coord);
                p.setFont(node_font);
            }
        }
    }

    // ── 比例尺 ────────────────────────────────────────────────
    {
        double bar_m    = 5.0;
        if (scale_ < 3)  bar_m = 20.0;
        if (scale_ < 1)  bar_m = 50.0;
        if (scale_ > 50) bar_m = 1.0;

        double bar_px = bar_m * scale_;
        int margin = 20;
        QRectF bar_rect(margin, height() - margin - 8, bar_px, 4);

        p.setPen(Qt::NoPen);
        p.setBrush(QColor(0xFF, 0xFF, 0xFF, 120));
        p.drawRect(bar_rect);

        p.setPen(QColor(0xFF, 0xFF, 0xFF, 200));
        QFont sf = p.font();
        sf.setPointSize(8);
        p.setFont(sf);
        p.drawText(QPointF(margin, height() - margin - 14),
                   QString("%1 m").arg(bar_m, 0, 'g', 3));
    }

    // ── 视口信息 ──────────────────────────────────────────────
    {
        p.setPen(QColor(0x80, 0x80, 0xA0));
        QFont inf = p.font();
        inf.setPointSize(8);
        p.setFont(inf);
        QPointF center = screenToWorld(QPointF(width()/2.0, height()/2.0));
        p.drawText(rect().adjusted(8, 4, -8, -4),
                   Qt::AlignTop | Qt::AlignRight,
                   QString("缩放 %1x  中心 (%2, %3)")
                       .arg(scale_, 0, 'f', 1)
                       .arg(center.x(), 0, 'f', 1)
                       .arg(center.y(), 0, 'f', 1));
    }
}

// ── 鼠标事件 ─────────────────────────────────────────────────────

void MapView::wheelEvent(QWheelEvent* e)
{
    double factor = (e->angleDelta().y() > 0) ? 1.15 : (1.0 / 1.15);
    QPointF mouse_pos = e->position();

    // 以鼠标为中心缩放
    QPointF world_before = screenToWorld(mouse_pos);
    scale_ *= factor;
    scale_ = qBound(0.5, scale_, 500.0);
    // 重新计算 pan_offset 使鼠标对应的世界坐标不变
    QPointF world_x = worldToScreen(world_before.x(), world_before.y());
    pan_offset_ += (mouse_pos - world_x);
    update();
}

void MapView::mousePressEvent(QMouseEvent* e)
{
    if (e->button() == Qt::LeftButton) {
        panning_        = true;
        last_mouse_pos_ = e->position();

        // 点击选中节点
        QPointF wp = screenToWorld(e->position());
        uint16_t best_addr = 0;
        double best_dist   = 1e9;
        for (const auto& nd : node_data_) {
            if (nd.trail.isEmpty()) continue;
            double dx = nd.trail.last().x() - wp.x();
            double dy = nd.trail.last().y() - wp.y();
            double d  = qSqrt(dx*dx + dy*dy);
            if (d < best_dist) { best_dist = d; best_addr = nd.info.addr; }
        }
        // 点击精度：15px 内
        if (best_addr && best_dist * scale_ < 15.0) {
            selected_node_ = (selected_node_ == best_addr) ? 0 : best_addr;
            if (selected_node_) emit nodeClicked(selected_node_);
        } else {
            selected_node_ = 0;
        }
        update();
    }
}

void MapView::mouseMoveEvent(QMouseEvent* e)
{
    if (panning_ && (e->buttons() & Qt::LeftButton)) {
        QPointF delta = e->position() - last_mouse_pos_;
        pan_offset_    += delta;
        last_mouse_pos_ = e->position();
        update();
    }
}

void MapView::mouseReleaseEvent(QMouseEvent* e)
{
    if (e->button() == Qt::LeftButton)
        panning_ = false;
}

void MapView::contextMenuEvent(QContextMenuEvent* e)
{
    QMenu menu(this);
    menu.addAction("清除所有轨迹",    this, &MapView::clearAllTrails);
    menu.addAction("重置视图",        this, &MapView::resetView);
    menu.addAction("自适应缩放",      this, &MapView::fitView);
    menu.exec(e->globalPos());
}

void MapView::resizeEvent(QResizeEvent*)
{
    // 保持中心位置
}
