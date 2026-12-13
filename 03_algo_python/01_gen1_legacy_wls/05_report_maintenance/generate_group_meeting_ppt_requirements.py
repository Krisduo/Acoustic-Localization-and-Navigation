#!/usr/bin/env python3
"""Generate the requirement-driven group meeting PPT.

This builds on scripts/generate_group_meeting_ppt.py but creates the full
logic-oriented 26-slide deck requested in PPT_GROUP_MEETING_REQUIREMENTS.md.
It only reads experiment files and writes new presentation/outline assets.
"""

from __future__ import annotations

import csv
import importlib.util
import math
import os
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape


ROOT = Path(".").resolve()
# 维护脚本、输入索引和组会输出分别使用新的代码/文档/报告分区。
BASE_SCRIPT = ROOT / "code/maintenance/generate_group_meeting_ppt.py"
PPTX_OUT = ROOT / "reports/meetings/group_meeting_tracking5_requirements_2026-06-30.pptx"
OUTLINE_OUT = ROOT / "reports/meetings/group_meeting_tracking5_requirements_2026-06-30_outline.md"
ASSET_DIR = ROOT / "reports/meetings/requirements_assets"


def load_base():
    spec = importlib.util.spec_from_file_location("base_ppt", BASE_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import {BASE_SCRIPT}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


base = load_base()


def safe_float(value) -> float:
    try:
        if value in (None, "", "nan", "UNKNOWN"):
            return math.nan
        return float(value)
    except Exception:
        return math.nan


def mm(value) -> str:
    v = safe_float(value)
    return "N/A" if not math.isfinite(v) else f"{v * 1000:.2f} mm"


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def first_row(path: str) -> dict[str, str]:
    rows = read_csv(ROOT / path)
    return rows[0] if rows else {}


def find_row(rows: list[dict[str, str]], token: str, status: str | None = None) -> dict[str, str]:
    for row in rows:
        if token in " ".join(row.values()) and (status is None or row.get("status") == status):
            return row
    return {}


def footer(source: str, sid: int = 90) -> str:
    return base.textbox_xml(sid, base.emu(0.45), base.emu(7.15 - 0.45), base.emu(12.2), base.emu(0.28), [f"数据来源：{source}"], size=8, color="6b7280")


def purpose(text: str, sid: int = 20) -> str:
    return base.rect_xml(sid, base.emu(0.55), base.emu(0.92), base.emu(3.8), base.emu(0.64), fill="e7f0ff", line="5b8def") + base.textbox_xml(sid + 1, base.emu(0.72), base.emu(1.06), base.emu(3.45), base.emu(0.34), [f"目的：{text}"], size=12, bold_first=True, color="0b3954")


def conclusion(text: str, sid: int = 30) -> str:
    return base.rect_xml(sid, base.emu(0.55), base.emu(5.75), base.emu(12.15), base.emu(0.68), fill="e8f7ee", line="24a148") + base.textbox_xml(sid + 1, base.emu(0.75), base.emu(5.9), base.emu(11.65), base.emu(0.36), [f"本页结论：{text}"], size=13, bold_first=True, color="126b3a")


def issue(text: str, x=8.7, y=0.92, w=4.0, sid: int = 40) -> str:
    return base.rect_xml(sid, base.emu(x), base.emu(y), base.emu(w), base.emu(0.64), fill="fff1e6", line="ff9f1c") + base.textbox_xml(sid + 1, base.emu(x + 0.17), base.emu(y + 0.14), base.emu(w - 0.32), base.emu(0.34), [f"问题：{text}"], size=12, bold_first=True, color="9a3412")


def pic(path: str | Path, x: float, y: float, w: float, h: float):
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    return base.Pic(p, x, y, w, h) if p.exists() else None


def slide(title: str, elements: list[str], pictures: list, source: str, note: str = ""):
    elements = elements + [footer(source)]
    return base.Slide(title, elements, [p for p in pictures if p is not None], notes=f"{note}\n数据来源：{source}".strip())


def make_simple_flow_asset() -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    stages = [
        "legacy\nGCC/SRP", "ring9\n+ chirp", "TOF\nranging", "fusion4\nstatic",
        "tracking5\ndynamic", "TOF\nhybrid", "DOA\nmf_peak", "offset\n-38", "EKF\nfix", "validation"
    ]
    fig, ax = plt.subplots(figsize=(11, 3), dpi=180)
    ax.axis("off")
    xs = [i for i in range(len(stages))]
    for i, (x, label) in enumerate(zip(xs, stages)):
        color = "#e7f0ff" if i < 4 else "#e8f7ee" if i >= 5 else "#fff1e6"
        ax.text(x, 0.5, label, ha="center", va="center", fontsize=9,
                bbox=dict(boxstyle="round,pad=0.4", facecolor=color, edgecolor="#2f6f9f"))
        if i < len(stages) - 1:
            ax.annotate("", xy=(x + 0.62, 0.5), xytext=(x + 0.38, 0.5), arrowprops=dict(arrowstyle="->", color="#475569"))
    ax.set_xlim(-0.7, len(stages) - 0.3)
    ax.set_ylim(0, 1)
    out = ASSET_DIR / "technical_roadmap.png"
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    return out


def make_ablation_asset(rows: list[dict[str, str]]) -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    labels = ["range-only", "range+bearing all"]
    val50 = find_row(rows, "tag-val50", status="current")
    values = [safe_float(val50.get("range_only_mean_m")), safe_float(val50.get("range_bearing_all_mean_m"))]
    fig, ax = plt.subplots(figsize=(7, 3.6), dpi=180)
    bars = ax.bar(labels, [v * 1000 for v in values], color=["#24a148", "#e76f51"])
    ax.set_ylabel("mean error (mm)")
    ax.set_title("Ablation: unfiltered bearing degrades localization")
    ax.grid(axis="y", alpha=0.25)
    for b, v in zip(bars, values):
        ax.text(b.get_x() + b.get_width()/2, b.get_height(), f"{v*1000:.1f}", ha="center", va="bottom", fontsize=9)
    out = ASSET_DIR / "chart_range_bearing_ablation.png"
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    return out


def make_noise_asset() -> Path:
    rows = read_csv(ROOT / "outputs/greenhouse_noise/results.csv")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    vals: dict[str, list[float]] = {}
    for r in rows:
        nt = r.get("noise_type", "unknown")
        err = safe_float(r.get("tof_doa_error_m") or r.get("error_m") or r.get("range_error_m"))
        if math.isfinite(err):
            vals.setdefault(nt, []).append(err)
    if not vals:
        # fallback placeholder from existing output figure if no numeric schema fits
        return ROOT / "outputs/greenhouse_noise/fig_noise_type_error_bar.png"
    labels = sorted(vals)
    means = [sum(vals[k]) / len(vals[k]) * 1000 for k in labels]
    fig, ax = plt.subplots(figsize=(7, 3.6), dpi=180)
    ax.bar(labels, means, color="#0077b6")
    ax.set_ylabel("mean error (mm)")
    ax.set_title("Greenhouse noise case summary")
    ax.grid(axis="y", alpha=0.25)
    out = ASSET_DIR / "chart_greenhouse_noise.png"
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    return out


def add_notes_to_pptx(pptx_path: Path, slides: list) -> None:
    """Inject minimal notes slides into an existing pptx."""
    tmp = pptx_path.with_suffix(".tmp.pptx")
    with zipfile.ZipFile(pptx_path, "r") as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        names = set(zin.namelist())
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                text = data.decode("utf-8")
                insert = "".join(
                    f'<Override PartName="/ppt/notesSlides/notesSlide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>'
                    for i in range(1, len(slides) + 1)
                )
                text = text.replace("</Types>", insert + "</Types>")
                data = text.encode("utf-8")
            elif item.filename.startswith("ppt/slides/_rels/slide") and item.filename.endswith(".xml.rels"):
                idx = item.filename.split("slide", 1)[1].split(".xml", 1)[0]
                text = data.decode("utf-8").replace(
                    "</Relationships>",
                    f'<Relationship Id="rIdNotes" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{idx}.xml"/></Relationships>',
                )
                data = text.encode("utf-8")
            zout.writestr(item, data)
        for i, s in enumerate(slides, start=1):
            note = escape(s.notes or "")
            notes_xml = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:notes xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
 xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>
<p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="685800" y="685800"/><a:ext cx="5486400" cy="4114800"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr><p:txBody><a:bodyPr wrap="square"/><a:lstStyle/><a:p><a:r><a:rPr lang="zh-CN" sz="1200"/><a:t>{note}</a:t></a:r></a:p></p:txBody></p:sp>
</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>'''
            rels_xml = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{i}.xml"/>
</Relationships>'''
            zout.writestr(f"ppt/notesSlides/notesSlide{i}.xml", notes_xml)
            zout.writestr(f"ppt/notesSlides/_rels/notesSlide{i}.xml.rels", rels_xml)
    tmp.replace(pptx_path)


def build_slides(rows: list[dict[str, str]]) -> list:
    # Ensure reusable charts from the previous generator exist.
    base.OUT_DIR = ROOT / "reports/meetings/assets"
    base.OUT_DIR.mkdir(exist_ok=True)
    assets = base.ensure_assets(rows)
    roadmap = make_simple_flow_asset()
    ablation = make_ablation_asset(rows)
    noise = make_noise_asset()

    longrun = find_row(rows, "tag-longrun200", status="current")
    val50 = find_row(rows, "tag-val50", status="current")
    speed05 = find_row(rows, "tag-speed-v0p5", status="current")
    speed15 = find_row(rows, "tag-speed-v1p5", status="current")
    speed30 = find_row(rows, "tag-speed-v3p0", status="current")
    traj_line = find_row(rows, "tag-traj-line", status="current")
    traj_rect = find_row(rows, "tag-traj-rectangle", status="current")
    traj_s = find_row(rows, "tag-traj-scurve", status="current")
    old_bad = find_row(rows, "0.787199")
    obsfix = find_row(rows, "0.179248")
    doafix = find_row(rows, "0.088736")
    off38 = find_row(rows, "0.002250")
    old_ekf = find_row(rows, "old-ekf-bad")

    slides = []
    add = slides.append

    add(slide("主动超声 ring9 / four-ring9 声学定位仿真阶段性进展",
        [
            base.textbox_xml(10, base.emu(0.7), base.emu(1.25), base.emu(11.8), base.emu(0.9),
                             ["从静态 TOF/DOA 验证到 tracking5 动态定位"], size=25, bold_first=True, color="0b3954"),
            base.bullets_xml(11, base.emu(0.9), base.emu(2.3), base.emu(11.4), base.emu(2.7), [
                "目标场景：温室/大棚移动平台声学定位",
                "核心链路：ring9 模组、主动超声 chirp、TOF ranging、DOA 诊断、4 anchor tracking",
                "当前主结果：calibrated 4-anchor TOF range-only + EKF tracking",
            ], size=22),
            conclusion("当前阶段重点是把仿真链路做成可复现、可诊断、可扩展的实验系统。"),
        ], [], "PPT_GROUP_MEETING_REQUIREMENTS.md；experiment_index.csv", "封面与主题设定"))

    add(slide("研究目标与系统设定",
        [
            purpose("构建面向大棚移动平台的主动超声定位仿真链路"),
            base.bullets_xml(12, base.emu(0.75), base.emu(1.78), base.emu(6.0), base.emu(3.8), [
                "单模组：直径 2 cm ring9 硅麦圆阵，中间超声换能器",
                "完整系统：4 个固定 anchor + 1 个移动 tag",
                "信号：23-27 kHz LFM chirp，fs = 192 kHz",
                "目标：逐帧估计 tag 位置并输出 raw / EKF 轨迹",
            ], size=20),
            conclusion("系统定义已经从单文件 GCC/SRP baseline 升级为 anchor-tag 动态定位仿真。"),
        ], [pic("results/acoustic_simulation/current/20260630_0125__tracking5__traj-rectangle__T-20s__N-200__rt035__snr20__noise-awgn__tof-hybrid_off-38__doa-mfpeak_spherical__main-unknown__ekf-fixv2__tag-longrun200/anchor_layout.png", 7.05, 1.25, 5.55, 4.55)],
        "README.md；results/acoustic_simulation/current/...tag-longrun200/anchor_layout.png"))

    add(slide("总技术路线图",
        [
            purpose("说明实验不是按日期推进，而是按问题驱动逐步收敛"),
            conclusion("技术路线从 baseline 验证逐步收敛到 tracking5 毫米级 range-only 主结果。"),
        ], [base.Pic(roadmap, 0.7, 1.85, 12.0, 2.6), base.Pic(assets["method_evolution"], 2.0, 4.15, 9.2, 2.0)],
        "PPT_GROUP_MEETING_REQUIREMENTS.md；experiment_report_*.md；experiment_index.csv"))

    stage_data = [
        ("legacy GCC/SRP baseline 回归", "确认旧脚本仍可运行，保留 GCC-PHAT + SRP-PHAT baseline", "square4/旧 single mode；输出 layout/waveform/GCC/SRP/metrics", "SRP 只是 baseline，不再称为测距误差", "旧链路可回归，为后续 ring9/TOF 改造提供安全垫", ["out_check_legacy/01_room_layout.png", "out_check_legacy/03_gcc_phat_curves.png"], "out_check_legacy/metrics_single.csv；reports/daily/experiment_report_2026-06-25.md"),
        ("ring9 几何与 ultrasonic chirp 验证", "验证 spacing=0.02 表示 ring diameter，9 麦克风均匀圆周", "ring9；diameter=2 cm；fs=192 kHz；23-27 kHz chirp", "紧凑阵列 TDOA 很小，GCC 曲线需要谨慎解释", "ring9 生成 36 对 mic pair，几何和超声信号链路可运行", ["out_ring9_geometry/01_room_layout.png", "out_ring9_ultrasonic/02_multichannel_waveform.png"], "out_ring9_geometry/metrics_single.csv；out_ring9_ultrasonic/metrics_single.csv"),
        ("单 ring9 DOA 验证", "验证单个 ring9 模组是否可提供方位估计", "ring9 + GCC/DOA response；true azimuth 约 26.565°", "GCC-PHAT 方位响应存在多峰，后续不能直接盲信 DOA", "DOA 可以作为诊断量，但需要更强的 peak 选择和置信度", ["out_ring9_doa_debug/05_doa_response.png", "out_ring9_doa_debug/03_gcc_phat_curves.png"], "out_ring9_doa_debug/metrics_single.csv；reports/daily/experiment_report_2026-06-25.md"),
        ("active chirp + matched-filter TOF ranging", "验证主动 chirp + matched filter 是否能测距", "tag 主动发射；matched filter 检测 peak；保存 TOF 图", "TOF peak 定义会引入固定系统偏差", "主动 TOF 是后续主定位信息源，但必须做 offset calibration", ["out_ring9_tof_debug/06_matched_filter_example.png", "outputs/tof_ranging/fig_range_true_vs_est.png"], "out_ring9_tof_debug/metrics_single.csv；outputs/tof_ranging/results.csv"),
        ("four-ring9 静态融合验证", "把单模组扩展到 4 模组，比较 TOF-only/DOA-only/TOF+DOA", "4 模组 0.5m x 0.4m；intra-module pair=144", "全局 36 麦 pair=630 太慢，批量实验必须避免 legacy 全流程", "fusion4 验证了静态多 anchor 融合接口，但仍需要工程化加速", ["out_four_ring9_fusion_debug/fusion_layout.png", "out_fusion4_5cases/fig_method_comparison.png"], "out_four_ring9_fusion_debug/metrics_single.csv；out_fusion4_5cases/results.csv"),
        ("温室噪声链路验证", "验证噪声类型接口，为真实大棚噪声扩展做准备", "awgn / fan / wind / pump 设计；SNR 控制整体强度", "真实温室噪声尚未完成完整矩阵验证", "噪声接口已打通，下一步需系统跑 fan/wind/pump noise matrix", ["outputs/greenhouse_noise/fig_noise_type_error_bar.png", "outputs/greenhouse_noise/fig_failure_rate.png"], "outputs/greenhouse_noise/results.csv；reports/daily/experiment_report_2026-06-25.md"),
    ]
    for title, obj, plan, problem, concl, imgs, src in stage_data:
        add(slide(title, [
            purpose(obj), issue(problem),
            base.bullets_xml(50, base.emu(0.7), base.emu(1.78), base.emu(5.65), base.emu(3.55), [f"实验方案：{plan}", "关键输出：图像、CSV 指标、诊断列", "推动下一阶段：把可跑通的模块接入更轻量的批量实验"], size=18),
            conclusion(concl),
        ], [pic(imgs[0], 6.7, 1.72, 2.95, 3.5), pic(imgs[1], 9.75, 1.72, 2.95, 3.5)], src))

    add(slide("fusion4 加速与工程化",
        [
            purpose("让静态四模组实验从可运行变成可批量运行"),
            issue("原 fusion4 每个 case 仍走完整 legacy GCC/SRP，慢且无进度"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.78), base.emu(5.9), base.emu(3.6), [
                "新增 run_fusion4_case，默认跳过 full GCC curves 和 SRP grid",
                "增加 --smoke、--max-cases、--progress-every、results_partial.csv",
                "pair-mode 默认 intra_module，共 144 pair，避免 630 pair 全局爆炸",
                "legacy GCC/SRP 仍可用作调试开关",
            ], size=18),
            conclusion("fusion4 从算法验证脚本变成了可控批量实验入口。"),
        ], [pic("out_fusion4_50cases/fig_error_cdf.png", 7.0, 1.65, 5.4, 3.8)], "reports/daily/experiment_report_2026-06-26.md；out_fusion4_50cases/results.csv"))

    add(slide("TOF offset calibration",
        [
            purpose("分离 matched-filter 固定延迟与随机误差"),
            issue("fusion4 中 range_error_mean_m 固定约 0.07263 m，对应约 40.7 samples"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.78), base.emu(5.9), base.emu(3.5), [
                "新增 --tof-offset-s / --tof-offset-samples / --auto-tof-offset",
                "保存 raw/corrected range error 与 offset samples",
                "tracking5 后续确认 -38 samples 是正确校准符号",
            ], size=18),
            conclusion("TOF 误差主要剩固定 bias，必须作为标定项处理。"),
        ], [pic("out_fusion4_5cases_tofcal/fig_method_comparison.png", 7.0, 1.6, 5.4, 3.9)], "reports/daily/experiment_report_2026-06-26.md；out_fusion4_5cases_tofcal/results.csv；results/acoustic_simulation/archive/...off-38"))

    add(slide("lambda_doa 权重扫描",
        [
            purpose("判断 TOF+DOA fusion 中 DOA 权重是否合适"),
            issue("DOA-only 有时很好、有时很差，固定 lambda_doa 不稳定"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.78), base.emu(5.9), base.emu(3.5), [
                "同一个 case 只跑一次 room simulation / TOF / DOA",
                "对 lambda_doa = 0,0.01,0.05,0.1,0.5,1,5,10 重复优化",
                "输出 fig_lambda_doa_sweep.png 和 lambda_doa 列",
            ], size=18),
            conclusion("不能让不可靠 DOA bearing 自动接管主结果，必须先做可靠性门控。"),
        ], [pic("out_fusion4_lambda_sweep/fig_lambda_doa_sweep.png", 7.0, 1.6, 5.4, 3.9)], "reports/daily/experiment_report_2026-06-26.md；out_fusion4_lambda_sweep/results.csv"))

    add(slide("转向 tracking5 动态定位",
        [
            purpose("从 fusion4 静态点定位升级为 4 anchor + 1 tag 动态轨迹定位"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.65), base.emu(5.8), base.emu(3.8), [
                "支持 line / rectangle / circle / s_curve 轨迹",
                "每帧 tag 发射 chirp，4 anchor 接收",
                "输出 TOF-only、DOA-only、range+bearing、EKF",
                "每帧增量保存 results_partial.csv",
            ], size=18),
            conclusion("tracking5 建立了动态 anchor-tag 实验主线。"),
        ], [pic("results/acoustic_simulation/archive/20260627_2023__tracking5__traj-rectangle__T-UNKs__N-20__rt035__snr20__noise-awgn__tof-unknown_off0__doa-unknown_unknown__main-unknown__ekf-none__tag-manual-review/tracking_trajectory.png", 7.0, 1.55, 5.4, 3.9)], "reports/daily/experiment_report_2026-06-27.md；results/acoustic_simulation/archive/...raw0.787/results.csv"))

    add(slide("tracking5 初始失效诊断",
        [
            purpose("定位 raw TOF+DOA fusion 误差 0.77 m 的根因"),
            issue(f"raw mean={mm(old_bad.get('raw_mean_m'))}，EKF mean={mm(old_bad.get('ekf_mean_m'))}，valid_anchor_count 低"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.8), base.emu(5.9), base.emu(3.45), [
                "range_error_mean_m 大，azimuth_error_mean_deg 仍约 33°",
                "EKF 有数值但明显劣于 raw，说明后端不能修复坏观测",
                "需要逐 anchor debug，而不是扩大矩阵",
            ], size=18),
            conclusion("主要问题在 anchor-level TOF/DOA observation extraction。"),
        ], [pic("results/acoustic_simulation/archive/20260627_2023__tracking5__traj-rectangle__T-UNKs__N-20__rt035__snr20__noise-awgn__tof-unknown_off0__doa-unknown_unknown__main-unknown__ekf-none__tag-manual-review/tracking_error_vs_time.png", 7.0, 1.6, 5.4, 3.9)], "reports/daily/experiment_report_2026-06-27.md；results/acoustic_simulation/archive/...raw0.787/results.csv"))

    add(slide("角度误差口径与逐 anchor debug",
        [
            purpose("确认 DOA 异常不是 0/360 wrap 造成，并定位坏 anchor"),
            issue("azimuth_error_max_deg 可接近 177°，说明存在真实错峰/反峰"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.8), base.emu(5.9), base.emu(3.4), [
                "统一 angular_error_deg = abs((est-true+180)%360-180)",
                "增加 debug_frame_*_matched_filter.png 和 doa_response.png",
                "debug_anchor_table.csv 输出每 anchor rejected_reason",
            ], size=18),
            conclusion("角度 wrap 已排除，后续必须修 TOF/DOA peak extraction。"),
        ], [pic("results/acoustic_simulation/archive/20260627_2054__tracking5__traj-rectangle__T-UNKs__N-20__rt035__snr20__noise-awgn__tof-unknown_off0__doa-unknown_unknown__main-unknown__ekf-none__tag-manual-review/debug_frame_0_anchor_0_matched_filter.png", 6.85, 1.55, 2.8, 3.8), pic("results/acoustic_simulation/archive/20260627_2054__tracking5__traj-rectangle__T-UNKs__N-20__rt035__snr20__noise-awgn__tof-unknown_off0__doa-unknown_unknown__main-unknown__ekf-none__tag-manual-review/debug_frame_0_anchor_0_doa_response.png", 9.75, 1.55, 2.8, 3.8)], "reports/daily/experiment_report_2026-06-27.md；results/acoustic_simulation/archive/...debug_frame_0_*"))

    add(slide("TOF first-arrival / hybrid 修复",
        [
            purpose("避免 matched filter 全局最大峰被多径/旁瓣误导"),
            issue(f"修复前 raw mean 约 {mm(old_bad.get('raw_mean_m'))}，TOF 观测质量不可靠"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.8), base.emu(5.9), base.emu(3.4), [
                "在合理 TOA 窗口内找第一个超过阈值的局部峰",
                "保留 first/global/selected peak 和 false_peak 诊断",
                f"修复后 obsfix raw mean={mm(obsfix.get('raw_mean_m'))}",
            ], size=18),
            conclusion("TOF first-arrival/hybrid 有效，误差从 0.787 m 降到 0.179 m。"),
        ], [pic("results/acoustic_simulation/archive/20260629_1428__tracking5__traj-rectangle__T-UNKs__N-20__rt035__snr20__noise-awgn__tof-unknown_off0__doa-unknown_unknown__main-unknown__ekf-none__tag-manual-review/debug_frame_0_anchor_0_matched_filter.png", 7.0, 1.55, 5.35, 3.9)], "reports/daily/experiment_report_2026-06-29.md；results/acoustic_simulation/archive/...raw0.179/results.csv"))

    add(slide("DOA mf_peak + spherical steering 修复",
        [
            purpose("替代 full/gated GCC response，使用 mic-level matched-filter peak time 做方位估计"),
            issue("obsfix 后 azimuth_error_mean_deg 仍约 39.97°，DOA 成为主要瓶颈"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.8), base.emu(5.9), base.emu(3.4), [
                "每路 mic 分别做 matched filter，在 selected_toa 附近取 peak time",
                "用 selected range 构造 spherical steering residual",
                f"doafix 后 raw mean={mm(doafix.get('raw_mean_m'))}，azimuth mean≈{safe_float(doafix.get('azimuth_mean_deg')):.2f}°",
            ], size=18),
            conclusion("mf_peak + spherical steering 显著改善 DOA，但 bearing 仍需可靠性门控。"),
        ], [pic("results/acoustic_simulation/archive/20260629_1514__tracking5__traj-rectangle__T-UNKs__N-20__rt035__snr20__noise-awgn__tof-unknown_off0__doa-unknown_unknown__main-unknown__ekf-none__tag-manual-review/debug_frame_0_anchor_0_doa_response.png", 7.0, 1.55, 5.35, 3.9)], "reports/daily/experiment_report_2026-06-29.md；results/acoustic_simulation/archive/...raw0.0887/results.csv"))

    add(slide("TOF offset -38 samples calibration",
        [
            purpose("把 remaining range bias 从厘米级压到毫米级"),
            issue("doafix 后 range_abs_error_mean_m 仍约 6.84 cm，主要是固定 bias"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.8), base.emu(5.9), base.emu(3.4), [
                "+38 samples 会让 range_abs_error 变差",
                "-38 samples 让 raw mean 降到约 2.25 mm",
                "真实系统中必须用已知距离标定，不能用真实 target 在线校准",
            ], size=18),
            conclusion("TOF offset 是当前毫米级 tracking 的关键标定项。"),
        ], [base.Pic(assets["method_evolution"], 6.85, 1.55, 5.65, 3.9)], "UNKNOWN_REVIEW.md；results/acoustic_simulation/archive/...off-38/results.csv；reports/daily/experiment_report_2026-06-29.md"))

    add(slide("EKF old bad 问题与 ekffix_v2 修复",
        [
            purpose("让 EKF 平滑不破坏毫米级 raw measurement"),
            issue(f"旧 EKF bad: raw≈{mm(old_ekf.get('raw_mean_m'))}，EKF≈{mm(old_ekf.get('ekf_mean_m'))}"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.8), base.emu(5.9), base.emu(3.4), [
                "第一帧用 raw position 初始化 EKF",
                "更新依据改为 valid_range_anchor_count + innovation gate",
                "R 根据 range_only / bearing 可靠性设置",
                "输出 ekf_initialized、ekf_used_measurement、innovation_m、raw_minus_ekf_m",
            ], size=18),
            conclusion("ekffix_v2 后 EKF 与 raw 接近，不再把毫米级结果拉到厘米/米级。"),
        ], [pic("results/acoustic_simulation/archive/20260629_1640__tracking5__traj-rectangle__T-UNKs__N-50__rt035__snr20__noise-awgn__tof-unknown_off-38__doa-mfpeak_spherical__main-unknown__ekf-oldbad__tag-old-ekf-bad/tracking_error_vs_time.png", 7.0, 1.55, 5.35, 3.9)], "UNKNOWN_REVIEW.md；reports/daily/experiment_report_2026-06-30.md；results/acoustic_simulation/archive/...ekf-oldbad/results.csv"))

    add(slide("50 帧 validation",
        [
            purpose("验证 calibrated range-only + EKF 在标准 rectangle 轨迹下可复现"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.75), base.emu(5.9), base.emu(3.5), [
                f"raw mean = {mm(val50.get('raw_mean_m'))}",
                f"raw p95 = {mm(val50.get('raw_p95_m'))}",
                f"EKF mean = {mm(val50.get('ekf_mean_m'))}",
                "RT60=0.35 s，SNR=20 dB，AWGN",
            ], size=18),
            conclusion("50 帧 validation 支持当前主结果进入毫米级。"),
        ], [pic("results/acoustic_simulation/current/20260630_0035__tracking5__traj-rectangle__T-5s__N-50__rt035__snr20__noise-awgn__tof-hybrid_off-38__doa-mfpeak_spherical__main-unknown__ekf-fixv2__tag-val50/tracking_trajectory.png", 6.8, 1.55, 2.85, 3.9), pic("results/acoustic_simulation/current/20260630_0035__tracking5__traj-rectangle__T-5s__N-50__rt035__snr20__noise-awgn__tof-hybrid_off-38__doa-mfpeak_spherical__main-unknown__ekf-fixv2__tag-val50/error_histogram.png", 9.75, 1.55, 2.85, 3.9)], "results/acoustic_simulation/current/...tag-val50/results.csv；tracking_trajectory.png；error_histogram.png"))

    add(slide("200 帧 long-run validation",
        [
            purpose("验证更长序列下 raw 与 EKF 是否稳定"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.75), base.emu(5.9), base.emu(3.5), [
                f"raw mean = {mm(longrun.get('raw_mean_m'))}",
                f"raw p95 = {mm(longrun.get('raw_p95_m'))}",
                f"EKF mean = {mm(longrun.get('ekf_mean_m'))}",
                "accepted_update_rate = 1.0",
            ], size=18),
            conclusion("200 帧 long-run 显示 calibrated TOF range-only + EKF 稳定毫米级。"),
        ], [pic("results/acoustic_simulation/current/20260630_0125__tracking5__traj-rectangle__T-20s__N-200__rt035__snr20__noise-awgn__tof-hybrid_off-38__doa-mfpeak_spherical__main-unknown__ekf-fixv2__tag-longrun200/tracking_trajectory.png", 6.8, 1.55, 2.85, 3.9), pic("results/acoustic_simulation/current/20260630_0125__tracking5__traj-rectangle__T-20s__N-200__rt035__snr20__noise-awgn__tof-hybrid_off-38__doa-mfpeak_spherical__main-unknown__ekf-fixv2__tag-longrun200/tracking_error_vs_time.png", 9.75, 1.55, 2.85, 3.9)], "results/acoustic_simulation/current/...tag-longrun200/results.csv；tracking_trajectory.png；tracking_error_vs_time.png"))

    add(slide("range-only / range-bearing 消融分析",
        [
            purpose("明确当前不是完整 TOF+DOA bearing fusion 已成功"),
            issue("未经筛选的 bearing 会拉差结果"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.8), base.emu(5.9), base.emu(3.4), [
                "raw_method 默认固定为 range_only",
                "range_bearing_all / range_bearing_validated 只作为消融列输出",
                "bearing_used_in_raw=False，bearing_used_in_ekf=False 是当前主设定",
            ], size=18),
            conclusion("当前主结果是 range-only + EKF，DOA bearing 仍是诊断/消融方向。"),
        ], [base.Pic(ablation, 7.0, 1.55, 5.35, 3.9)], "experiment_index.csv；results/acoustic_simulation/current/...tag-val50/results.csv"))

    add(slide("输出目录保护与实验可追溯",
        [
            purpose("避免覆盖旧实验，保证论文图表可复现"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.65), base.emu(11.5), base.emu(3.9), [
                "若 --out 已存在且含 results.csv，默认终止运行；必须显式 --overwrite 才能覆盖",
                "run_config.json 记录 run_id、datetime、Python 版本、git hash、命令行参数、关键算法配置",
                "tracking5 results.csv 每行写入 trajectory、rt60、snr_db、tof_peak_mode、doa_mode、lambda_doa、fs、chirp band、random_seed",
                "batch runner 自动创建独立时间戳目录，避免混淆",
            ], size=20),
            conclusion("实验已经从“能跑”推进到“可复现、可审计、可整理图表”。"),
        ], [], "README.md；reports/daily/experiment_report_2026-06-30.md；run_config.json；results.csv"))

    add(slide("实验目录治理",
        [
            purpose("把 current、archive、unknown 分清，避免组会/论文误引用旧结果"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.65), base.emu(11.5), base.emu(3.9), [
                "runs_current：当前可用主结果、long-run、speed sweep、trajectory sweep、environment matrix",
                "runs_archive：旧流程、旧 EKF、DOA/offset 消融、短帧验证",
                "runs_unknown 已复核清空，13 个目录全部归档",
                "EXPERIMENT_INDEX.md、experiment_index.csv、RUN_RENAME_LOG.md 已生成",
            ], size=20),
            conclusion("当前组会主图应优先从 runs_current 与 experiment_index.csv 选择。"),
        ], [], "UNKNOWN_REVIEW.md；RUN_RENAME_LOG.md；EXPERIMENT_INDEX.md；experiment_index.csv"))

    add(slide("当前总结果与边界",
        [
            purpose("给出可以说的结论，以及不能过度声称的边界"),
            issue("不能说完整 TOF+DOA bearing fusion 已成功"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.75), base.emu(11.5), base.emu(3.7), [
                "可以说：RT60=0.35 s、SNR=20 dB、AWGN 中等混响仿真下，calibrated TOF range-only + EKF 实现稳定毫米级 tracking",
                f"200 帧 long-run raw mean={mm(longrun.get('raw_mean_m'))}，EKF mean={mm(longrun.get('ekf_mean_m'))}",
                "不能说：真实温室复杂噪声、NLOS、硬件同步误差已经最终验证",
                "不能说：DOA bearing 已能稳定接入主融合",
            ], size=20),
            conclusion("阶段成果扎实，但下一步必须转向鲁棒性和真实系统误差。"),
        ], [base.Pic(assets["current_summary"], 7.0, 3.75, 5.4, 1.6)], "experiment_index.csv；PPT_GROUP_MEETING_REQUIREMENTS.md"))

    add(slide("下一步计划",
        [
            purpose("从仿真验证推进到鲁棒性验证和实测准备"),
            base.bullets_xml(12, base.emu(0.7), base.emu(1.55), base.emu(11.6), base.emu(4.25), [
                "补全 noise matrix：fan / wind / pump，比较 AWGN 与真实大棚噪声差异",
                "继续 reliability-aware DOA gating：mic peak consistency、spherical residual、top-2 residual ratio、top-k basin sharpness",
                "加入声速温湿度补偿，评估 TOF bias 漂移",
                "设计实测标定流程：固定 anchor、已知距离 offset calibration、tag 小车轨迹采集",
                "论文图表整理：method evolution、long-run、speed sweep、trajectory sweep、environment/noise matrix",
            ], size=20),
            conclusion("下一阶段重点不是继续堆仿真矩阵，而是把模型推向真实温室可用性。"),
        ], [], "PPT_GROUP_MEETING_REQUIREMENTS.md；reports/daily/experiment_report_2026-06-30.md"))

    return slides


def write_outline(slides: list) -> None:
    lines = ["# 主动超声 ring9 / four-ring9 声学定位仿真阶段性进展", "", f"对应 PPT：`{PPTX_OUT.name}`", ""]
    for i, s in enumerate(slides, start=1):
        lines.extend([f"## {i}. {s.title}", "", s.notes or ""])
        lines.append("")
    OUTLINE_OUT.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-cache")
    # Read required documents to make the dependency explicit.
    for p in [
        "PPT_GROUP_MEETING_REQUIREMENTS.md",
        "reports/daily/experiment_report_2026-06-25.md",
        "reports/daily/experiment_report_2026-06-26.md",
        "reports/daily/experiment_report_2026-06-27.md",
        "reports/daily/experiment_report_2026-06-29.md",
        "reports/daily/experiment_report_2026-06-30.md",
        "EXPERIMENT_INDEX.md",
        "UNKNOWN_REVIEW.md",
        "RUN_RENAME_LOG.md",
    ]:
        read_text(ROOT / p)
    rows = read_csv(ROOT / "documents/indexes/experiment_index.csv")
    slides = build_slides(rows)
    base.PPTX_OUT = PPTX_OUT
    base.write_pptx(slides)
    add_notes_to_pptx(PPTX_OUT, slides)
    write_outline(slides)
    print(PPTX_OUT)
    print(OUTLINE_OUT)


if __name__ == "__main__":
    main()
