"""两轮现场 replay 的关键数据口径回归测试。

测试只验证容易被后续重构破坏的规则：Excel serial 时间戳、点位坐标符号、原始基站
到物理坐标映射以及“不重叠轮询帧”定义。它不把当前实验指标固化成算法正确性的真值，
避免将一次参数结果误当成永久验收门槛。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

CODE_DIR = Path(__file__).resolve().parents[1]
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from analyze_two_session_replay import (
    ANCHORS_XYZ,
    POINT_TRUTH,
    RAW_BS_TO_ANCHOR_INDEX,
    make_polling_frames,
    mark_stable_segment,
    normalize_point_label,
    parse_excel_timestamp,
    timestamp_seconds,
)


class TwoSessionReplayRulesTest(unittest.TestCase):
    """覆盖坐标、时间和轮询分帧的实验不变量。"""

    def test_point_label_uses_software_negative_x(self) -> None:
        """中文 sheet 名应关联到软件坐标系负 x 真值。"""
        label = normalize_point_label("（8.116，5.04）")
        np.testing.assert_allclose(POINT_TRUTH[label], [-8.116, 5.04, 0.0])

    def test_damaged_excel_serial_is_invalid(self) -> None:
        """timestamp=8 不能被当成 1900 年的有效现场时间。"""
        self.assertTrue(pd.isna(parse_excel_timestamp(8)))
        self.assertEqual(parse_excel_timestamp(46234).date().isoformat(), "2026-07-31")

    def test_raw_bs_mapping_matches_geometry(self) -> None:
        """原始 BS1 必须映射到右上角配置 A3，而不是配置 A1。"""
        self.assertEqual(RAW_BS_TO_ANCHOR_INDEX, {1: 2, 2: 3, 3: 0, 4: 1})
        np.testing.assert_allclose(ANCHORS_XYZ[RAW_BS_TO_ANCHOR_INDEX[1], :2], [-9.92, 6.72])

    def test_polling_rows_become_one_non_overlapping_frame(self) -> None:
        """四条异步基站行应形成一个定位帧，不能按四个独立样本计数。"""
        base = pd.Timestamp("2026-08-06 12:00:00")
        rows = []
        for index, raw_bs_id in enumerate((1, 2, 3, 4)):
            rows.append(
                {
                    "session_id": "S2",
                    "point_label": "4.5,3.36",
                    "timestamp_valid": 1,
                    "in_position_time_window": 1,
                    "in_stable_position_time_window": 1,
                    "timestamp_dt": base + pd.Timedelta(seconds=0.5 * index),
                    "tof_ms": 10.0 + index,
                    "raw_bs_id": raw_bs_id,
                    "bs_group_idx": index,
                }
            )
        frames = make_polling_frames(pd.DataFrame(rows), 346.0)
        self.assertEqual(len(frames), 1)
        self.assertEqual(int(frames.iloc[0]["unique_anchor_count"]), 4)
        self.assertEqual(int(frames.iloc[0]["raw_row_count"]), 4)

    def test_stable_segment_does_not_delete_later_outlier(self) -> None:
        """稳定段开始后的异常必须继续保留，而不是在第二次超限处截断。"""
        base = pd.Timestamp("2026-08-06 12:00:00")
        frame = pd.DataFrame(
            {
                "timestamp_valid": 1,
                "timestamp_dt": [base + pd.Timedelta(seconds=i) for i in range(13)],
                "position_error_m": [1.0, 1.0] + [0.1] * 10 + [2.0],
            }
        )
        stable = mark_stable_segment(frame)
        self.assertEqual(stable.tolist(), [0, 0] + [1] * 11)

    def test_microsecond_datetime_keeps_seconds_unit(self) -> None:
        """CSV 的 datetime64[us] 不能让 2 秒间隔缩小成 0.002 秒。"""
        values = pd.Series(pd.to_datetime(["2026-08-06 12:00:00", "2026-08-06 12:00:02"]))
        values = values.astype("datetime64[us]")
        seconds = timestamp_seconds(values)
        self.assertAlmostEqual(float(seconds[1] - seconds[0]), 2.0, places=6)


if __name__ == "__main__":
    unittest.main()
