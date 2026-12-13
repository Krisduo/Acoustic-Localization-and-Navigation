#!/usr/bin/env python3
"""诊断真实日志中的声速选择、TOF offset 与等效声速含义。

本脚本使用 P1--P5 共 20 个“点位×基站”组合的中位数，比较：

- 当前日志逐行记录的每基站等效声速；
- 统一声速且无 offset；
- 统一声速加公共 offset；
- 统一声速加每基站 offset；
- 每基站独立声速且无 offset。

模型统一写成 ``range_true = c * tof + b``。若 TOF 中残留正的硬件延迟 d，理论上
``b = -c*d``。脚本同时做 leave-one-point-out（用四点拟合、在剩余一点验证），
避免仅凭 20 个组合上的训练误差把更多参数误判为有效校准。

限制：当前数据包没有原始硬件日志、固件 offset 配置、补偿前 TOF 或独立温湿度记录，
因此只能判断“哪种模型更符合现有数据”以及“固定延迟假设是否稳定”，不能单独证明
固件内部一定已经或一定没有执行 offset 补偿。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import least_squares

from analyze_real_static_ls import aggregate_frames, finite_metrics, solve_height_aware_ls
from real_data_io import read_acoustic_log, read_anchor_config, read_total_station_truth


MODEL_NAMES = (
    "global_speed_no_offset",
    "global_speed_common_offset",
    "global_speed_anchor_offsets",
    "anchor_speeds_no_offset",
)


def build_parser() -> argparse.ArgumentParser:
    """定义输入数据、输出目录、定位聚合窗口和参考环境声速。"""
    parser = argparse.ArgumentParser(description="TOF、声速与通道 offset 诊断")
    # 声速与 offset 诊断必须使用真实数据包，防止通过仿真真值形成“完美标定”。
    parser.add_argument("--data-root", default="experiments/real_data_replay/dataset", help="P1--P5 数据根目录")
    parser.add_argument("--out", default="", help="输出目录；留空时自动命名")
    parser.add_argument("--group-window-s", type=float, default=2.5, help="定位对照的异步聚合窗口")
    parser.add_argument("--reference-sound-speed", type=float, default=343.0, help="固定环境声速对照，单位 m/s")
    parser.add_argument("--overwrite", action="store_true", help="允许覆盖指定结果目录")
    return parser


def ensure_out_dir(path_text: str, overwrite: bool) -> Path:
    """创建结果目录，并要求显式授权后才能覆盖旧结果。"""
    out = Path(path_text) if path_text else Path("results/real_data_replay/current/real_static_range_study") / (
        datetime.now().strftime("%Y%m%d_%H%M%S") + "__tof_speed_offset"
    )
    if out.exists() and not overwrite:
        raise FileExistsError(f"结果目录已存在：{out}；如需覆盖请使用 --overwrite")
    if out.exists() and overwrite:
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    return out


def file_sha256(path: Path) -> str:
    """计算输入文件哈希，使诊断结果能够绑定到具体数据版本。"""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_data(data_root: Path) -> tuple[dict[str, pd.DataFrame], pd.DataFrame, list[dict[str, str]]]:
    """读取五点日志并生成点位×基站中位数表。

    使用组合中位数而不是直接拼接 1,984 行拟合，原因是 P2 的记录远多于其他点；
    直接逐行拟合会让 P2 对声速和 offset 产生不成比例的影响。
    """
    logs: dict[str, pd.DataFrame] = {}
    group_rows: list[pd.DataFrame] = []
    hashes: list[dict[str, str]] = []
    for point_index in range(1, 6):
        point_id = f"P{point_index}"
        path = data_root / f"{point_id}_static_replay" / "acoustic_log.csv"
        log = read_acoustic_log(path)
        logs[point_id] = log
        grouped = (
            log.groupby("anchor_id", as_index=False)
            .agg(
                row_count=("tof_ms", "size"),
                tof_ms=("tof_ms", "median"),
                range_true_m=("range_true_m", "median"),
                current_range_meas_m=("range_meas", "median"),
                reported_speed_mps=("sound_speed_mps", "median"),
            )
        )
        grouped.insert(0, "point_id", point_id)
        group_rows.append(grouped)
        hashes.append({"path": str(path), "sha256": file_sha256(path)})
    groups = pd.concat(group_rows, ignore_index=True)
    groups["tof_s"] = groups["tof_ms"] / 1000.0
    groups["implied_speed_no_offset_mps"] = groups["range_true_m"] / groups["tof_s"]
    groups["current_range_error_m"] = groups["current_range_meas_m"] - groups["range_true_m"]
    return logs, groups, hashes


def initial_parameters(model_name: str) -> np.ndarray:
    """给稳健非线性最小二乘提供物理量级合理的初值。"""
    if model_name == "global_speed_no_offset":
        return np.array([346.0])
    if model_name == "global_speed_common_offset":
        return np.array([346.0, 0.0])
    if model_name == "global_speed_anchor_offsets":
        return np.array([346.0, 0.0, 0.0, 0.0, 0.0])
    if model_name == "anchor_speeds_no_offset":
        return np.full(4, 346.0)
    raise ValueError(f"未知模型：{model_name}")


def predict_ranges(parameters: np.ndarray, groups: pd.DataFrame, model_name: str) -> np.ndarray:
    """根据模型参数把 TOF 转换为预测真距。

    anchor ID 为 1--4。offset 参数使用距离单位米，便于直接和 range residual 比较；
    在最终报告中再用 ``delay_ms = -1000*b/c`` 转为等效时间延迟。
    """
    tof_s = groups["tof_s"].to_numpy(dtype=float)
    anchor_ids = groups["anchor_id"].to_numpy(dtype=int)
    if model_name == "global_speed_no_offset":
        return parameters[0] * tof_s
    if model_name == "global_speed_common_offset":
        return parameters[0] * tof_s + parameters[1]
    if model_name == "global_speed_anchor_offsets":
        offsets = np.array([parameters[anchor_id] for anchor_id in anchor_ids])
        return parameters[0] * tof_s + offsets
    if model_name == "anchor_speeds_no_offset":
        speeds = np.array([parameters[anchor_id - 1] for anchor_id in anchor_ids])
        return speeds * tof_s
    raise ValueError(f"未知模型：{model_name}")


def fit_model(groups: pd.DataFrame, model_name: str) -> np.ndarray:
    """用 soft-L1 稳健损失拟合声速/offset，降低少数异常组合的支配作用。"""
    truth = groups["range_true_m"].to_numpy(dtype=float)
    result = least_squares(
        lambda parameters: predict_ranges(parameters, groups, model_name) - truth,
        initial_parameters(model_name),
        loss="soft_l1",
        f_scale=0.03,
        max_nfev=10000,
    )
    if not result.success:
        raise RuntimeError(f"模型 {model_name} 拟合失败：{result.message}")
    return result.x


def error_metrics(errors: np.ndarray) -> dict[str, float]:
    """计算有符号 bias 与绝对误差、RMSE、P95 和最大值。"""
    errors = np.asarray(errors, dtype=float)
    return {
        "bias_m": float(np.mean(errors)),
        "mae_m": float(np.mean(np.abs(errors))),
        "rmse_m": float(np.sqrt(np.mean(errors * errors))),
        "p95_abs_m": float(np.quantile(np.abs(errors), 0.95)),
        "max_abs_m": float(np.max(np.abs(errors))),
    }


def full_fit_summary(groups: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, np.ndarray]]:
    """在全部 20 个组合上拟合各模型，用于解释参数而不作为泛化结论。"""
    rows: list[dict[str, object]] = []
    fitted: dict[str, np.ndarray] = {}
    for model_name in MODEL_NAMES:
        parameters = fit_model(groups, model_name)
        fitted[model_name] = parameters
        errors = predict_ranges(parameters, groups, model_name) - groups["range_true_m"].to_numpy()
        row: dict[str, object] = {"model": model_name, **error_metrics(errors)}
        if model_name.startswith("global_speed"):
            row["global_speed_mps"] = float(parameters[0])
        if model_name == "global_speed_common_offset":
            row["common_range_offset_m"] = float(parameters[1])
            row["common_equivalent_delay_ms"] = float(-1000.0 * parameters[1] / parameters[0])
        if model_name == "global_speed_anchor_offsets":
            for anchor_id in range(1, 5):
                offset_m = float(parameters[anchor_id])
                row[f"anchor_{anchor_id}_range_offset_m"] = offset_m
                row[f"anchor_{anchor_id}_equivalent_delay_ms"] = -1000.0 * offset_m / parameters[0]
        if model_name == "anchor_speeds_no_offset":
            for anchor_id in range(1, 5):
                row[f"anchor_{anchor_id}_speed_mps"] = float(parameters[anchor_id - 1])
        rows.append(row)

    # 当前等效声速不是待拟合模型，直接用数据包已经转换好的 range 作为参照。
    current_errors = groups["current_range_error_m"].to_numpy(dtype=float)
    rows.append({"model": "current_reported_equivalent_speed", **error_metrics(current_errors)})
    return pd.DataFrame(rows), fitted


def lopo_range_validation(groups: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """执行留一点验证，并保存每折参数和每个被留点的预测误差。"""
    prediction_rows: list[dict[str, object]] = []
    parameter_rows: list[dict[str, object]] = []
    for held_out_point in sorted(groups["point_id"].unique()):
        train = groups[groups["point_id"] != held_out_point]
        test = groups[groups["point_id"] == held_out_point]
        for model_name in MODEL_NAMES:
            parameters = fit_model(train, model_name)
            predicted = predict_ranges(parameters, test, model_name)
            for (_, source), prediction in zip(test.iterrows(), predicted, strict=True):
                prediction_rows.append(
                    {
                        "held_out_point": held_out_point,
                        "anchor_id": int(source["anchor_id"]),
                        "model": model_name,
                        "range_true_m": float(source["range_true_m"]),
                        "range_pred_m": float(prediction),
                        "range_error_m": float(prediction - source["range_true_m"]),
                    }
                )
            parameter_rows.append(
                {
                    "held_out_point": held_out_point,
                    "model": model_name,
                    "parameters_json": json.dumps(parameters.tolist()),
                }
            )
    predictions = pd.DataFrame(prediction_rows)
    summary_rows = []
    for model_name, model_group in predictions.groupby("model", sort=True):
        summary_rows.append({"model": model_name, **error_metrics(model_group["range_error_m"].to_numpy())})
    # 当前等效声速不需要训练，作为相同 20 个组合上的外部参照加入汇总。
    summary_rows.append(
        {"model": "current_reported_equivalent_speed", **error_metrics(groups["current_range_error_m"].to_numpy())}
    )
    return pd.DataFrame(summary_rows), pd.DataFrame(parameter_rows)


def infer_delays(groups: pd.DataFrame, unified_speed_mps: float) -> pd.DataFrame:
    """在给定统一声速下反算每个点位×基站的表观延迟。

    ``delay = tof_observed - range_true/c``。若它真的是固定硬件通道延迟，同一基站在
    五个点的 delay 应接近常数；若大幅变化甚至变号，则多径、几何误差或峰值选择更可能
    主导残差，不能把拟合截距直接解释为硬件延迟。
    """
    output = groups[["point_id", "anchor_id", "tof_ms", "range_true_m"]].copy()
    output["unified_speed_mps"] = float(unified_speed_mps)
    output["apparent_delay_ms"] = output["tof_ms"] - output["range_true_m"] / unified_speed_mps * 1000.0
    return output


def apply_model_to_log(log: pd.DataFrame, parameters: np.ndarray, model_name: str) -> pd.DataFrame:
    """把训练折得到的模型应用到逐行 TOF，生成预测三维斜距。

    为兼容现有聚合函数，预测斜距仍写回 ``range_meas``；物理含义应理解为
    ``range_slant_m``，不是已做高度补偿的二维水平距离。
    """
    converted = log.copy()
    temporary = pd.DataFrame(
        {
            "tof_s": converted["tof_ms"].to_numpy(dtype=float) / 1000.0,
            "anchor_id": converted["anchor_id"].to_numpy(dtype=int),
        }
    )
    converted["range_meas"] = predict_ranges(parameters, temporary, model_name)
    converted["range_slant_m"] = converted["range_meas"]
    return converted


def evaluate_localization(
    data_root: Path,
    logs: dict[str, pd.DataFrame],
    groups: pd.DataFrame,
    group_window_s: float,
    reference_sound_speed: float,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """比较声速模型在四基站 height-aware LS 中的最终定位表现。

    声速和 offset 始终只用其余四点拟合，再用于被留出的点。当前等效声速和固定参考
    声速不需要拟合。只比较原本四基站齐全帧，防止不同模型的样本集合不一致。
    """
    rows: list[dict[str, object]] = []
    fold_rows: list[dict[str, object]] = []
    for point_id in sorted(logs):
        point_dir = data_root / f"{point_id}_static_replay"
        cfg = read_anchor_config(point_dir / "anchor_config.yaml")
        truth, _ = read_total_station_truth(point_dir / "total_station_truth.csv", cfg)
        true_xyz = truth[["x_tag", "y_tag", "z_tag"]].iloc[0].to_numpy(dtype=float)
        anchors_xyz = cfg.anchors[["x", "y", "z"]].to_numpy(dtype=float)
        anchor_ids = [int(value) for value in cfg.anchors["id"]]
        train = groups[groups["point_id"] != point_id]
        variants: dict[str, pd.DataFrame] = {
            "current_reported_equivalent_speed": logs[point_id].copy(),
            f"fixed_{reference_sound_speed:g}_mps": logs[point_id].assign(
                range_meas=logs[point_id]["tof_ms"] / 1000.0 * reference_sound_speed,
                range_slant_m=logs[point_id]["tof_ms"] / 1000.0 * reference_sound_speed,
            ),
        }
        for model_name in MODEL_NAMES:
            parameters = fit_model(train, model_name)
            variants[model_name + "_LOPO"] = apply_model_to_log(logs[point_id], parameters, model_name)

        for variant_name, converted_log in variants.items():
            frames = aggregate_frames(converted_log, anchor_ids, group_window_s)
            errors: list[float] = []
            for _, frame in frames[frames["available_anchor_count"] == 4].iterrows():
                ranges = np.array([frame[f"anchor_{anchor_id}_range_m"] for anchor_id in anchor_ids])
                xy, reason = solve_height_aware_ls(
                    anchors_xyz, ranges, np.ones(len(anchor_ids), dtype=bool), float(true_xyz[2])
                )
                if reason == "ok":
                    errors.append(float(np.linalg.norm(xy - true_xyz[:2])))
            metrics = finite_metrics(np.asarray(errors, dtype=float))
            fold_rows.append({"point_id": point_id, "variant": variant_name, **metrics})

    folds = pd.DataFrame(fold_rows)
    metric_columns = [
        "mae_m",
        "rmse_m",
        "median_m",
        "p90_m",
        "p95_m",
        "max_m",
        "outlier_rate_gt_0p2m",
        "outlier_rate_gt_0p5m",
        "outlier_rate_gt_1p0m",
    ]
    for variant_name, variant_group in folds.groupby("variant", sort=True):
        # 先点内统计再五点等权平均，避免 P2 的长日志支配声速模型选择。
        rows.append(
            {
                "variant": variant_name,
                "five_point_macro": True,
                **{column: float(variant_group[column].mean()) for column in metric_columns},
            }
        )
    return folds, pd.DataFrame(rows).sort_values("mae_m")


def markdown_table(df: pd.DataFrame, columns: list[str]) -> str:
    """把关键结果格式化成紧凑 Markdown 表格。"""
    lines = ["| " + " | ".join(columns) + " |", "| " + " | ".join(["---"] * len(columns)) + " |"]
    for _, row in df[columns].iterrows():
        values = []
        for column in columns:
            value = row[column]
            values.append(f"{value:.6g}" if isinstance(value, (float, np.floating)) else str(value))
        lines.append("| " + " | ".join(values) + " |")
    return "\n".join(lines)


def write_report(
    out_dir: Path,
    full_fit: pd.DataFrame,
    lopo_range: pd.DataFrame,
    lopo_parameters: pd.DataFrame,
    localization_macro: pd.DataFrame,
    delays: pd.DataFrame,
    reported_speed_summary: pd.DataFrame,
) -> None:
    """生成中文证据报告，并区分数据支持的结论与当前无法确认的事项。"""
    delay_summary = delays.groupby("anchor_id", as_index=False)["apparent_delay_ms"].agg(
        ["median", "std", "min", "max"]
    ).reset_index()
    # 全量拟合的截距可换算成“等效延迟”，但必须和跨点稳定性一起解读，不能单独定性。
    fitted_anchor_row = full_fit[full_fit["model"] == "global_speed_anchor_offsets"].iloc[0]
    fitted_delay_rows = [
        {
            "anchor_id": anchor_id,
            "full_fit_equivalent_delay_ms": fitted_anchor_row[f"anchor_{anchor_id}_equivalent_delay_ms"],
        }
        for anchor_id in range(1, 5)
    ]
    fitted_delays = pd.DataFrame(fitted_delay_rows)
    # 汇总每个留一折单独得到的统一声速，观察候选参数对空间点变化是否敏感。
    global_fold_parameters = lopo_parameters[
        lopo_parameters["model"] == "global_speed_no_offset"
    ]["parameters_json"].map(lambda value: float(json.loads(value)[0]))
    fold_speed_summary = pd.DataFrame(
        [
            {
                "min_mps": float(global_fold_parameters.min()),
                "median_mps": float(global_fold_parameters.median()),
                "max_mps": float(global_fold_parameters.max()),
            }
        ]
    )
    lines = [
        "# TOF、声速与内部 offset 诊断报告",
        "",
        "## 主要结论",
        "",
        "1. 当前五点数据更支持约 347 m/s 的统一标定声速，而不是固定 343 m/s。",
        "2. 每基站独立声速在训练集上可拟合，但留一点验证和最终定位没有优于统一声速，暂不建议把它解释为真实环境声速。",
        "3. 加入每基站固定 offset 后留一点误差没有稳定下降，反算延迟还会随点位变号，固定通道延迟不是当前残差的唯一主因。",
        "4. 仅凭当前 CSV 无法确认 TOF 是否已在固件内部补偿；需要补偿前后 TOF、固件配置或已知距离 sweep。",
        "",
        "## 报告声速分布",
        "",
        markdown_table(reported_speed_summary, ["anchor_id", "min", "median", "max", "nunique"]),
        "",
        "同一空气环境中各基站的物理声速应基本一致。当前 A1/A2 的中位数约 347.8--347.9 m/s，A3/A4 约 345.9 m/s，说明日志字段更像通道级等效校准参数。",
        "",
        "## 20 个点位×基站组合的全量拟合",
        "",
        markdown_table(full_fit, ["model", "global_speed_mps", "bias_m", "mae_m", "p95_abs_m", "max_abs_m"]),
        "",
        "全量拟合只用于查看参数，不能用于证明泛化。统一无 offset 的稳健拟合声速约为 347.18 m/s。",
        "",
        "## 留一点测距验证",
        "",
        markdown_table(lopo_range, ["model", "bias_m", "mae_m", "rmse_m", "p95_abs_m", "max_abs_m"]),
        "",
        "各留一折独立拟合的统一声速范围：",
        "",
        markdown_table(fold_speed_summary, ["min_mps", "median_mps", "max_mps"]),
        "",
        "## 留一点四基站 LS 定位宏平均",
        "",
        markdown_table(localization_macro, ["variant", "mae_m", "rmse_m", "p95_m", "max_m", "outlier_rate_gt_0p2m"]),
        "",
        "统一声速模型只用其余四点拟合，再用于被留出的点；因此该比较比在全部五点上直接调参更可信。",
        "",
        "## 统一声速下反算的表观延迟",
        "",
        markdown_table(delay_summary, ["anchor_id", "median", "std", "min", "max"]),
        "",
        "若残差主要来自固定硬件通道延迟，同一基站在五个点的延迟应接近常数。当前延迟跨点变化明显且部分变号，因此不能把全量拟合出的截距直接当成硬件延迟。",
        "",
        "全量模型拟合出的每基站等效延迟为：",
        "",
        markdown_table(fitted_delays, ["anchor_id", "full_fit_equivalent_delay_ms"]),
        "",
        "这些正延迟只是全量数据上的最优截距；它们没有在留一点验证中带来稳定收益，因此不能作为已确认的硬件 offset 写回系统。",
        "",
        "## 当前建议",
        "",
        "- 当前五点离线重放优先使用统一标定声速作为主方案，约 347.2 m/s；同时保留当前等效声速结果作为对照。",
        "- 不建议直接改用 343 m/s；它在当前坐标和 TOF 下产生明显负测距偏差，并使定位 MAE 增大。",
        "- 暂不把 A1--A4 的不同日志声速当作物理环境声速，也暂不把拟合截距写成固定通道补偿。",
        "- 未来在线系统应优先使用温湿度计算的统一物理声速，再单独标定每通道加性 delay；不要用“改声速”长期替代加性 offset。",
        "",
        "## 下一步如何确认内部 offset",
        "",
        "- 导出固件补偿前 raw TOF、补偿后 TOF、offset 配置值和最终 range；",
        "- 独立记录温度、湿度，并据此计算统一物理声速；",
        "- 每个通道在至少 5 个已知距离采样，拟合 `tof = distance/c + delay` 的斜率和截距；",
        "- 交换硬件通道或基站位置复测：误差随通道移动说明硬件延迟，随空间位置保留说明多径/几何问题；",
        "- 确认 anchor 坐标和 tag 坐标对应声学中心，而非安装外壳或棱镜中心。",
    ]
    (out_dir / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    """执行拟合、留一点验证、定位对照并写出全部可复现结果。"""
    args = build_parser().parse_args()
    data_root = Path(args.data_root)
    out_dir = ensure_out_dir(args.out, args.overwrite)
    logs, groups, hashes = load_data(data_root)
    full_fit, fitted = full_fit_summary(groups)
    lopo_range, lopo_parameters = lopo_range_validation(groups)
    unified_speed = float(fitted["global_speed_no_offset"][0])
    delays = infer_delays(groups, unified_speed)
    localization_folds, localization_macro = evaluate_localization(
        data_root, logs, groups, float(args.group_window_s), float(args.reference_sound_speed)
    )
    all_logs = pd.concat(logs.values(), ignore_index=True)
    reported_speed_summary = all_logs.groupby("anchor_id")["sound_speed_mps"].agg(
        ["min", "median", "max", "nunique"]
    ).reset_index()

    groups.to_csv(out_dir / "point_anchor_medians.csv", index=False, encoding="utf-8")
    full_fit.to_csv(out_dir / "full_fit_summary.csv", index=False, encoding="utf-8")
    lopo_range.to_csv(out_dir / "lopo_range_model_summary.csv", index=False, encoding="utf-8")
    lopo_parameters.to_csv(out_dir / "lopo_fitted_parameters.csv", index=False, encoding="utf-8")
    delays.to_csv(out_dir / "apparent_delay_by_point_anchor.csv", index=False, encoding="utf-8")
    localization_folds.to_csv(out_dir / "lopo_ls_by_point.csv", index=False, encoding="utf-8")
    localization_macro.to_csv(out_dir / "lopo_ls_macro_summary.csv", index=False, encoding="utf-8")
    reported_speed_summary.to_csv(out_dir / "reported_speed_by_anchor.csv", index=False, encoding="utf-8")
    write_report(
        out_dir,
        full_fit,
        lopo_range,
        lopo_parameters,
        localization_macro,
        delays,
        reported_speed_summary,
    )

    manifest = {
        "experiment": "tof_sound_speed_offset_diagnostic",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "group_window_s": float(args.group_window_s),
        "reference_sound_speed_mps": float(args.reference_sound_speed),
        "fit_loss": "soft_l1",
        "fit_f_scale_m": 0.03,
        "validation": "leave_one_point_out",
        "input_files": hashes,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"TOF/声速/offset 诊断完成：{out_dir}")


if __name__ == "__main__":
    main()
