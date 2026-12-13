#!/usr/bin/env python3
"""Generate a group-meeting PPTX from current tracking5 experiment results.

The script avoids external PPT libraries and writes a minimal Office Open XML
PPTX package directly. It also creates a few summary PNG charts from
experiment_index.csv and embeds selected result figures.
"""

from __future__ import annotations

import csv
import html
import math
import os
import posixpath
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


ROOT = Path(".").resolve()
# 组会产物归入 reports/meetings，维护脚本不再污染仓库根目录。
OUT_DIR = ROOT / "reports/meetings/assets"
PPTX_OUT = ROOT / "reports/meetings/group_meeting_tracking5_2026-06-30.pptx"

SLIDE_W = 12192000
SLIDE_H = 6858000


def emu(inch: float) -> int:
    return int(round(inch * 914400))


def safe_float(value: str | None) -> float:
    try:
        if value in (None, "", "nan", "UNKNOWN"):
            return math.nan
        return float(value)
    except ValueError:
        return math.nan


def fmt_mm(meters: float) -> str:
    return "N/A" if not math.isfinite(meters) else f"{meters * 1000:.2f} mm"


def read_index() -> list[dict[str, str]]:
    with (ROOT / "documents/indexes/experiment_index.csv").open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def row_by_tag(rows: list[dict[str, str]], tag: str) -> dict[str, str]:
    for row in rows:
        if tag in row.get("new_dir", ""):
            return row
    return {}


def plot_method_evolution(rows: list[dict[str, str]]) -> Path:
    points = [
        ("early\ntracking5", 0.7871998255583209),
        ("first-arrival\nTOF", 0.17924809402306688),
        ("DOA\nmf_peak", 0.08873675930132338),
        ("TOF offset\n-38 samples", 0.0022503753157327422),
        ("range-only\n+ EKF", 0.0017640278931382112),
    ]
    labels, values = zip(*points)
    fig, ax = plt.subplots(figsize=(8.8, 4.2), dpi=180)
    bars = ax.bar(labels, [v * 1000 for v in values], color=["#8a8f98", "#5b8def", "#24a148", "#ff9f1c", "#005f73"])
    ax.set_ylabel("mean raw error (mm)")
    ax.set_title("Method evolution: error reduced from meter-level to millimeter-level")
    ax.grid(axis="y", alpha=0.25)
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height(), f"{value*1000:.1f}", ha="center", va="bottom", fontsize=8)
    fig.tight_layout()
    path = OUT_DIR / "chart_method_evolution.png"
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_speed_sweep(rows: list[dict[str, str]]) -> Path:
    speed_rows = [r for r in rows if "tag-speed-" in r.get("new_dir", "") and r.get("status") == "current"]
    order = {"tag-speed-v0p5": 0.5, "tag-speed-v1p5": 1.5, "tag-speed-v3p0": 3.0}
    selected = []
    for token, speed in order.items():
        candidates = [r for r in speed_rows if token in r.get("new_dir", "")]
        if not candidates:
            continue
        # Prefer the longer run for the 0.5 m/s case.
        row = sorted(candidates, key=lambda r: safe_float(r.get("frames")), reverse=True)[0]
        selected.append((speed, safe_float(row.get("raw_mean_m")), safe_float(row.get("ekf_mean_m"))))
    fig, ax = plt.subplots(figsize=(8.8, 4.2), dpi=180)
    x = range(len(selected))
    ax.bar([i - 0.18 for i in x], [v[1] * 1000 for v in selected], width=0.36, label="raw", color="#0077b6")
    ax.bar([i + 0.18 for i in x], [v[2] * 1000 for v in selected], width=0.36, label="EKF", color="#90be6d")
    ax.set_xticks(list(x))
    ax.set_xticklabels([f"{v[0]} m/s" for v in selected])
    ax.set_ylabel("mean error (mm)")
    ax.set_title("Speed sweep: calibrated range-only remains stable")
    ax.grid(axis="y", alpha=0.25)
    ax.legend()
    fig.tight_layout()
    path = OUT_DIR / "chart_speed_sweep.png"
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_current_summary(rows: list[dict[str, str]]) -> Path:
    tokens = [
        ("200-frame\nlong-run", "tag-longrun200"),
        ("50-frame\nvalidation", "tag-val50"),
        ("S-curve\n50 frames", "tag-traj-scurve"),
        ("RT60=.15\nSNR=30", "rt015__snr30"),
    ]
    selected = []
    for label, token in tokens:
        candidates = [r for r in rows if token in r.get("new_dir", "") and r.get("status") == "current"]
        if candidates:
            selected.append((label, safe_float(candidates[0].get("raw_mean_m")), safe_float(candidates[0].get("ekf_mean_m"))))
    fig, ax = plt.subplots(figsize=(8.8, 4.2), dpi=180)
    x = range(len(selected))
    ax.plot(list(x), [v[1] * 1000 for v in selected], marker="o", linewidth=2.5, label="raw")
    ax.plot(list(x), [v[2] * 1000 for v in selected], marker="s", linewidth=2.5, label="EKF")
    ax.set_xticks(list(x))
    ax.set_xticklabels([v[0] for v in selected])
    ax.set_ylabel("mean error (mm)")
    ax.set_title("Current validated results")
    ax.grid(axis="y", alpha=0.25)
    ax.legend()
    fig.tight_layout()
    path = OUT_DIR / "chart_current_summary.png"
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def ensure_assets(rows: list[dict[str, str]]) -> dict[str, Path]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    assets = {
        "method_evolution": plot_method_evolution(rows),
        "speed_sweep": plot_speed_sweep(rows),
        "current_summary": plot_current_summary(rows),
    }
    longrun = row_by_tag(rows, "tag-longrun200").get("new_dir", "")
    val50 = row_by_tag(rows, "tag-val50").get("new_dir", "")
    scurve = row_by_tag(rows, "tag-traj-scurve").get("new_dir", "")
    for key, base in [("longrun", longrun), ("val50", val50), ("scurve", scurve)]:
        if base:
            b = Path(base)
            for image_name in ["anchor_layout.png", "tracking_trajectory.png", "tracking_error_vs_time.png", "error_histogram.png"]:
                p = b / image_name
                if p.exists():
                    assets[f"{key}_{image_name[:-4]}"] = p
    return assets


def text_run(text: str, size: int = 22, bold: bool = False, color: str = "1f2933") -> str:
    b = "<a:b/>" if bold else ""
    return (
        f'<a:r><a:rPr lang="zh-CN" sz="{size * 100}" dirty="0">{b}'
        f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
        f'<a:latin typeface="Microsoft YaHei"/><a:ea typeface="Microsoft YaHei"/></a:rPr>'
        f"<a:t>{escape(text)}</a:t></a:r>"
    )


def textbox_xml(shape_id: int, x: int, y: int, w: int, h: int, paragraphs: list[str], size: int = 22, bold_first: bool = False, color: str = "1f2933") -> str:
    ps = []
    for i, para in enumerate(paragraphs):
        ps.append(f"<a:p>{text_run(para, size=size, bold=(bold_first and i == 0), color=color)}</a:p>")
    body = "".join(ps) or "<a:p/>"
    return f"""
    <p:sp>
      <p:nvSpPr><p:cNvPr id="{shape_id}" name="TextBox {shape_id}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
      <p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>
      <p:txBody><a:bodyPr wrap="square"/><a:lstStyle/>{body}</p:txBody>
    </p:sp>
    """


def bullets_xml(shape_id: int, x: int, y: int, w: int, h: int, bullets: list[str], size: int = 20) -> str:
    ps = []
    for bullet in bullets:
        ps.append(
            f'<a:p><a:pPr marL="285750" indent="-171450"><a:buChar char="•"/></a:pPr>{text_run(bullet, size=size)}</a:p>'
        )
    return f"""
    <p:sp>
      <p:nvSpPr><p:cNvPr id="{shape_id}" name="Bullets {shape_id}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
      <p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>
      <p:txBody><a:bodyPr wrap="square"/><a:lstStyle/>{"".join(ps)}</p:txBody>
    </p:sp>
    """


def rect_xml(shape_id: int, x: int, y: int, w: int, h: int, fill: str = "eef2f7", line: str = "c8d0dc") -> str:
    return f"""
    <p:sp>
      <p:nvSpPr><p:cNvPr id="{shape_id}" name="Box {shape_id}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
      <p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm><a:prstGeom prst="roundRect"><a:avLst/></a:prstGeom><a:solidFill><a:srgbClr val="{fill}"/></a:solidFill><a:ln w="12700"><a:solidFill><a:srgbClr val="{line}"/></a:solidFill></a:ln></p:spPr>
      <p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody>
    </p:sp>
    """


@dataclass
class Pic:
    path: Path
    x: float
    y: float
    w: float
    h: float


@dataclass
class Slide:
    title: str
    elements: list[str]
    pictures: list[Pic]
    notes: str = ""


def picture_xml(shape_id: int, r_id: str, x: int, y: int, w: int, h: int, name: str) -> str:
    return f"""
    <p:pic>
      <p:nvPicPr><p:cNvPr id="{shape_id}" name="{escape(name)}"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>
      <p:blipFill><a:blip r:embed="{r_id}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>
      <p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
    </p:pic>
    """


def slide_xml(slide: Slide, slide_idx: int, image_rids: list[tuple[str, Pic]]) -> str:
    shapes = []
    shapes.append(textbox_xml(2, emu(0.45), emu(0.22), emu(12.3), emu(0.55), [slide.title], size=25, bold_first=True, color="0b3954"))
    shapes.extend(slide.elements)
    next_id = 100
    for rid, pic in image_rids:
        shapes.append(picture_xml(next_id, rid, emu(pic.x), emu(pic.y), emu(pic.w), emu(pic.h), pic.path.name))
        next_id += 1
    return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
       xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
       xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:bg><p:bgPr><a:solidFill><a:srgbClr val="ffffff"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>
      {''.join(shapes)}
    </p:spTree>
  </p:cSld>
  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>
</p:sld>'''


def slide_rels_xml(image_rels: list[tuple[str, str]]) -> str:
    rels = [
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
    ]
    for rid, target in image_rels:
        rels.append(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="{target}"/>')
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(rels) + "</Relationships>"


def build_slides(rows: list[dict[str, str]], assets: dict[str, Path]) -> list[Slide]:
    longrun = row_by_tag(rows, "tag-longrun200")
    val50 = row_by_tag(rows, "tag-val50")
    speed15 = row_by_tag(rows, "tag-speed-v1p5")
    s_curve = row_by_tag(rows, "tag-traj-scurve")
    return [
        Slide(
            "大棚主动超声 tracking5 定位仿真阶段汇报",
            [
                textbox_xml(10, emu(0.75), emu(1.35), emu(11.7), emu(0.8), ["4 anchors + 1 moving tag | ring9 | 23-27 kHz LFM | calibrated TOF range-only + EKF"], size=24, bold_first=True),
                bullets_xml(11, emu(0.9), emu(2.35), emu(11.4), emu(2.6), [
                    "目标：从 GCC/SRP 静态 baseline 升级到可复现的动态 anchor-tag 轨迹定位框架",
                    "当前主结果：4-anchor calibrated TOF range-only localization + EKF tracking",
                    "DOA bearing 已保留为消融项，暂不作为默认主融合因子",
                    "实验目录已整理为 runs_current / runs_archive，索引可复现",
                ], size=22),
            ],
            [],
        ),
        Slide(
            "系统设定与当前框架",
            [
                bullets_xml(10, emu(0.65), emu(1.0), emu(6.0), emu(4.9), [
                    "4 个固定 anchor，每个 anchor 为 ring9 麦克风模组",
                    "1 个移动 tag 主动发射 23-27 kHz 超声 LFM chirp",
                    "fs = 192 kHz，anchor 同步接收",
                    "逐帧估计 tag 位置，并输出 raw / EKF 轨迹",
                    "输出：results.csv、run_config.json、轨迹图、误差图、索引文件",
                ], size=20),
            ],
            [Pic(assets["longrun_anchor_layout"], 7.1, 1.0, 5.6, 4.7)],
        ),
        Slide(
            "问题定位：不是继续扫大矩阵，而是先修底层观测",
            [
                bullets_xml(10, emu(0.65), emu(1.0), emu(5.6), emu(5.1), [
                    "早期 tracking5 raw mean 约 0.787 m，EKF 反而更差",
                    "TOF first-arrival/hybrid 后，raw mean 降到约 0.179 m",
                    "DOA mf_peak + spherical 后，raw mean 降到约 0.0887 m",
                    "TOF offset = -38 samples 后，range-only 进入毫米级",
                    "结论：先修 observation extraction，比扩大实验矩阵更有效",
                ], size=20),
            ],
            [Pic(assets["method_evolution"], 6.45, 1.05, 6.3, 4.6)],
        ),
        Slide(
            "关键修复 1：TOF first-arrival + offset calibration",
            [
                bullets_xml(10, emu(0.65), emu(1.0), emu(6.0), emu(5.1), [
                    "matched filter 不再只取全局最大峰，增加 first-arrival / hybrid peak selection",
                    "保存 first/global/selected range、PSLR、false peak 等 anchor 级诊断",
                    "offset 符号测试显示 -38 samples 最优",
                    "校准后 range_abs_error_mean_m 约 1.8 mm",
                    "TOF 成为当前最可靠的主观测",
                ], size=20),
            ],
            [Pic(assets["current_summary"], 6.55, 1.15, 6.15, 4.4)],
        ),
        Slide(
            "关键修复 2：DOA 从主融合降级为消融项",
            [
                bullets_xml(10, emu(0.65), emu(1.0), emu(11.9), emu(4.4), [
                    "full DOA / gated GCC 在当前设置下易受多峰和窗口截断影响",
                    "mf_peak + spherical steering 可把 azimuth error 从约 40° 降到约 10°",
                    "但 range_bearing_all_error_m 明显劣于 range_only，说明 bearing 不能无筛选接入主融合",
                    "当前默认 main_method = range_only；bearing 仅输出 doa_only / range_bearing_all / range_bearing_validated 消融列",
                    "后续方向是 reliability-aware DOA gating，而不是直接增加 DOA 权重",
                ], size=21),
            ],
            [],
        ),
        Slide(
            "当前主结果：200 帧 long-run 稳定性",
            [
                bullets_xml(10, emu(0.55), emu(1.0), emu(4.15), emu(5.0), [
                    f"raw mean: {fmt_mm(safe_float(longrun.get('raw_mean_m')))}",
                    f"raw p95: {fmt_mm(safe_float(longrun.get('raw_p95_m')))}",
                    f"EKF mean: {fmt_mm(safe_float(longrun.get('ekf_mean_m')))}",
                    "accepted_update_rate = 1.0",
                    "raw 与 EKF 接近，说明 EKF 没有把毫米级观测拉偏",
                ], size=20),
            ],
            [Pic(assets["longrun_tracking_trajectory"], 4.85, 1.0, 4.0, 4.6), Pic(assets["longrun_tracking_error_vs_time"], 8.95, 1.0, 3.85, 4.6)],
        ),
        Slide(
            "50 帧 rectangle validation：主结果复现",
            [
                bullets_xml(10, emu(0.55), emu(1.0), emu(4.0), emu(4.9), [
                    f"raw mean: {fmt_mm(safe_float(val50.get('raw_mean_m')))}",
                    f"raw p95: {fmt_mm(safe_float(val50.get('raw_p95_m')))}",
                    f"EKF mean: {fmt_mm(safe_float(val50.get('ekf_mean_m')))}",
                    "range-only 是默认 raw_method",
                    "DOA bearing 只作为 ablation，不接管 raw",
                ], size=20),
            ],
            [Pic(assets["val50_tracking_trajectory"], 4.7, 1.0, 4.1, 4.6), Pic(assets["val50_error_histogram"], 8.9, 1.0, 3.9, 4.6)],
        ),
        Slide(
            "速度 sweep：0.5 / 1.5 / 3.0 m/s",
            [
                bullets_xml(10, emu(0.65), emu(1.05), emu(5.25), emu(4.8), [
                    "速度 sweep 已使用独立 runs_current 目录归档",
                    "0.5 m/s long run: raw mean 约 1.88 mm",
                    "1.5 m/s: raw mean 约 1.67 mm",
                    "3.0 m/s: raw mean 约 1.81 mm",
                    "当前速度范围内，TOF range-only + EKF 稳定",
                ], size=20),
            ],
            [Pic(assets["speed_sweep"], 6.05, 1.05, 6.55, 4.55)],
        ),
        Slide(
            "轨迹与环境矩阵：初步覆盖",
            [
                bullets_xml(10, emu(0.55), emu(1.0), emu(4.2), emu(5.2), [
                    f"S-curve 50 帧 raw mean: {fmt_mm(safe_float(s_curve.get('raw_mean_m')))}",
                    "line / rectangle / s_curve 均已跑通并归档",
                    "RT60/SNR AWGN 环境矩阵已有初步结果",
                    "noise matrix 仍需补充 fan / wind / pump",
                    "当前图表优先从 experiment_index.csv 读取，避免手工误选旧结果",
                ], size=20),
            ],
            [Pic(assets["scurve_tracking_trajectory"], 4.9, 1.0, 4.0, 4.6), Pic(assets["scurve_tracking_error_vs_time"], 9.0, 1.0, 3.8, 4.6)],
        ),
        Slide(
            "实验目录与复现性整理",
            [
                bullets_xml(10, emu(0.65), emu(1.0), emu(12.0), emu(5.0), [
                    "所有 tracking5 结果已整理到 runs_current / runs_archive",
                    "runs_unknown 已清空：13 个 reviewed unknown 全部归档",
                    "生成 EXPERIMENT_INDEX.md、experiment_index.csv、RUN_RENAME_LOG.md",
                    "每个实验目录保留 README.md、results.csv、run_config.json 或历史元数据说明",
                    "新增输出目录保护：已有 results.csv 默认拒绝覆盖，必须显式 --overwrite",
                ], size=21),
            ],
            [],
        ),
        Slide(
            "阶段结论",
            [
                bullets_xml(10, emu(0.75), emu(1.0), emu(11.8), emu(4.9), [
                    "tracking5 框架已经从静态 fusion4 baseline 发展为可复现的动态 anchor-tag 仿真系统",
                    "当前最可靠主结果是 calibrated 4-anchor TOF range-only + EKF tracking",
                    "200 帧 long-run raw mean 约 1.76 mm，EKF mean 约 1.76 mm",
                    "DOA 已有改善，但 bearing 仍不能无筛选进入主融合",
                    "下一阶段重点应从仿真数值漂亮转向鲁棒性、真实噪声和无真值质量门控",
                ], size=23),
            ],
            [],
        ),
        Slide(
            "下一步计划",
            [
                bullets_xml(10, emu(0.7), emu(0.95), emu(12.0), emu(5.4), [
                    "1. 完成 fan / wind / pump 噪声矩阵，比较 AWGN 与真实温室噪声差异",
                    "2. 继续做 reliability-aware DOA gating：基于 mic peak consistency、spherical residual、top-2 residual ratio",
                    "3. 加入声速温湿度补偿，评估温室环境下 TOF bias 漂移",
                    "4. 从仿真走向实测：固定 anchor 标定、已知距离 offset calibration、tag 小车轨迹采集",
                    "5. 整理论文图表：method evolution、long-run、speed sweep、trajectory sweep、noise matrix",
                ], size=22),
            ],
            [],
        ),
    ]


def content_types_xml(num_slides: int, image_exts: set[str]) -> str:
    defaults = [
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
    ]
    for ext in sorted(image_exts):
        ctype = "image/png" if ext == "png" else "image/jpeg"
        defaults.append(f'<Default Extension="{ext}" ContentType="{ctype}"/>')
    overrides = [
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>',
    ]
    for i in range(1, num_slides + 1):
        overrides.append(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>')
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' + "".join(defaults + overrides) + "</Types>"


PRESENTATION_XML_HEAD = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
 xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:sldIdLst>'''


def presentation_xml(num_slides: int) -> str:
    slide_ids = "".join(f'<p:sldId id="{256+i}" r:id="rId{2+i}"/>' for i in range(1, num_slides + 1))
    return PRESENTATION_XML_HEAD + slide_ids + f'</p:sldIdLst><p:sldSz cx="{SLIDE_W}" cy="{SLIDE_H}" type="wide"/><p:notesSz cx="6858000" cy="9144000"/><p:defaultTextStyle/></p:presentation>'


def presentation_rels_xml(num_slides: int) -> str:
    rels = [
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>',
    ]
    for i in range(1, num_slides + 1):
        rels.append(f'<Relationship Id="rId{2+i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>')
    rels.append(f'<Relationship Id="rId{num_slides+3}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="theme/theme1.xml"/>')
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(rels) + "</Relationships>"


MIN_MASTER = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr></p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst><p:txStyles><p:titleStyle/><p:bodyStyle/><p:otherStyle/></p:txStyles></p:sldMaster>'''

MIN_MASTER_RELS = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/></Relationships>'''

MIN_LAYOUT = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="blank" preserve="1"><p:cSld name="Blank"><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr></p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>'''

MIN_LAYOUT_RELS = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/></Relationships>'''

MIN_THEME = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Tracking5"><a:themeElements><a:clrScheme name="Tracking5"><a:dk1><a:srgbClr val="1f2933"/></a:dk1><a:lt1><a:srgbClr val="ffffff"/></a:lt1><a:dk2><a:srgbClr val="0b3954"/></a:dk2><a:lt2><a:srgbClr val="f7f9fb"/></a:lt2><a:accent1><a:srgbClr val="0077b6"/></a:accent1><a:accent2><a:srgbClr val="90be6d"/></a:accent2><a:accent3><a:srgbClr val="ff9f1c"/></a:accent3><a:accent4><a:srgbClr val="24a148"/></a:accent4><a:accent5><a:srgbClr val="6c5ce7"/></a:accent5><a:accent6><a:srgbClr val="e63946"/></a:accent6><a:hlink><a:srgbClr val="0563c1"/></a:hlink><a:folHlink><a:srgbClr val="954f72"/></a:folHlink></a:clrScheme><a:fontScheme name="Tracking5"><a:majorFont><a:latin typeface="Microsoft YaHei"/><a:ea typeface="Microsoft YaHei"/></a:majorFont><a:minorFont><a:latin typeface="Microsoft YaHei"/><a:ea typeface="Microsoft YaHei"/></a:minorFont></a:fontScheme><a:fmtScheme name="Tracking5"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst><a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst><a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst><a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme></a:themeElements><a:objectDefaults/><a:extraClrSchemeLst/></a:theme>'''


def write_pptx(slides: list[Slide]) -> None:
    media_map: dict[Path, str] = {}
    media_exts: set[str] = set()
    next_media = 1
    for slide in slides:
        for pic in slide.pictures:
            path = pic.path.resolve()
            if path not in media_map:
                ext = path.suffix.lower().lstrip(".")
                media_exts.add("jpg" if ext == "jpeg" else ext)
                media_map[path] = f"image{next_media}.{ext}"
                next_media += 1

    with zipfile.ZipFile(PPTX_OUT, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types_xml(len(slides), media_exts))
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/></Relationships>')
        z.writestr("ppt/presentation.xml", presentation_xml(len(slides)))
        z.writestr("ppt/_rels/presentation.xml.rels", presentation_rels_xml(len(slides)))
        z.writestr("ppt/slideMasters/slideMaster1.xml", MIN_MASTER)
        z.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", MIN_MASTER_RELS)
        z.writestr("ppt/slideLayouts/slideLayout1.xml", MIN_LAYOUT)
        z.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", MIN_LAYOUT_RELS)
        z.writestr("ppt/theme/theme1.xml", MIN_THEME)
        for src, media_name in media_map.items():
            z.write(src, f"ppt/media/{media_name}")
        for i, slide in enumerate(slides, start=1):
            image_rids = []
            rels = []
            for j, pic in enumerate(slide.pictures, start=2):
                rid = f"rId{j}"
                media_name = media_map[pic.path.resolve()]
                image_rids.append((rid, pic))
                rels.append((rid, f"../media/{media_name}"))
            z.writestr(f"ppt/slides/slide{i}.xml", slide_xml(slide, i, image_rids))
            z.writestr(f"ppt/slides/_rels/slide{i}.xml.rels", slide_rels_xml(rels))


def main() -> None:
    os.environ.setdefault("MPLCONFIGDIR", str(Path("/tmp/matplotlib-cache")))
    rows = read_index()
    assets = ensure_assets(rows)
    slides = build_slides(rows, assets)
    write_pptx(slides)
    print(PPTX_OUT)


if __name__ == "__main__":
    main()
