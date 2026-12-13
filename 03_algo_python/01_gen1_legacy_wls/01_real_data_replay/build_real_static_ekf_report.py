#!/usr/bin/env python3
"""把真实静态 EKF 实验结果整理为 Data Analytics 标准报告输入。

脚本只读取已经由 ``analyze_real_static_ekf_robust.py`` 生成并复核过的 CSV，构造
自包含 HTML 报告所需的 ``artifact.json``。报告中的图表全部使用原生数据集和字段
映射，便于读者查看精确值与来源，而不是把 PNG 当作唯一证据。
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import pandas as pd


def build_parser() -> argparse.ArgumentParser:
    """定义已完成实验目录和 artifact 输出文件。"""
    parser = argparse.ArgumentParser(description="生成真实静态 EKF 实验 HTML 报告输入")
    parser.add_argument("--result-dir", required=True, help="EKF 实验结果目录")
    parser.add_argument("--output", default="", help="artifact.json 路径；默认写入结果目录")
    return parser


def source(source_id: str, label: str, path: str, description: str) -> dict[str, object]:
    """创建不含本机绝对路径、可由 DuckDB 复读的规范 CSV 来源。"""
    return {
        "id": source_id,
        "label": label,
        "path": path,
        "query": {
            "engine": "duckdb",
            "language": "sql",
            "sql": f"SELECT * FROM read_csv_auto('{path}')",
            "description": description,
            "tables_used": [path],
            "filters": ["P1--P5", "2.5 s aggregation window", "height-aware slant-range geometry"],
        },
    }


def records(frame: pd.DataFrame) -> list[dict[str, object]]:
    """把 DataFrame 转为 JSON 安全记录，并将缺失数值统一写成 null。"""
    return json.loads(frame.to_json(orient="records", force_ascii=False))


def cm_columns(frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """复制结果表并把指定米制误差列换算为厘米，便于报告阅读。"""
    result = frame.copy()
    for column in columns:
        result[column.removesuffix("_m") + "_cm"] = result[column] * 100.0
    return result


def main() -> None:
    """读取汇总结果、构造报告叙事和原生图表/表格数据。"""
    args = build_parser().parse_args()
    result_dir = Path(args.result_dir)
    output = Path(args.output) if args.output else result_dir / "artifact.json"

    comparison = pd.read_csv(result_dir / "method_comparison.csv")
    selected = pd.read_csv(result_dir / "selected_ekf_config.csv").iloc[0]
    candidates = pd.read_csv(result_dir / "ekf_candidate_checks.csv")
    gate_curve = pd.read_csv(result_dir / "gate_curve.csv")
    selected_points = pd.read_csv(result_dir / "selected_ekf_summary_by_point.csv")
    ls_points = pd.read_csv(result_dir / "ls_summary_by_point.csv")
    calibration = pd.read_csv(result_dir / "leave_one_point_out_calibration.csv")

    # 方法图同时保留 P95、最大误差和异常率，让源数据比可视编码更丰富。
    method_data = cm_columns(comparison, ["mae_m", "p95_m", "max_m"])
    gate_data = cm_columns(gate_curve, ["mae_m", "p95_m"])

    # 逐点表把原始 LS 与最低 P95 EKF 放到同一行，并明确正差值代表 EKF 更差。
    lowest_points = selected_points[selected_points["config_label"] == "Lowest-P95 EKF"].copy()
    raw_ls = ls_points[(ls_points["method"] == "ls_raw") & (~ls_points["bias_calibrated"])].copy()
    point_data = lowest_points.merge(
        raw_ls[["point_id", "mae_m", "p95_m", "max_m"]],
        on="point_id",
        suffixes=("_ekf", "_ls"),
        validate="one_to_one",
    )
    for metric in ("mae", "p95", "max"):
        point_data[f"ekf_{metric}_cm"] = point_data[f"{metric}_m_ekf"] * 100.0
        point_data[f"ls_{metric}_cm"] = point_data[f"{metric}_m_ls"] * 100.0
        point_data[f"delta_{metric}_cm"] = point_data[f"ekf_{metric}_cm"] - point_data[f"ls_{metric}_cm"]
    point_data["accepted_pct"] = point_data["accepted_update_rate"] * 100.0
    point_data["fallback_pct"] = point_data["fallback_rate"] * 100.0
    point_data["rejected_frame_pct"] = point_data["rejected_anchor_frame_rate"] * 100.0

    # 两个代表 EKF 的运行诊断用于区分“误差低”与“更新机制健康”这两个问题。
    operation_data = (
        selected_points.groupby("config_label", as_index=False)
        .agg(
            accepted_update_rate=("accepted_update_rate", "mean"),
            rejected_anchor_frame_rate=("rejected_anchor_frame_rate", "mean"),
            fallback_rate=("fallback_rate", "mean"),
            no_update_rate=("no_update_rate", "mean"),
            median_recovery_s=("median_recovery_s", "mean"),
            anomaly_event_count=("anomaly_event_count", "sum"),
            recovered_event_count=("recovered_event_count", "sum"),
        )
    )
    for column in ("accepted_update_rate", "rejected_anchor_frame_rate", "fallback_rate", "no_update_rate"):
        operation_data[column.replace("_rate", "_pct")] = operation_data[column] * 100.0

    summary_data = pd.DataFrame(
        [
            {
                "passing_config_count": int(candidates["passes_adoption_gate"].sum()),
                "tested_config_count": int(len(candidates)),
                "lowest_ekf_p95_cm": float(selected["p95_m"] * 100.0),
                "ls_raw_p95_cm": float(method_data.loc[method_data["label"] == "LS raw", "p95_cm"].iloc[0]),
                "p95_improved_point_count": int(selected["p95_improved_point_count"]),
                "calibrated_huber_mae_cm": float(method_data.loc[method_data["label"] == "LS calibrated Huber", "mae_cm"].iloc[0]),
            }
        ]
    )
    calibration_data = calibration.copy()
    calibration_data["bias_cm"] = calibration_data["bias_m"] * 100.0
    calibration_data["robust_sigma_cm"] = calibration_data["shared_robust_sigma_m"] * 100.0

    # 来源路径使用新的真实数据结果分区，确保报告导出后仍能定位原始 CSV。
    result_prefix = "results/real_data_replay/current/real_static_range_study/20260720_ekf_gate_robust_stage"
    # 报告数据集另存为扁平 CSV，使来源面板中的 DuckDB 查询可以独立复读完全相同的行。
    report_datasets = {
        "report_summary_metrics.csv": summary_data,
        "report_method_data.csv": method_data,
        "report_gate_data.csv": gate_data,
        "report_point_comparison.csv": point_data,
        "report_operation_summary.csv": operation_data,
        "report_calibration_table.csv": calibration_data,
    }
    for filename, frame in report_datasets.items():
        frame.to_csv(result_dir / filename, index=False, encoding="utf-8")
    sources = [
        source("summary_source", "候选筛选报告指标", f"{result_prefix}/report_summary_metrics.csv", "120 组 EKF 参数采用门槛与关键指标。"),
        source("comparison_source", "方法对比报告数据", f"{result_prefix}/report_method_data.csv", "LS、稳健 LS、偏差校正 LS 和代表 EKF 的五点宏平均比较。"),
        source("gate_source", "门限扫描报告数据", f"{result_prefix}/report_gate_data.csv", "固定与自适应 range gate 的五点宏平均扫描。"),
        source("point_source", "逐点与运行诊断报告数据", f"{result_prefix}/report_point_comparison.csv", "最低 P95 EKF 与原始 LS 在 P1--P5 的逐点对照。"),
        source("operation_source", "更新与恢复报告数据", f"{result_prefix}/report_operation_summary.csv", "当前近似 EKF 与最低 P95 EKF 的更新、拒绝、fallback 和恢复诊断。"),
        source("calibration_source", "留一点偏差校正报告数据", f"{result_prefix}/report_calibration_table.csv", "每个验证点之外四点估计的基站偏差和稳健噪声尺度。"),
        {
            "id": "script_source",
            "label": "可复现实验脚本",
            "path": "code/real_data_replay/analyze_real_static_ekf_robust.py",
        },
    ]

    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    artifact = {
        "surface": "report",
        "manifest": {
            "version": 1,
            "surface": "report",
            "title": "真实静态声学定位：EKF、门限与离群处理实验",
            "description": "P1--P5、2.5 秒聚合窗口、height-aware 斜距模型的探索性静态验证。",
            "generatedAt": generated_at,
            "cards": [
                {"id": "passing", "description": "同时满足宏平均、跨点一致性、最差误差和有效率约束。", "dataset": "summary", "sourceId": "summary_source", "metrics": [{"label": "通过采用门槛", "field": "passing_config_count", "format": "number"}, {"label": "测试配置", "field": "tested_config_count", "format": "number"}]},
                {"id": "ekf_p95", "description": "最低 P95 的探索性 EKF；不代表已通过采用门槛。", "dataset": "summary", "sourceId": "summary_source", "metrics": [{"label": "最低 EKF P95", "field": "lowest_ekf_p95_cm", "format": "number"}, {"label": "原始 LS P95", "field": "ls_raw_p95_cm", "format": "number"}]},
                {"id": "point_count", "description": "最低 P95 EKF 相对原始 LS 真正降低 P95 的静态点数。", "dataset": "summary", "sourceId": "summary_source", "metrics": [{"label": "P95 改善点数", "field": "p95_improved_point_count", "format": "number"}]},
                {"id": "best_mae", "description": "留一点基站偏差校正后的 Huber LS 五点宏平均。", "dataset": "summary", "sourceId": "summary_source", "metrics": [{"label": "校准 Huber LS MAE", "field": "calibrated_huber_mae_cm", "format": "number"}]},
            ],
            "charts": [
                {"id": "method_mae", "title": "静态定位方法 MAE 对比", "subtitle": "五点等权宏平均，单位 cm。", "type": "bar", "dataset": "methods", "sourceId": "comparison_source", "intent": "comparison", "encodings": {"x": {"field": "label", "type": "nominal", "label": "方法"}, "y": {"field": "mae_cm", "type": "quantitative", "label": "MAE", "format": "number", "unit": "cm"}}},
                {"id": "gate_p95", "title": "Range gate 扫描", "subtitle": "无偏差校正、无稳健预处理、允许 fallback；五点宏平均 P95。", "type": "line", "dataset": "gates", "sourceId": "gate_source", "intent": "trend", "encodings": {"x": {"field": "gate_m", "type": "quantitative", "label": "Range gate", "format": "number", "unit": "m"}, "y": {"field": "p95_cm", "type": "quantitative", "label": "P95", "format": "number", "unit": "cm"}, "color": {"field": "gate_mode", "type": "nominal", "label": "门限模式"}}},
            ],
            "tables": [
                {"id": "point_detail", "title": "最低 P95 EKF 的逐点对照", "subtitle": "误差差值为 EKF−LS；正值表示 EKF 更差。", "dataset": "points", "sourceId": "point_source", "defaultSort": {"field": "point_id", "direction": "asc"}, "columns": [{"field": "point_id", "label": "静态点", "type": "text"}, {"field": "ls_mae_cm", "label": "LS MAE (cm)", "format": "number"}, {"field": "ekf_mae_cm", "label": "EKF MAE (cm)", "format": "number"}, {"field": "delta_mae_cm", "label": "MAE 差值 (cm)", "format": "number", "movement": True}, {"field": "ls_p95_cm", "label": "LS P95 (cm)", "format": "number"}, {"field": "ekf_p95_cm", "label": "EKF P95 (cm)", "format": "number"}, {"field": "accepted_pct", "label": "接受更新 (%)", "format": "number"}, {"field": "fallback_pct", "label": "Fallback (%)", "format": "number"}]},
                {"id": "operation_detail", "title": "代表 EKF 的更新与恢复诊断", "dataset": "operations", "sourceId": "operation_source", "defaultSort": {"field": "config_label", "direction": "asc"}, "columns": [{"field": "config_label", "label": "配置", "type": "text"}, {"field": "accepted_update_pct", "label": "接受更新 (%)", "format": "number"}, {"field": "rejected_anchor_frame_pct", "label": "发生拒绝的帧 (%)", "format": "number"}, {"field": "fallback_pct", "label": "Fallback (%)", "format": "number"}, {"field": "no_update_pct", "label": "无更新 (%)", "format": "number"}, {"field": "median_recovery_s", "label": "恢复时间宏均值 (s)", "format": "number"}, {"field": "anomaly_event_count", "label": "异常事件", "format": "number"}, {"field": "recovered_event_count", "label": "已恢复事件", "format": "number"}]},
                {"id": "calibration_detail", "title": "留一点基站偏差估计", "subtitle": "每行验证点均被排除在其校准训练集之外。", "dataset": "calibration", "sourceId": "calibration_source", "defaultSort": {"field": "held_out_point", "direction": "asc"}, "columns": [{"field": "held_out_point", "label": "验证点", "type": "text"}, {"field": "anchor_id", "label": "基站", "format": "number"}, {"field": "bias_cm", "label": "固定偏差 (cm)", "format": "number"}, {"field": "robust_sigma_cm", "label": "稳健 σ (cm)", "format": "number"}, {"field": "training_points", "label": "校准训练点", "type": "text"}]},
            ],
            "sources": sources,
            "blocks": [
                {"id": "title", "type": "markdown", "body": "# 真实静态声学定位：EKF、门限与离群处理实验\n\nP1--P5，2.5 秒聚合窗口，height-aware 三维斜距观测。"},
                {"id": "summary_text", "type": "markdown", "body": "## 结论先行\n\n**当前数据不支持用 acoustic-only EKF 替换静态 LS。** 120 组 EKF 配置没有一组通过预设采用门槛。宏平均 P95 最低的配置只改善 2/5 个点，并且最差点最大误差略有增加。静态数据中最好的误差结果来自留一点偏差校正后的 Huber LS，而不是 EKF。"},
                {"id": "metrics", "type": "metric-strip", "cardIds": ["passing", "ekf_p95", "point_count", "best_mae"]},
                {"id": "method_text", "type": "markdown", "body": "## LS 与 acoustic-only EKF\n\n校准 Huber LS 的宏平均 MAE 最低。当前近似 EKF（0.5 m、自适应门限、无偏差校正、允许 fallback）反而高于原始 LS；最低 P95 EKF 也没有取得跨点一致改善。因此 EKF 在本批静态日志中的价值主要是暴露门控和恢复机制，而非提升定位精度。"},
                {"id": "method_chart", "type": "chart", "chartId": "method_mae"},
                {"id": "point_text", "type": "markdown", "body": "## 跨静态点稳定性\n\n最低 P95 EKF 在 P2、P3 有改善，但 P1、P4、P5 变差。P2 的长日志与大异常主导最大误差风险，而五点宏平均又刻意避免长日志支配总体指标；两种视角必须同时保留。"},
                {"id": "point_table", "type": "table", "tableId": "point_detail"},
                {"id": "gate_text", "type": "markdown", "body": "## 门限、稳健处理与 fallback\n\n在允许 fallback 时，0.1 m 严格门限可略降宏平均 P95，但会显著提高发生基站拒绝的帧比例。0.1 m 下固定与自适应门限结果相同；固定门限在 0.5--1.0 m 区间略有劣化，自适应门限更平稳。Huber innovation 没有超过无稳健加权的最低 P95，四基站 leave-one-out 预剔除更差且更依赖 fallback。关闭 fallback 的严格门限配置会长时间无更新并产生漂移，说明当前静态链路对 fallback 有实质依赖。"},
                {"id": "gate_chart", "type": "chart", "chartId": "gate_p95"},
                {"id": "operation_text", "type": "markdown", "body": "## 更新接受与异常恢复\n\n最低 P95 配置通过更严格拒绝与更高 fallback 换取尾部误差下降；它并未缩短异常后的恢复时间。异常事件按任一原始测距绝对误差超过 0.20 m 定义，目前事件数很少，恢复指标只可作探索性参考。"},
                {"id": "operation_table", "type": "table", "tableId": "operation_detail"},
                {"id": "bias_text", "type": "markdown", "body": "## 基站偏差校正\n\n偏差校正使用 leave-one-point-out：每次完全排除验证点，只用其余四个静态点估计每个基站的中位固定偏差和共享 MAD 噪声尺度。这避免了验证点真值泄漏，但五个空间点仍不足以证明偏差在位置、时间和温度上恒定。"},
                {"id": "calibration_table", "type": "table", "tableId": "calibration_detail"},
                {"id": "limitations", "type": "markdown", "body": "## 适用边界与下一步\n\n- 所有数据均为静态点，只能验证收敛、静态稳定性和异常抑制，不能证明动态跟踪。\n- 2.5 秒聚合窗口会重复使用旧测距，连续 EKF 观测并非独立样本。\n- 当前 replay 包中的 `range_meas` 更准确应理解为 `range_slant_m`，即 `TOF × 等效声速` 得到的三维斜距；height-aware 结果只验证斜距数据与三维模型更匹配，不能推断生产算法遗漏高度补偿。\n- 参数选择与评价共享五个静态点；虽采用留一点校准，仍没有独立最终测试场景。\n- 建议当前保留 LS 基线，优先验证偏差校正 + Huber LS；等获得动态轨迹、同步真值与更多异常事件后，再评价 EKF 动态收益和恢复性能。"},
                {"id": "reproducibility", "type": "markdown", "sourceId": "script_source", "body": "## 可复现性\n\n主脚本保存 600 条逐点参数汇总、3968 条代表配置逐帧轨迹、留一点校准表、输入 SHA-256 和全部指标。脚本仅用真值进行离线评分、训练折校准与异常事件标注，验证点估计器初始化、门控和离群判断不读取真值 x/y。"},
            ],
        },
        "snapshot": {
            "version": 1,
            "generatedAt": generated_at,
            "status": "ready",
            "datasets": {
                "summary": records(summary_data),
                "methods": records(method_data),
                "gates": records(gate_data),
                "points": records(point_data),
                "operations": records(operation_data),
                "calibration": records(calibration_data),
            },
        },
        "sources": sources,
    }
    output.write_text(json.dumps(artifact, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"报告 artifact 已生成：{output}")


if __name__ == "__main__":
    main()
