#!/usr/bin/env python3
"""真实静态实验 HTML 报告的浏览器级交互与窄屏 QA。

这个脚本补齐上一阶段因缺少 Chromium 而未执行的检查。它使用 Playwright 打开已经生成的
自包含 ``report.html``，分别在桌面宽度和手机窄屏宽度下检查：

- 页面增强 reader 是否完成加载，fallback 是否被正确隐藏；
- 原生图表、指标卡、表格和来源 tooltip 是否存在；
- 来源 tooltip 点击/聚焦后是否真正打开，并且不会越出视口；
- 图表源数据 ``details`` 是否可展开；
- 页面是否存在明显的水平溢出；
- 输出桌面和窄屏截图，便于人工复核。

脚本只读取报告并写出 QA 记录，不修改报告内容。若将来报告结构变化，优先更新这里的
选择器和中文说明，而不是降低检查强度。
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Page, sync_playwright


DEFAULT_REPORT = (
    # 浏览器 QA 只检查真实回放报告，默认路径与新的结果分区保持一致。
    Path("results/real_data_replay/current/real_static_range_study")
    / "20260720_ekf_gate_robust_stage"
    / "report.html"
)


def build_parser() -> argparse.ArgumentParser:
    """定义待检查 HTML、输出目录和浏览器尺寸。"""
    parser = argparse.ArgumentParser(description="检查真实静态实验 HTML 报告的浏览器交互和窄屏布局")
    parser.add_argument("--report", default=str(DEFAULT_REPORT), help="待检查的 report.html 路径")
    parser.add_argument("--out-dir", default="", help="QA 输出目录；默认写入报告所在目录/browser_qa")
    parser.add_argument("--desktop-width", type=int, default=1280, help="桌面视口宽度")
    parser.add_argument("--desktop-height", type=int, default=900, help="桌面视口高度")
    parser.add_argument("--mobile-width", type=int, default=390, help="窄屏视口宽度")
    parser.add_argument("--mobile-height", type=int, default=844, help="窄屏视口高度")
    return parser


def viewport_overflow(page: Page) -> dict[str, object]:
    """检查当前视口是否出现页面级水平溢出。

    表格内部允许横向滚动，因此这里重点看 ``documentElement`` 和 ``body`` 的总宽度是否
    超过视口。容差 2 px 用于规避浏览器滚动条和亚像素四舍五入。
    """
    return page.evaluate(
        """() => {
            const root = document.documentElement;
            const body = document.body;
            const viewportWidth = window.innerWidth;
            const scrollWidth = Math.max(root.scrollWidth, body.scrollWidth);
            return {
                viewport_width: viewportWidth,
                document_scroll_width: scrollWidth,
                overflow_px: Math.max(0, scrollWidth - viewportWidth),
                has_page_horizontal_overflow: scrollWidth > viewportWidth + 2
            };
        }"""
    )


def tooltip_state(page: Page) -> dict[str, object]:
    """读取当前打开的来源 tooltip 的位置和视口内约束结果。"""
    return page.evaluate(
        """() => {
            const openHost = document.querySelector('[data-portable-source-tooltip-open="true"]');
            const tooltip = openHost ? openHost.querySelector('.portable-source-tooltip-content') : null;
            if (!openHost || !tooltip) {
                return { opened: false };
            }
            const rect = tooltip.getBoundingClientRect();
            return {
                opened: true,
                text: tooltip.textContent.trim().slice(0, 160),
                left: rect.left,
                right: rect.right,
                top: rect.top,
                bottom: rect.bottom,
                within_viewport:
                    rect.left >= -2 &&
                    rect.top >= -2 &&
                    rect.right <= window.innerWidth + 2 &&
                    rect.bottom <= window.innerHeight + 2
            };
        }"""
    )


def kpi_info_state(page: Page) -> dict[str, object]:
    """点击增强 reader 的 KPI 信息按钮，并确认说明浮层没有越出视口。"""
    count = page.locator("button.kpi-info").count()
    if count == 0:
        return {"tested": False, "opened": False}
    page.locator("button.kpi-info").first.click()
    page.wait_for_timeout(250)
    return page.evaluate(
        """() => {
            const popover = Array.from(document.querySelectorAll('.kpi-info-popover'))
                .find((el) => {
                    const rect = el.getBoundingClientRect();
                    const style = getComputedStyle(el);
                    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
                });
            if (!popover) return { tested: true, opened: false };
            const rect = popover.getBoundingClientRect();
            return {
                tested: true,
                opened: true,
                text: popover.textContent.trim().slice(0, 160),
                within_viewport:
                    rect.left >= -2 &&
                    rect.top >= -2 &&
                    rect.right <= window.innerWidth + 2 &&
                    rect.bottom <= window.innerHeight + 2
            };
        }"""
    )


def table_pagination_state(page: Page) -> dict[str, object]:
    """检查增强 reader 表格分页按钮可点击且页码会前进。"""
    next_button = page.locator("button[aria-label='Next page']:not(:disabled)").first
    if next_button.count() == 0:
        return {"tested": False, "clicked": False}
    before = page.locator("text=/Page\\s+1\\s+of\\s+2/").count()
    next_button.scroll_into_view_if_needed()
    next_button.click()
    page.wait_for_timeout(250)
    after = page.locator("text=/Page\\s+2\\s+of\\s+2/").count()
    return {"tested": True, "clicked": True, "page_advanced": after > 0, "had_page_1_label": before > 0}


def chart_legend_state(page: Page) -> dict[str, object]:
    """检查图例按钮可交互；当前报告的 line chart 图例用于开关 fixed/adaptive 序列。"""
    button = page.locator("button.chart-legend-button").first
    if button.count() == 0:
        return {"tested": False, "clicked": False}
    button.scroll_into_view_if_needed()
    before = button.get_attribute("aria-pressed")
    button.click()
    page.wait_for_timeout(200)
    after = button.get_attribute("aria-pressed")
    return {"tested": True, "clicked": True, "aria_pressed_before": before, "aria_pressed_after": after}


def run_single_viewport(
    page: Page,
    report_url: str,
    out_dir: Path,
    label: str,
    width: int,
    height: int,
) -> dict[str, object]:
    """在一个视口尺寸下执行加载、交互、布局和截图检查。"""
    page.set_viewport_size({"width": width, "height": height})
    page.goto(report_url, wait_until="networkidle")
    # portable reader 通过自包含脚本异步增强页面；等待增强 reader 或 fallback 出现稳定状态。
    # 增强 reader 成功时会把 fallback 隐藏；因此这里只等待节点挂载，而不是等待可见。
    page.wait_for_selector("[data-portable-fallback], #data-analytics-portable-reader", state="attached", timeout=15_000)
    page.wait_for_timeout(1000)

    counts = {
        "metric_cards": page.locator(".portable-metric-card").count(),
        "chart_blocks": page.locator("[data-artifact-block-type='chart']").count(),
        "table_blocks": page.locator("[data-artifact-block-type='table']").count(),
        "source_hosts": page.locator("[data-portable-source-host]").count(),
        "visible_source_hosts": page.locator("[data-portable-source-host]:visible").count(),
        "chart_data_details": page.locator("details.portable-chart-data").count(),
        "visible_chart_data_details": page.locator("details.portable-chart-data:visible").count(),
        "kpi_info_buttons": page.locator("button.kpi-info").count(),
        "chart_legend_buttons": page.locator("button.chart-legend-button").count(),
        "enabled_next_page_buttons": page.locator("button[aria-label='Next page']:not(:disabled)").count(),
    }
    reader_state = page.evaluate(
        """() => {
            const fallback = document.querySelector('[data-portable-fallback]');
            const reader = document.querySelector('#data-analytics-portable-reader');
            const readerRoot = document.querySelector('#data-analytics-portable-reader-root');
            return {
                fallback_hidden: !!fallback && fallback.classList.contains('portable-enhanced-hidden'),
                reader_root_ready: !!readerRoot && readerRoot.getAttribute('data-reader-ready') === 'true',
                reader_has_content: !!reader && reader.getBoundingClientRect().height > 0,
                title: document.title || document.querySelector('h1')?.textContent || ''
            };
        }"""
    )

    tooltip_result: dict[str, object] = {"opened": False}
    if counts["visible_source_hosts"]:
        # fallback 被增强 reader 隐藏后仍留在 DOM 中，交互检查必须锁定真实可见的来源节点。
        first_source = page.locator("[data-portable-source-host]:visible").first
        first_source.click()
        page.wait_for_timeout(250)
        tooltip_result = tooltip_state(page)

    details_result: dict[str, object] = {"tested": False}
    if counts["visible_chart_data_details"]:
        details = page.locator("details.portable-chart-data:visible").first
        details.click()
        page.wait_for_timeout(150)
        details_result = {"tested": True, "opened": bool(details.evaluate("node => node.open"))}

    # 增强 reader 的主要交互不复用 fallback 来源 tooltip，而是信息浮层、图例和表格分页。
    kpi_info_result = kpi_info_state(page)
    chart_legend_result = chart_legend_state(page)
    pagination_result = table_pagination_state(page)

    screenshot = out_dir / f"{label}_report.png"
    page.screenshot(path=str(screenshot), full_page=True)
    overflow = viewport_overflow(page)
    return {
        "label": label,
        "viewport": {"width": width, "height": height},
        "reader_state": reader_state,
        "counts": counts,
        "tooltip": tooltip_result,
        "chart_data_details": details_result,
        "kpi_info": kpi_info_result,
        "chart_legend": chart_legend_result,
        "table_pagination": pagination_result,
        "overflow": overflow,
        "screenshot": str(screenshot),
        "passed": (
            counts["metric_cards"] >= 4
            and counts["chart_blocks"] >= 2
            and counts["table_blocks"] >= 3
            and bool(kpi_info_result.get("opened"))
            and bool(kpi_info_result.get("within_viewport"))
            and bool(chart_legend_result.get("clicked"))
            and bool(pagination_result.get("page_advanced"))
            and not bool(overflow["has_page_horizontal_overflow"])
        ),
    }


def main() -> None:
    """运行桌面和窄屏浏览器 QA，并写出 JSON 与 Markdown 记录。"""
    args = build_parser().parse_args()
    report_path = Path(args.report).resolve()
    out_dir = Path(args.out_dir) if args.out_dir else report_path.parent / "browser_qa"
    out_dir.mkdir(parents=True, exist_ok=True)

    # 浏览器安装在项目内时，需要显式告诉 Playwright 查找路径；保留外部环境已有设置。
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path(".playwright-browsers").resolve()))
    report_url = report_path.as_uri()
    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        results = [
            run_single_viewport(page, report_url, out_dir, "desktop_1280", args.desktop_width, args.desktop_height),
            run_single_viewport(page, report_url, out_dir, "mobile_390", args.mobile_width, args.mobile_height),
        ]
        browser.close()

    payload = {
        "generated_at": generated_at,
        "report": str(report_path),
        "status": "passed" if all(item["passed"] for item in results) else "failed",
        "checks": results,
    }
    (out_dir / "browser_qa.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# HTML 报告浏览器 QA",
        "",
        f"- 报告：`{report_path}`",
        f"- 状态：`{payload['status']}`",
        f"- 生成时间：{generated_at}",
        "",
    ]
    for item in results:
        lines.extend(
            [
                f"## {item['label']}",
                "",
                f"- 视口：{item['viewport']['width']}×{item['viewport']['height']}",
                f"- 指标卡/图表/表格：{item['counts']['metric_cards']}/{item['counts']['chart_blocks']}/{item['counts']['table_blocks']}",
                f"- 来源 tooltip 打开且在视口内：{item['tooltip'].get('opened')} / {item['tooltip'].get('within_viewport')}",
                f"- KPI 信息浮层打开且在视口内：{item['kpi_info'].get('opened')} / {item['kpi_info'].get('within_viewport')}",
                f"- 图例按钮点击：{item['chart_legend'].get('clicked')}",
                f"- 表格分页前进：{item['table_pagination'].get('page_advanced')}",
                f"- 页面级水平溢出：{item['overflow']['has_page_horizontal_overflow']}（{item['overflow']['overflow_px']} px）",
                f"- 截图：`{item['screenshot']}`",
                "",
            ]
        )
    (out_dir / "BROWSER_QA.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"status": payload["status"], "out_dir": str(out_dir)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
