#!/usr/bin/env python3
"""把中期汇报结构化数据和最新真实 replay 结果制作成可编辑 PPTX。

用途与边界：该演示文稿面向项目中期汇报，重点展示 2026-07-31（S1）与
2026-08-06（S2）的真实静态实验、鲁棒 LS/EKF replay 以及阶段性仿真/工程
进展。仿真结果始终标为“仿真”，不得与真实定位精度合并。

输入：reports/midterm/2026-09-05 下的汇总 CSV，以及 replay_frame_results.csv。
输出：ppt_assets 中的高分辨率 PNG 和 midterm_experiment_results.pptx。
关键口径：距离误差源数据为米，图中统一换算为厘米；真实 replay 按六个
session×点位等权宏平均；真值只用于完成估计后的评分，不用于异常门限决策。
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import font_manager
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "reports" / "midterm" / "2026-09-05"
ASSETS = OUT / "ppt_assets"
REPLAY = ROOT / "results" / "real_data_replay" / "current" / "two_session_csv_robust_replay"
PPTX_PATH = OUT / "midterm_experiment_results.pptx"

NAVY = "0B3954"
BLUE = "2F6B9A"
ORANGE = "E98B2A"
INK = "1F2933"
MUTED = "607080"
GRID = "D9E1E8"
PALE_BLUE = "EAF2F8"
PALE_ORANGE = "FDF1E5"
PALE_GREY = "F3F5F7"
WHITE = "FFFFFF"
FONT = "Microsoft YaHei"


def setup_matplotlib() -> None:
    """配置中文字体和统一图表样式，避免导出的 PNG 出现中文方框。"""

    candidates = [
        "Noto Sans CJK SC",
        "Noto Sans CJK TC",
        "Microsoft YaHei",
        "DejaVu Sans",
    ]
    available = {item.name for item in font_manager.fontManager.ttflist}
    plt.rcParams["font.family"] = next((name for name in candidates if name in available), "DejaVu Sans")
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.facecolor"] = "white"
    plt.rcParams["axes.facecolor"] = "white"
    plt.rcParams["axes.edgecolor"] = "#9AA8B4"
    plt.rcParams["axes.labelcolor"] = f"#{INK}"
    plt.rcParams["xtick.color"] = f"#{MUTED}"
    plt.rcParams["ytick.color"] = f"#{MUTED}"
    plt.rcParams["grid.color"] = f"#{GRID}"


def save_session_chart() -> Path:
    """绘制 S1/S2 三个重复点位的主体 mean/P95；强异常数量另行标注。"""

    df = pd.read_csv(OUT / "real_position_session_summary.csv")
    pivot = df.pivot(index="session_point", columns="metric", values="error_cm")
    order = [
        "S1 · 1.803,1.68", "S2 · 1.803,1.68",
        "S1 · 4.5,3.36", "S2 · 4.5,3.36",
        "S1 · 8.116,5.04", "S2 · 8.116,5.04",
    ]
    pivot = pivot.loc[order]
    x = np.arange(len(order))
    width = 0.36
    fig, ax = plt.subplots(figsize=(11.6, 4.7), dpi=180)
    bars1 = ax.bar(x - width / 2, pivot["平均误差"], width, label="平均误差", color=f"#{BLUE}", edgecolor=f"#{NAVY}", linewidth=0.6)
    bars2 = ax.bar(x + width / 2, pivot["P95"], width, label="P95", color=f"#{ORANGE}", edgecolor="#A95E18", linewidth=0.6)
    ax.bar_label(bars1, fmt="%.2f", padding=3, fontsize=8)
    ax.bar_label(bars2, fmt="%.2f", padding=3, fontsize=8)
    labels = ["S1\n左下", "S2\n左下", "S1\n中心", "S2\n中心", "S1\n右上", "S2\n右上"]
    ax.set_xticks(x, labels)
    ax.set_ylabel("二维定位误差 / cm")
    ax.set_ylim(0, 15.2)
    ax.grid(axis="y", linestyle="--", linewidth=0.7, alpha=0.75)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, ncol=2, loc="upper left")
    ax.annotate("长尾显著恶化", xy=(5 + width / 2, pivot.loc[order[5], "P95"]), xytext=(4.2, 14.2),
                arrowprops={"arrowstyle": "->", "color": f"#{ORANGE}"}, color=f"#{ORANGE}", fontsize=10, fontweight="bold")
    fig.tight_layout()
    path = ASSETS / "01_session_position_comparison.png"
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def save_anomaly_chart() -> Path:
    """绘制两条真实尖峰事件附近的误差序列，直接比较原始与鲁棒后端。"""

    df = pd.read_csv(REPLAY / "replay_frame_results.csv")
    methods = ["position_reported", "LS_raw", "LS_causal_range_gate", "EKF_fixed_gate"]
    labels = {"position_reported": "原系统输出", "LS_raw": "原始 LS", "LS_causal_range_gate": "因果门限 LS", "EKF_fixed_gate": "门限 EKF"}
    styles = {
        "position_reported": (f"#{MUTED}", "--", "o"),
        "LS_raw": (f"#{ORANGE}", "-", "o"),
        "LS_causal_range_gate": (f"#{BLUE}", "-", "s"),
        "EKF_fixed_gate": (f"#{NAVY}", ":", "^")
    }
    panels = [
        ("S1", "8.116,5.04", 24, 35, "BS3: 33.565 ms", 29),
        ("S2", "1.803,1.68", 65, 75, "BS2: 25.482 ms", 70),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(11.8, 4.45), dpi=180)
    for ax, (session, point, lo, hi, event, event_cycle) in zip(axes, panels):
        q = df[(df["session_id"] == session) & (df["point_label"] == point) & df["method"].isin(methods)]
        q = q[q["polling_cycle"].between(lo, hi)]
        for method in methods:
            m = q[q["method"] == method].sort_values("polling_cycle")
            color, linestyle, marker = styles[method]
            ax.plot(m["polling_cycle"], 100 * m["error_m"], label=labels[method], color=color,
                    linestyle=linestyle, marker=marker, markersize=3.5, linewidth=1.7)
        ax.axvline(event_cycle, color=f"#{ORANGE}", linewidth=1, alpha=0.55)
        ax.text(event_cycle + 0.2, ax.get_ylim()[1] * 0.88, event, color=f"#{ORANGE}", fontsize=9, fontweight="bold")
        ax.set_title(f"{session} · 点位 ({point})", loc="left", fontsize=11, fontweight="bold", color=f"#{INK}")
        ax.set_xlabel("轮询周期")
        ax.set_ylabel("定位误差 / cm")
        ax.grid(axis="y", linestyle="--", linewidth=0.7, alpha=0.75)
        ax.spines[["top", "right"]].set_visible(False)
    handles, legend_labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, legend_labels, ncol=4, loc="upper center", bbox_to_anchor=(0.5, 1.02), frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    path = ASSETS / "02_real_anomaly_suppression.png"
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def save_method_chart() -> Path:
    """分别展示 P95 与最大风险，避免同轴时米级最大值压扁厘米级典型误差。"""

    df = pd.read_csv(OUT / "robust_method_macro_summary.csv")
    p95 = df[df["metric"] == "P95"].copy()
    order = ["因果测距门限 LS", "固定门限 EKF", "自适应门限 EKF", "Huber LS", "LOO LS", "原始 LS", "原始 EKF"]
    p95["method"] = pd.Categorical(p95["method"], order, ordered=True)
    p95 = p95.sort_values("method", ascending=False)
    y = np.arange(len(p95))
    colors = [f"#{BLUE}" if str(m) == "因果测距门限 LS" else f"#{PALE_BLUE}" for m in p95["method"]]
    fig, axes = plt.subplots(1, 2, figsize=(11.8, 4.6), dpi=180, gridspec_kw={"width_ratios": [1.05, 1]})
    axes[0].barh(y, p95["error_cm"], color=colors, edgecolor=f"#{BLUE}", linewidth=0.7)
    axes[0].set_yticks(y, p95["method"].astype(str))
    axes[0].set_xlabel("宏平均 P95 / cm")
    axes[0].set_xlim(0, 9.2)
    for yi, value in zip(y, p95["error_cm"]):
        axes[0].text(value + 0.1, yi, f"{value:.2f}", va="center", fontsize=8.5)
    axes[1].barh(y, p95["macro_max_cm"], color=[f"#{BLUE}" if str(m) in ("因果测距门限 LS", "固定门限 EKF", "自适应门限 EKF") else f"#{PALE_ORANGE}" for m in p95["method"]], edgecolor=f"#{ORANGE}", linewidth=0.7)
    axes[1].set_yticks(y, [])
    axes[1].set_xlabel("序列最大误差宏平均 / cm")
    axes[1].set_xlim(0, 73)
    for yi, value in zip(y, p95["macro_max_cm"]):
        axes[1].text(value + 0.8, yi, f"{value:.1f}", va="center", fontsize=8.5)
    axes[0].set_title("典型长尾", loc="left", fontsize=11, fontweight="bold")
    axes[1].set_title("最坏风险", loc="left", fontsize=11, fontweight="bold")
    for ax in axes:
        ax.grid(axis="x", linestyle="--", linewidth=0.7, alpha=0.75)
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.set_axisbelow(True)
    fig.tight_layout()
    path = ASSETS / "03_robust_method_comparison.png"
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def save_gate_chart() -> Path:
    """用同一门限横轴展示 P95 与有效率，突出精度—可用性权衡。"""

    df = pd.read_csv(OUT / "gate_sensitivity_summary.csv")
    fig, ax1 = plt.subplots(figsize=(11.4, 4.5), dpi=180)
    ax2 = ax1.twinx()
    ax1.plot(df["gate_cm"], df["macro_p95_cm"], color=f"#{BLUE}", marker="o", linewidth=2.2, label="宏 P95")
    ax2.plot(df["gate_cm"], df["valid_rate_pct"], color=f"#{ORANGE}", marker="s", linestyle="--", linewidth=2.0, label="有效率")
    for _, r in df.iterrows():
        ax1.text(r["gate_cm"], r["macro_p95_cm"] + 0.08, f'{r["macro_p95_cm"]:.2f}', ha="center", fontsize=8.5, color=f"#{BLUE}")
        ax2.text(r["gate_cm"], r["valid_rate_pct"] - 0.38, f'{r["valid_rate_pct"]:.2f}%', ha="center", fontsize=8, color=f"#{ORANGE}")
    ax1.axvspan(14, 21, color=f"#{PALE_BLUE}", alpha=0.75)
    ax1.set_xlabel("因果测距门限 / cm")
    ax1.set_ylabel("六序列宏平均 P95 / cm", color=f"#{BLUE}")
    ax2.set_ylabel("有效帧率 / %", color=f"#{ORANGE}")
    ax1.set_xticks(df["gate_cm"])
    ax1.set_ylim(5.7, 7.55)
    ax2.set_ylim(96.6, 100.5)
    ax1.grid(axis="y", linestyle="--", linewidth=0.7, alpha=0.75)
    ax1.spines["top"].set_visible(False)
    ax2.spines["top"].set_visible(False)
    lines = ax1.get_lines() + ax2.get_lines()
    ax1.legend(lines, [line.get_label() for line in lines], frameon=False, ncol=2, loc="lower right")
    fig.tight_layout()
    path = ASSETS / "04_gate_tradeoff.png"
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def save_dynamic_chart() -> Path:
    """选取四类动态轻量仿真条件，展示 EKF 并非在所有条件下都优于 LS。"""

    df = pd.read_csv(OUT / "dynamic_simulation_group_summary.csv")
    groups = ["nominal_realistic", "speed_sweep", "nlos_only_sweep", "combined_nlos_dropout"]
    names = {"nominal_realistic": "名义真实化", "speed_sweep": "速度扫描", "nlos_only_sweep": "仅 NLOS", "combined_nlos_dropout": "NLOS+丢包"}
    q = df[df["experiment_group"].isin(groups)].copy()
    pivot = q.pivot(index="experiment_group", columns="method", values="mean_error_cm").loc[groups]
    x = np.arange(len(groups))
    width = 0.36
    fig, ax = plt.subplots(figsize=(11.2, 4.35), dpi=180)
    b1 = ax.bar(x - width / 2, pivot["ls"], width, label="LS", color=f"#{PALE_BLUE}", edgecolor=f"#{BLUE}")
    b2 = ax.bar(x + width / 2, pivot["acoustic_ekf"], width, label="Acoustic EKF", color=f"#{BLUE}", edgecolor=f"#{NAVY}")
    ax.bar_label(b1, fmt="%.2f", padding=3, fontsize=8.5)
    ax.bar_label(b2, fmt="%.2f", padding=3, fontsize=8.5)
    ax.set_xticks(x, [names[g] for g in groups])
    ax.set_ylabel("组内平均定位误差 / cm")
    ax.set_ylim(0, 13.8)
    ax.grid(axis="y", linestyle="--", linewidth=0.7, alpha=0.75)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, ncol=2, loc="upper left")
    fig.tight_layout()
    path = ASSETS / "05_dynamic_simulation.png"
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def rgb(value: str) -> RGBColor:
    """把六位十六进制色值转换成 python-pptx 颜色对象。"""

    return RGBColor.from_string(value)


def add_text(slide, text: str, x: float, y: float, w: float, h: float, size: float = 18,
             color: str = INK, bold: bool = False, align=PP_ALIGN.LEFT,
             valign=MSO_ANCHOR.TOP, margin: float = 0.05):
    """添加统一字体文本框；尺寸单位为英寸，便于在 16:9 页面中人工核查。"""

    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = box.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.margin_left = frame.margin_right = Inches(margin)
    frame.margin_top = frame.margin_bottom = Inches(margin)
    frame.vertical_anchor = valign
    p = frame.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.name = FONT
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = rgb(color)
    return box


def add_title(slide, title: str, subtitle: str | None = None) -> None:
    """添加与旧组会材料一致的深蓝标题和可选灰色副标题。"""

    add_text(slide, title, 0.52, 0.22, 12.2, 0.52, 25, NAVY, True)
    line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.52), Inches(0.82), Inches(12.25), Inches(0.035))
    line.fill.solid(); line.fill.fore_color.rgb = rgb(BLUE); line.line.fill.background()
    if subtitle:
        add_text(slide, subtitle, 0.58, 0.88, 12.0, 0.36, 10.5, MUTED)


def add_footer(slide, number: int, source_text: str) -> None:
    """在每页底部写明数据来源和页码，确保截图后仍能回溯。"""

    add_text(slide, f"数据来源：{source_text}", 0.55, 7.13, 11.7, 0.22, 8.5, MUTED)
    add_text(slide, str(number), 12.35, 7.11, 0.4, 0.24, 9, MUTED, align=PP_ALIGN.RIGHT)


def add_bullet_list(slide, items: list[str], x: float, y: float, w: float, h: float,
                    size: float = 18, color: str = INK) -> None:
    """添加中文项目符号列表，并控制段间距防止投影时文字拥挤。"""

    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = box.text_frame
    frame.clear(); frame.word_wrap = True
    frame.margin_left = Inches(0.06); frame.margin_right = Inches(0.04)
    for idx, item in enumerate(items):
        p = frame.paragraphs[0] if idx == 0 else frame.add_paragraph()
        p.text = item
        p.level = 0
        p.font.name = FONT; p.font.size = Pt(size); p.font.color.rgb = rgb(color)
        p.space_after = Pt(10)
        p.text = "• " + item


def add_kpi(slide, x: float, y: float, w: float, title: str, value: str, note: str,
            fill: str = PALE_BLUE, accent: str = BLUE) -> None:
    """添加一张无阴影 KPI 卡片，用于突出少量可答辩的关键数字。"""

    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(1.22))
    shape.fill.solid(); shape.fill.fore_color.rgb = rgb(fill)
    shape.line.color.rgb = rgb(accent); shape.line.width = Pt(1)
    add_text(slide, title, x + 0.16, y + 0.12, w - 0.32, 0.25, 10.5, MUTED, True)
    add_text(slide, value, x + 0.16, y + 0.38, w - 0.32, 0.44, 24, accent, True)
    add_text(slide, note, x + 0.16, y + 0.88, w - 0.32, 0.22, 8.5, MUTED)


def add_image(slide, path: Path, x: float, y: float, w: float, h: float) -> None:
    """按固定框放置已经 QA 的静态图，避免 PowerPoint 自动重排图表元素。"""

    slide.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(w), Inches(h))


def add_stage_row(slide, y: float, label: str, status: str, done: str, next_step: str,
                  fill: str, accent: str) -> None:
    """绘制证据层进度行；状态是阶段判断，不伪造缺少定义的百分比完成度。"""

    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.72), Inches(y), Inches(11.9), Inches(1.12))
    shape.fill.solid(); shape.fill.fore_color.rgb = rgb(fill)
    shape.line.color.rgb = rgb(accent); shape.line.width = Pt(0.8)
    add_text(slide, label, 0.92, y + 0.13, 2.0, 0.3, 15, accent, True)
    add_text(slide, status, 0.92, y + 0.53, 2.0, 0.25, 10.5, MUTED, True)
    add_text(slide, done, 3.0, y + 0.13, 4.8, 0.75, 12.5, INK)
    add_text(slide, "下一关口：" + next_step, 8.0, y + 0.13, 4.35, 0.75, 11.5, MUTED)


def build_presentation(charts: dict[str, Path]) -> None:
    """构建 9 页中期 PPT；每页只保留一个主要问题和一个清晰结论。"""

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # 1. 封面
    slide = prs.slides.add_slide(blank)
    band = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, Inches(1.02))
    band.fill.solid(); band.fill.fore_color.rgb = rgb(NAVY); band.line.fill.background()
    add_text(slide, "声学定位项目中期实验成果", 0.78, 1.58, 11.8, 0.78, 31, NAVY, True)
    add_text(slide, "两轮真实静态数据 · 鲁棒 LS/EKF replay · 动态仿真与节点实现", 0.82, 2.45, 11.6, 0.52, 18, INK)
    add_text(slide, "核心进展：从“仿真可行”推进到“真实异常链可复现、可重放、可对比”", 0.82, 3.28, 11.55, 0.66, 21, BLUE, True)
    add_text(slide, "数据日期：S1 2026-07-31；S2 2026-08-06\n汇报整理日期：2026-09-05", 0.84, 5.18, 5.7, 0.75, 13, MUTED)
    add_text(slide, "实验边界\n真实静态 ≠ 动态实车\n仿真精度 ≠ 硬件精度", 8.35, 4.72, 3.75, 1.16, 15, ORANGE, True, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE)
    add_footer(slide, 1, "项目 current 结果目录")

    # 2. 一页结论
    slide = prs.slides.add_slide(blank)
    add_title(slide, "中期结论：算法与离线证据链已形成，尚未完成动态真机定型")
    add_kpi(slide, 0.65, 1.13, 2.35, "真实重复采集", "2 sessions", "3 个重复静态点")
    add_kpi(slide, 3.16, 1.13, 2.35, "平衡基线", "P95 7.09 cm", "因果门限 LS，gate=0.20 m")
    add_kpi(slide, 5.67, 1.13, 2.35, "探索最低", "P95 6.16 cm", "gate=0.15 m，待 Session C")
    add_kpi(slide, 8.18, 1.13, 2.35, "真实强异常", "2 类事件", "持续偏移 + 单次尖峰", PALE_ORANGE, ORANGE)
    add_kpi(slide, 10.69, 1.13, 2.0, "实现验证", "6 组通过", "C 测试/诊断")
    add_text(slide, "已经能回答", 0.75, 2.75, 2.2, 0.35, 17, NAVY, True)
    add_bullet_list(slide, [
        "单基站 TOF 异常会导致多边定位米级跳变",
        "因果测距门限能稳定压制瞬时尖峰",
        "四基站下 Huber/LOO 存在几何歧义风险",
    ], 0.78, 3.15, 5.8, 2.5, 17)
    add_text(slide, "还不能回答", 6.86, 2.75, 2.2, 0.35, 17, ORANGE, True)
    add_bullet_list(slide, [
        "生产门限是否能跨 Session 泛化",
        "动态小车中 EKF 是否优于 LS",
        "持续偏差究竟来自声速、通道延迟还是多径",
    ], 6.89, 3.15, 5.55, 2.5, 17)
    add_footer(slide, 2, "中期汇总 CSV、两轮 replay 报告、C 测试日志")

    # 3. 跨 session 主分布
    slide = prs.slides.add_slide(blank)
    add_title(slide, "两轮真实定位：中心/左下改善，右上点出现明显长尾", "稳定段主分布；>0.5 m 输出单独计数，未删除原始行")
    add_image(slide, charts["session"], 0.58, 1.25, 8.95, 4.95)
    add_text(slide, "关键读数", 9.72, 1.42, 2.6, 0.34, 16, NAVY, True)
    add_bullet_list(slide, [
        "中心点：mean 2.37 → 1.37 cm；P95 3.41 → 2.14 cm",
        "左下点：mean 2.81 → 1.30 cm；但 S2 有 4 条 >0.5 m 输出",
        "右上点：mean 3.59 → 3.24 cm；P95 4.06 → 12.64 cm",
    ], 9.68, 1.85, 3.0, 3.15, 13.5)
    add_text(slide, "结论：只看平均误差会掩盖持续性测距偏移。", 9.77, 5.42, 2.75, 0.62, 14, ORANGE, True)
    add_footer(slide, 3, "position_session_comparison.csv")

    # 4. 异常事件
    slide = prs.slides.add_slide(blank)
    add_title(slide, "两条真实异常链：原始输出米级跳变，门限后端保持厘米级", "横轴为异常附近轮询周期；纵轴为二维定位误差")
    add_image(slide, charts["anomaly"], 0.65, 1.25, 12.05, 4.75)
    add_text(slide, "S1 右上：LS_raw max 84.49 cm → 因果门限 LS max 13.45 cm", 0.82, 6.14, 5.9, 0.45, 14.5, BLUE, True)
    add_text(slide, "S2 左下：LS_raw max 260.97 cm → 因果门限 LS max 11.50 cm", 6.75, 6.14, 5.75, 0.45, 14.5, BLUE, True)
    add_footer(slide, 4, "replay_frame_results.csv；典型事件 BS3=33.565 ms、BS2=25.482 ms")

    # 5. 方法对比
    slide = prs.slides.add_slide(blank)
    add_title(slide, "鲁棒方法对比：P95 接近，但最坏风险差异巨大", "6 个 session×点位等权宏平均；默认 gate=0.20 m")
    add_image(slide, charts["methods"], 0.62, 1.2, 9.2, 5.15)
    add_text(slide, "为什么选择因果门限作为基线", 9.92, 1.52, 2.7, 0.58, 15.5, NAVY, True)
    add_bullet_list(slide, [
        "宏 mean 最低：4.92 cm",
        "宏 P95 最低：7.09 cm",
        "最大误差宏平均：12.56 cm",
        "有效率：99.54%",
    ], 9.95, 2.16, 2.5, 2.0, 13.5)
    add_text(slide, "Huber/LOO 虽然 P95 接近，但最大风险仍约 64–67 cm。", 9.98, 4.65, 2.45, 0.88, 13.5, ORANGE, True)
    add_footer(slide, 5, "method_summary_by_session_point.csv")

    # 6. 门限权衡
    slide = prs.slides.add_slide(blank)
    add_title(slide, "门限选择存在精度—有效率权衡，当前只能给出候选", "同一 S1/S2 数据选参；尚无独立测试 session")
    add_image(slide, charts["gate"], 0.65, 1.26, 9.25, 4.9)
    add_text(slide, "0.15 m", 10.05, 1.55, 1.8, 0.42, 22, BLUE, True)
    add_text(slide, "宏 P95 6.16 cm\n有效率 97.49%\n探索性最低", 10.05, 2.03, 2.2, 1.2, 14, INK)
    add_text(slide, "0.20 m", 10.05, 3.65, 1.8, 0.42, 22, ORANGE, True)
    add_text(slide, "宏 P95 7.09 cm\n有效率 99.54%\n平衡基线", 10.05, 4.13, 2.2, 1.2, 14, INK)
    add_text(slide, "生产采用条件：冻结参数后由 Session C 盲测。", 9.98, 5.7, 2.5, 0.62, 13.5, ORANGE, True)
    add_footer(slide, 6, "gate_threshold_sweep.csv")

    # 7. 仿真进展
    slide = prs.slides.add_slide(blank)
    add_title(slide, "动态轻量仿真：EKF 对 NLOS 有收益，但高速/轮询下不总优于 LS", "72 条方法结果；几何真值与误差注入仿真，不代表真机精度")
    add_image(slide, charts["dynamic"], 0.65, 1.25, 8.9, 4.85)
    add_text(slide, "阶段价值", 9.75, 1.58, 2.2, 0.4, 16, NAVY, True)
    add_bullet_list(slide, [
        "覆盖速度、轮询、延迟、NLOS、dropout",
        "名义条件：EKF 0.74 cm，LS 0.97 cm",
        "NLOS-only：EKF 5.31 cm，LS 8.81 cm",
        "速度扫描平均：EKF 1.25 cm，LS 0.96 cm",
    ], 9.73, 2.05, 2.65, 2.7, 13)
    add_text(slide, "下一步必须用动态外部真值验证滞后与失锁。", 9.78, 5.15, 2.55, 0.72, 13.5, ORANGE, True)
    add_footer(slide, 7, "dynamic_cart_acoustic_factor_sweeps/20260704_163114/batch_summary.csv")

    # 8. 四层进度
    slide = prs.slides.add_slide(blank)
    add_title(slide, "项目进度按证据层拆分：不能用一个“系统精度”概括")
    add_stage_row(slide, 1.15, "波形级声学仿真", "已形成基线", "GCC-PHAT/SRP-PHAT、RIR/AWGN、轨迹和 200 帧长跑", "真实多通道音频闭环", PALE_BLUE, BLUE)
    add_stage_row(slide, 2.45, "动态轻量仿真", "已完成扫参", "72 条结果，覆盖速度、轮询、延迟、NLOS、dropout", "动态小车 ≥10 Hz 外部真值", PALE_BLUE, BLUE)
    add_stage_row(slide, 3.75, "真实静态定位", "鲁棒性验证中", "旧 5 点 + 新 3 点×2 session；LS/Huber/LOO/EKF replay", "Session C + 20–30 点空间覆盖", PALE_ORANGE, ORANGE)
    add_stage_row(slide, 5.05, "节点侧 C 实现", "模块测试通过", "height-aware LS、时序约束、三站降级；6 组测试/诊断", "真实 LoRa/BSP 接入与真机回归", PALE_GREY, NAVY)
    add_footer(slide, 8, "progress_matrix.csv、模块 README、实验结果目录")

    # 9. 下一阶段
    slide = prs.slides.add_slide(blank)
    add_title(slide, "下一阶段：用独立数据把探索性结论升级为可采用结论")
    steps = [
        ("01", "冻结 replay 参数", "预先固定 0.15/0.20 m 候选、EKF 参数和评价脚本"),
        ("02", "Session C 盲测", "同三点复测，并扩展到 20–30 个静态点"),
        ("03", "拆分持续偏差", "同步记录温湿度、raw/compensated TOF、通道 offset"),
        ("04", "动态真实验证", "外部真值 ≥10 Hz，至少 3–5 次重复，报告延迟与失锁"),
        ("05", "真机闭环", "接入真实 BSP/LoRa，配置实测 tag_z，执行整机回归"),
    ]
    for i, (num, title, desc) in enumerate(steps):
        y = 1.2 + i * 1.05
        circle = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(0.8), Inches(y), Inches(0.62), Inches(0.62))
        circle.fill.solid(); circle.fill.fore_color.rgb = rgb(BLUE if i < 2 else NAVY); circle.line.fill.background()
        add_text(slide, num, 0.82, y + 0.12, 0.58, 0.3, 12, WHITE, True, align=PP_ALIGN.CENTER)
        add_text(slide, title, 1.68, y - 0.02, 2.45, 0.4, 17, NAVY, True)
        add_text(slide, desc, 4.05, y - 0.02, 7.9, 0.58, 14, INK)
    add_text(slide, "建议中期答辩表述", 0.82, 6.48, 2.3, 0.35, 15, ORANGE, True)
    add_text(slide, "已形成真实异常识别与鲁棒 replay 证据链；下一里程碑是独立 Session C 和动态真机验证。", 3.15, 6.43, 9.1, 0.48, 15, INK, True)
    add_footer(slide, 9, "本次中期实验整理与下一阶段采集计划")

    prs.save(PPTX_PATH)


def main() -> None:
    """生成全部图表和 PPT，并通过重新打开文件进行结构级完整性检查。"""

    ASSETS.mkdir(parents=True, exist_ok=True)
    setup_matplotlib()
    charts = {
        "session": save_session_chart(),
        "anomaly": save_anomaly_chart(),
        "methods": save_method_chart(),
        "gate": save_gate_chart(),
        "dynamic": save_dynamic_chart(),
    }
    build_presentation(charts)
    # 重新解析输出，确保 zip/XML 结构可读、页数与计划一致；视觉 QA 另检查 PNG。
    check = Presentation(PPTX_PATH)
    if len(check.slides) != 9:
        raise RuntimeError(f"PPT 页数异常：期望 9，实际 {len(check.slides)}")
    print(f"已生成：{PPTX_PATH}")
    print(f"页数：{len(check.slides)}；图表：{len(charts)}")


if __name__ == "__main__":
    main()
