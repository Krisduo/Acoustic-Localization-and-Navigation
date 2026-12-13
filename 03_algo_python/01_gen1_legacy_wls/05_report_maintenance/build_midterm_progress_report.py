#!/usr/bin/env python3
"""生成 2026 年中期汇报所需的结构化数据与便携式 HTML 报告清单。

实验边界：本脚本只汇总仓库中已经落盘并可追溯的结果，不重新运行定位算法，
也不把仿真误差、静态实测误差和嵌入式单元测试混合成一个“系统精度”。
主要输入为两轮真实静态 replay 汇总、动态小车仿真汇总和现有实验报告；输出为
中期汇报目录下的 CSV、source notes、chart map 与 Data Analytics artifact.json。

关键假设：所有距离误差源文件均以米为单位；展示时统一换算为厘米。两轮真实
数据只包含三个重复静态点，因此门限扫描结果属于同数据探索，不能作为独立泛化
结论。真值只参与离线评分，不参与 replay 的 gate、Huber、LOO 或 EKF 估计。
"""

from __future__ import annotations

import csv
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "reports" / "midterm" / "2026-09-05"
REPLAY = ROOT / "results" / "real_data_replay" / "current" / "two_session_csv_robust_replay"
DYNAMIC = (
    ROOT
    / "results"
    / "dynamic_cart_simulation"
    / "current"
    / "dynamic_cart_acoustic_factor_sweeps"
    / "20260704_163114"
    / "batch_summary.csv"
)


def read_csv(path: Path) -> list[dict[str, str]]:
    """读取 UTF-8 CSV 并返回行字典；缺文件时立即失败，避免生成半真半假的汇报。"""

    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    """写出汇报配套 CSV；列顺序取首行，以便人工核查和后续复用。"""

    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def source(source_id: str, label: str, path: str, description: str, metrics: list[str]) -> dict:
    """构造统一来源信息，使报告中的卡片、图和表都能回溯到项目内文件。"""

    # artifact 的来源详情要求保留可执行 SQL。汇报本体由本脚本按同一 CSV 口径生成，
    # 来源面板则给出 DuckDB 可直接复核的等价查询；目录来源显式展开 CSV glob。
    if path.endswith("/"):
        query_code = f"SELECT * FROM read_csv_auto('{path}*.csv', union_by_name=true);"
    elif path.endswith(".csv"):
        query_code = f"SELECT * FROM read_csv_auto('{path}');"
    else:
        query_code = f"SELECT content FROM read_text('{path}');"
    return {
        "id": source_id,
        "label": label,
        "path": path,
        "query": {
            "language": "DuckDB SQL",
            "sql": query_code,
            "description": description,
            "tables_used": [path],
            "filters": ["仅使用仓库内已落盘、可复核的 current 结果"],
            "metric_definitions": metrics,
        },
    }


def main() -> None:
    """整理证据、生成可审计数据集，并写出报告 artifact。"""

    OUT.mkdir(parents=True, exist_ok=True)

    position_rows = read_csv(REPLAY / "position_session_comparison.csv")
    method_rows = read_csv(REPLAY / "method_summary_by_session_point.csv")
    sweep_rows = read_csv(REPLAY / "gate_threshold_sweep.csv")

    # 真实定位图只展示稳定段主分布；>0.5 m 强异常单独保留在 audit 字段中，
    # 避免“剔除异常后性能”被误读成完整输出可靠性。
    position_chart: list[dict[str, object]] = []
    for row in position_rows:
        point = row["point_label"]
        session = row["session_id"]
        common = {
            "session_point": f"{session} · {point}",
            "session": session,
            "point": point,
            "strong_outlier_count": int(round(float(row["outlier_rate_gt_0p5m"]) * float(row["valid_count"]))),
            "stable_sample_count": int(float(row["stable_row_count"])),
        }
        position_chart.extend(
            [
                {**common, "metric": "平均误差", "error_cm": 100 * float(row["main_mean_m"])},
                {**common, "metric": "P95", "error_cm": 100 * float(row["main_p95_m"])},
            ]
        )

    # 六个 session×点位等权宏平均，防止长序列对总体结论形成不公平权重。
    methods: dict[str, list[dict[str, str]]] = {}
    for row in method_rows:
        methods.setdefault(row["method"], []).append(row)
    method_chart: list[dict[str, object]] = []
    for name, rows in methods.items():
        # 原系统上报坐标已由跨 session 图单独展示；这里仅比较从同一 TOF 重放出的
        # 后端方法，避免把不同数据粒度混在一个方法榜单中。
        if name == "position_reported":
            continue
        macro_mean = sum(float(r["mean_m"]) for r in rows) / len(rows)
        macro_p95 = sum(float(r["p95_m"]) for r in rows) / len(rows)
        macro_max = sum(float(r["max_m"]) for r in rows) / len(rows)
        valid_rate = sum(float(r["valid_frame_rate"]) for r in rows) / len(rows)
        display = {
            "LS_causal_range_gate": "因果测距门限 LS",
            "LS_raw": "原始 LS",
            "LS_Huber": "Huber LS",
            "LS_leave_one_anchor_out": "LOO LS",
            "EKF_fixed_gate": "固定门限 EKF",
            "EKF_adaptive_gate": "自适应门限 EKF",
            "EKF_raw": "原始 EKF",
        }.get(name, name)
        common = {
            "method": display,
            "method_id": name,
            "valid_rate_pct": 100 * valid_rate,
            "macro_max_cm": 100 * macro_max,
        }
        method_chart.extend(
            [
                {**common, "metric": "平均误差", "error_cm": 100 * macro_mean},
                {**common, "metric": "P95", "error_cm": 100 * macro_p95},
            ]
        )

    gate_chart = [
        {
            "gate_cm": 100 * float(r["range_gate_m"]),
            "macro_mean_cm": 100 * float(r["macro_mean_m"]),
            "macro_p95_cm": 100 * float(r["macro_p95_m"]),
            "valid_rate_pct": 100 * float(r["macro_valid_frame_rate"]),
            "worst_series_max_cm": 100 * float(r["worst_series_max_m"]),
        }
        for r in sweep_rows
        if r["method"] == "LS_causal_range_gate"
    ]

    dynamic_rows = read_csv(DYNAMIC)
    dynamic_groups: list[dict[str, object]] = []
    for group in sorted({r["experiment_group"] for r in dynamic_rows}):
        for method in ("ls", "acoustic_ekf"):
            selected = [r for r in dynamic_rows if r["experiment_group"] == group and r["method"] == method]
            if not selected:
                continue
            dynamic_groups.append(
                {
                    "experiment_group": group,
                    "method": method,
                    "case_count": len(selected),
                    "mean_error_cm": 100 * sum(float(r["mean_error_m"]) for r in selected) / len(selected),
                    "p95_error_cm": 100 * sum(float(r["p95_error_m"]) for r in selected) / len(selected),
                    "evidence_level": "轻量几何/误差注入仿真",
                }
            )

    progress = [
        {"证据层": "波形级声学仿真", "当前状态": "已形成基线", "已完成": "GCC-PHAT/SRP-PHAT、RIR/AWGN、轨迹与 EKF 对照；200 帧长跑", "代表证据": "200 帧：raw mean 0.176 cm，P95 0.389 cm", "下一关口": "增加可复现实验矩阵与真实原始多通道音频闭环"},
        {"证据层": "动态小车轻量仿真", "当前状态": "已完成扫参", "已完成": "72 条方法结果，覆盖速度、轮询、延迟、NLOS、dropout", "代表证据": "nominal realistic：EKF mean 0.741 cm，LS mean 0.968 cm", "下一关口": "用实车高频真值验证动态滞后与失锁"},
        {"证据层": "真实静态定位", "当前状态": "鲁棒性验证中", "已完成": "旧 5 点基线；新 3 点×2 session；原始行保留；LS/Huber/LOO/EKF replay", "代表证据": "因果门限 LS 宏 P95 7.09 cm；0.15 m 探索门限为 6.16 cm", "下一关口": "第三独立 session、20–30 点空间覆盖、温湿度与声学中心标定"},
        {"证据层": "节点侧 C 实现", "当前状态": "模块测试通过", "已完成": "height-aware LS、时序可靠性、三站降级、诊断与运行时配置；6 组测试/诊断通过", "代表证据": "C/Python 最大 XY 差 6.1e-7 m", "下一关口": "接入真实 LoRa/BSP、实测 tag_z、关闭默认回退并做真机回归"},
    ]

    quality = [
        {"问题": "TOF 与定位时间窗不一致", "范围": "S1 (8.116,5.04)", "数量/程度": "79 条 TOF 在定位窗外", "处理": "原行保留；replay 按标志排除", "影响": "不能按总行数直接配对"},
        {"问题": "非法时间戳", "范围": "S2 (8.116,5.04)", "数量/程度": "timestamp=8", "处理": "timestamp_valid=0", "影响": "不进入时序 replay"},
        {"问题": "高度列缺失", "范围": "S2 (4.5,3.36)", "数量/程度": "z_m 501 条为空", "处理": "保留缺失并记录", "影响": "需统一日志协议"},
        {"问题": "连续重复 TOF", "范围": "多个基站", "数量/程度": "约 50%–80%", "处理": "按不重叠轮询周期组帧", "影响": "CSV 行数不是独立样本数"},
        {"问题": "独立验证不足", "范围": "真实静态数据", "数量/程度": "2 session、3 个重复点", "处理": "门限标记为探索性", "影响": "不能定生产阈值或宣称泛化"},
    ]

    write_csv(OUT / "real_position_session_summary.csv", position_chart)
    write_csv(OUT / "robust_method_macro_summary.csv", method_chart)
    write_csv(OUT / "gate_sensitivity_summary.csv", gate_chart)
    write_csv(OUT / "dynamic_simulation_group_summary.csv", dynamic_groups)
    write_csv(OUT / "progress_matrix.csv", progress)
    write_csv(OUT / "data_quality_register.csv", quality)

    overview = [{
        "phase": "真实静态鲁棒性验证后期 / 动态实测与真机联调前期",
        "sessions": 2,
        "repeat_points": 3,
        "best_exploratory_p95_cm": min(r["macro_p95_cm"] for r in gate_chart),
        "balanced_gate_p95_cm": next(r["macro_p95_cm"] for r in gate_chart if r["gate_cm"] == 20),
        "embedded_test_groups": 6,
    }]

    sources = [
        source("src_replay", "两轮真实静态鲁棒 replay", "results/real_data_replay/current/two_session_csv_robust_replay/", "读取真实定位、方法宏汇总和门限扫描结果。", ["误差均为二维欧氏误差；点内统计后，对 6 个 session×点位等权宏平均。", "稳定段主分布将 >0.5 m 输出单独计数，不删除原始记录。"]),
        source("src_dynamic", "动态小车轻量仿真扫参", "results/dynamic_cart_simulation/current/dynamic_cart_acoustic_factor_sweeps/20260704_163114/batch_summary.csv", "按实验组与方法汇总 72 条仿真结果。", ["组内 mean/P95 为同组案例的算术平均，仅表示仿真条件。"]),
        source("src_wave", "波形级 200 帧长跑", "results/acoustic_simulation/current/20260630_0125__tracking5__traj-rectangle__T-20s__N-200__rt035__snr20__noise-awgn__tof-hybrid_off-38__doa-mfpeak_spherical__main-unknown__ekf-fixv2__tag-longrun200/tracking_summary.csv", "读取波形级声学仿真的 200 帧汇总。", ["误差为仿真真值下二维欧氏误差，不能等同真实硬件精度。"]),
        source("src_embedded", "节点侧 C 模块", "code/embedded_ultrasonic_locator/README.md", "模块功能、测试范围和固件接入边界。", ["测试通过数按 make test 中六个测试/诊断组计数。"]),
        source("src_quality", "真实数据质量清单", "results/real_data_replay/current/two_session_csv_robust_replay/data_quality_issues.csv", "整理时间戳、缺失值、表头、窗口和重复观测问题。", ["问题数量不等于被删除行数；原始行均保留。"]),
    ]

    artifact = {
        "surface": "report",
        "manifest": {
            "version": 1,
            "surface": "report",
            "title": "声学定位项目中期实验进展报告（截至 2026 年 9 月 5 日）",
            "description": "按证据层整理仿真、真实静态 replay 与嵌入式实现进展。",
            "generatedAt": "2026-09-05T00:00:00+08:00",
            "sources": sources,
            "cards": [
                {"id": "phase", "dataset": "overview", "sourceId": "src_replay", "description": "当前阶段判断", "metrics": [{"label": "当前阶段", "field": "phase"}]},
                {"id": "sessions", "dataset": "overview", "sourceId": "src_replay", "description": "有重复点位的真实采集轮次", "metrics": [{"label": "真实 session", "field": "sessions", "format": "number"}]},
                {"id": "points", "dataset": "overview", "sourceId": "src_replay", "description": "两轮都覆盖的静态点位", "metrics": [{"label": "重复静态点", "field": "repeat_points", "format": "number"}]},
                {"id": "candidate", "dataset": "overview", "sourceId": "src_replay", "description": "同一 S1/S2 数据选出的探索性最低宏 P95", "metrics": [{"label": "探索最低宏 P95", "field": "best_exploratory_p95_cm", "format": "number"}]},
                {"id": "ctests", "dataset": "overview", "sourceId": "src_embedded", "description": "本地主机测试与诊断组", "metrics": [{"label": "C 测试组通过", "field": "embedded_test_groups", "format": "number"}]},
            ],
            "charts": [
                {"id": "position_chart", "title": "两轮原系统定位主分布", "subtitle": "稳定段且单独标记 >0.5 m 强异常；单位 cm", "type": "bar", "dataset": "position_chart", "sourceId": "src_replay", "encodings": {"x": {"field": "session_point", "type": "nominal", "label": "session 与点位"}, "y": {"field": "error_cm", "type": "quantitative", "label": "误差", "unit": "cm"}, "color": {"field": "metric", "type": "nominal", "label": "指标"}, "tooltip": [{"field": "strong_outlier_count", "label": ">0.5 m 数量"}, {"field": "stable_sample_count", "label": "稳定段样本数"}]}, "unit": "cm", "layout": "full"},
                {"id": "method_chart", "title": "两轮 replay 方法宏平均", "subtitle": "6 个 session×点位等权；默认 gate=0.20 m；单位 cm", "type": "bar", "dataset": "method_chart", "sourceId": "src_replay", "encodings": {"x": {"field": "method", "type": "nominal", "label": "方法"}, "y": {"field": "error_cm", "type": "quantitative", "label": "误差", "unit": "cm"}, "color": {"field": "metric", "type": "nominal", "label": "指标"}, "tooltip": [{"field": "valid_rate_pct", "label": "有效率", "unit": "%"}, {"field": "macro_max_cm", "label": "序列最大误差宏平均", "unit": "cm"}]}, "unit": "cm", "layout": "full"},
                {"id": "gate_chart", "title": "因果测距门限灵敏度", "subtitle": "门限由同一 S1/S2 数据探索；单位 cm", "type": "line", "dataset": "gate_chart", "sourceId": "src_replay", "encodings": {"x": {"field": "gate_cm", "type": "quantitative", "label": "门限", "unit": "cm"}, "y": {"field": "macro_p95_cm", "type": "quantitative", "label": "宏 P95", "unit": "cm"}, "tooltip": [{"field": "macro_mean_cm", "label": "宏平均", "unit": "cm"}, {"field": "valid_rate_pct", "label": "有效率", "unit": "%"}, {"field": "worst_series_max_cm", "label": "最差序列最大误差", "unit": "cm"}]}, "unit": "cm", "layout": "full"},
            ],
            "tables": [
                {"id": "progress_table", "title": "四层证据与里程碑", "dataset": "progress", "sourceId": "src_replay", "density": "compact", "columns": [{"field": k, "label": k} for k in progress[0]]},
                {"id": "quality_table", "title": "数据质量与结论影响", "dataset": "quality", "sourceId": "src_quality", "density": "compact", "columns": [{"field": k, "label": k} for k in quality[0]]},
            ],
            "blocks": [
                {"id": "title", "type": "markdown", "body": "# 声学定位项目中期实验进展报告（截至 2026 年 9 月 5 日）"},
                {"id": "summary", "type": "markdown", "body": "## Executive Summary\n\n项目已完成波形级仿真、动态轻量仿真、真实静态 replay 和节点侧 C 模块四条基础链路，当前进入**真实静态鲁棒性验证后期、动态实测与真机联调前期**。最重要进展不是单次平均误差下降，而是已得到可复现的真实异常链：BS3 持续偏移导致 P95 恶化，BS2 单次极端 TOF 导致约 2.68 m 跳变。因果测距门限能压制瞬时尖峰，但持续性 session/anchor bias 仍未解决。中期结论可以表述为“算法与离线证据链已形成”，不能表述为“系统已完成动态真实场景验证”。"},
                {"id": "metrics", "type": "metric-strip", "cardIds": ["phase", "sessions", "points", "candidate", "ctests"]},
                {"id": "progress_text", "type": "markdown", "body": "## 当前进展到哪里\n\n四层工作的成熟度不同：仿真用于验证算法机制，真实静态数据用于验证测距异常与跨 session 重复性，C 测试用于验证实现一致性。它们不能共享同一个精度口径。下面的里程碑表把“已完成”和“尚缺什么证据”并列呈现。"},
                {"id": "progress", "type": "table", "tableId": "progress_table"},
                {"id": "real_text", "type": "markdown", "body": "## 真实静态数据：跨 session 的主体精度与长尾\n\n中心点和左下点在 S2 的主体误差改善；右上点均值略改善但 P95 从 4.06 cm 升到 12.64 cm，说明均值会掩盖持续偏移。图中不把 >0.5 m 输出塞进主分布，但 tooltip 和质量表保留其数量；S1 右上与 S2 左下各有 4 条强异常定位输出。"},
                {"id": "position", "type": "chart", "chartId": "position_chart"},
                {"id": "robust_text", "type": "markdown", "body": "## replay：瞬时异常可控，持续偏差未解\n\n默认 0.20 m 因果门限 LS 的六序列宏平均为 mean 4.92 cm、P95 7.09 cm，并把两条典型单站尖峰序列的最大误差压到约 11–13 cm。Huber 与 LOO 在四基站几何下会出现误删或错误收敛，不能单独作为安全方案。右上点 S2 的持续 BS3 偏移仍使 P95 保持约 15 cm，表明下一步重点应是 anchor/session bias 建模。"},
                {"id": "methods", "type": "chart", "chartId": "method_chart"},
                {"id": "gate_text", "type": "markdown", "body": "## 门限灵敏度与采用边界\n\n0.15 m 在当前数据上得到最低宏 P95 6.16 cm，但有效率约 97.49%，且最差序列最大误差仍约 30.33 cm；0.20 m 的有效率约 99.54%，更适合作为平衡基线。两者都由 S1/S2 选出，必须由 Session C 独立验证后才能讨论生产采用。"},
                {"id": "gate", "type": "chart", "chartId": "gate_chart"},
                {"id": "sim_text", "type": "markdown", "body": "## 仿真与工程实现进展\n\n波形级 200 帧 AWGN/RIR 长跑的 raw mean 为 0.176 cm、P95 为 0.389 cm；它验证仿真链路稳定，不代表现场精度。动态轻量仿真已形成 72 条方法结果，覆盖速度、轮询、延迟、NLOS 与 dropout；nominal realistic 组中 acoustic EKF mean 0.741 cm，LS mean 0.968 cm，但高速/轮询延迟条件下 EKF 不总优于 LS。节点侧 C 模块已通过六组主机测试/诊断，并实现 height-aware LS、时序约束和诊断；真实 LoRa/BSP 接入仍未完成。"},
                {"id": "quality_text", "type": "markdown", "body": "## 数据质量与可信度\n\n当前 CSV 足以支持异常关联和后端 replay，但还不足以支持最终精度声明。特别是 TOF 连续重复率约 50%–80%，所以独立样本单位采用不重叠轮询周期，而不是 CSV 行；缺失高度、非法时间戳和窗外数据全部保留并显式标志。"},
                {"id": "quality", "type": "table", "tableId": "quality_table"},
                {"id": "methodology", "type": "markdown", "body": "## 方法与指标口径\n\n真实定位误差为二维欧氏距离。原系统复核在稳定段内报告主体 mean/P95，并单列 >0.5 m 强异常；replay 以不重叠轮询周期组帧，六个 session×点位等权宏平均。LS 初值为基站几何中心；因果 gate 仅使用当前帧之前已接受的同站历史；点位真值、nearest_position_error_m 与异常标签只在估计完成后评分，防止真值泄漏。固定声速、声学中心坐标和高度误差仍混在绝对偏差中。"},
                {"id": "limits", "type": "markdown", "body": "## 限制、风险与下一阶段\n\n1. 真实重复数据只有 2 个 session、3 个静态点，不能确定生产门限。\n2. 没有动态小车的高频外部真值，EKF 动态收益尚未验证。\n3. 没有同步多通道原始音频，无法用本轮 CSV 直接评价 GCC-PHAT、SRP-PHAT、DOA 或峰值选择。\n4. 持续性 anchor/session bias 尚未解决，温湿度、通道 delay 与多径原因仍需拆分。\n\n下一阶段优先级：采 Session C 并冻结参数后盲测；扩展到 20–30 个静态点、每点 3 session、每 session 100–200 个完整周期；记录温湿度与 raw/compensated TOF；搭建 ≥10 Hz 动态真值并重复 3–5 次；最后完成真实 BSP/LoRa 接入和真机回归。"},
                {"id": "questions", "type": "markdown", "body": "## 中期答辩建议回答\n\n**目前做到哪一步？** 已从仿真可行性推进到真实静态跨 session 鲁棒性验证，且后端算法已有可运行 C 模块；尚未进入动态真实系统性能定型。\n\n**最有价值的结果是什么？** 两条真实异常因果链及其 replay 对照，证明单站 TOF 异常会导致米级跳变，也证明因果门限能压制瞬时尖峰。\n\n**当前最大技术问题是什么？** 持续性基站/场次偏差，不是单纯增加 EKF 平滑即可解决。\n\n**下一次里程碑是什么？** 用预先冻结的参数在独立 Session C 和动态真值实验上复验，并完成节点真机链路。"},
            ],
        },
        "snapshot": {
            "version": 1,
            "generatedAt": "2026-09-05T00:00:00+08:00",
            "status": "ready",
            "datasets": {"overview": overview, "position_chart": position_chart, "method_chart": method_chart, "gate_chart": gate_chart, "progress": progress, "quality": quality, "dynamic_groups": dynamic_groups},
            "accessIssues": [],
        },
    }
    (OUT / "artifact.json").write_text(json.dumps(artifact, ensure_ascii=False, indent=2), encoding="utf-8")

    (OUT / "SOURCE_NOTES.md").write_text(
        """# 中期汇报来源与复现说明\n\n- 报告生成入口：`code/maintenance/build_midterm_progress_report.py`。\n- 真实 replay：`results/real_data_replay/current/two_session_csv_robust_replay/`。\n- 动态轻量仿真：`results/dynamic_cart_simulation/current/dynamic_cart_acoustic_factor_sweeps/20260704_163114/batch_summary.csv`。\n- 波形级长跑：`results/acoustic_simulation/current/20260630_0125__tracking5__traj-rectangle__T-20s__N-200__rt035__snr20__noise-awgn__tof-hybrid_off-38__doa-mfpeak_spherical__main-unknown__ekf-fixv2__tag-longrun200/`。\n- C 模块：`code/embedded_ultrasonic_locator/`；2026-09-05 执行 `make test`，六组测试/诊断均通过。\n\n所有仿真指标均明确标为仿真证据；真实主体分布与强异常数量分开报告；门限扫描未使用独立 session，故仅作为探索候选。\n""",
        encoding="utf-8",
    )
    (OUT / "CHART_MAP.md").write_text(
        """# 图表映射\n\n| 报告段落 | 分析问题 | 图形 | 字段 | 支持的结论 |\n|---|---|---|---|---|\n| 真实静态数据 | session 与点位的 mean/P95 如何变化 | 分组柱状图 | session_point, metric, error_cm | 中心/左下改善，右上长尾恶化 |\n| replay 方法 | 不同稳健后端的典型误差与最坏风险 | 分组柱状图 | method, metric, error_cm | 因果门限综合最稳，Huber/LOO 存在大最大误差 |\n| 门限灵敏度 | 门限变化如何影响宏 P95 | 折线图 | gate_cm, macro_p95_cm | 0.15 m 是同数据探索最优，0.20 m 有效率更平衡 |\n""",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
