"""内置模拟数据：网页样例与 API 样例。

两个 SWM 用例各提供两类外部事实：

- 电网：停电公告网页（HTML）+ 实时量测 API（JSON）
- 客服：服务回访网页（HTML）+ 满意度 API（JSON）

这些数据既用于 `/mock/web/*`、`/mock/api/*` 路由，也用于数据源初始化缓存，
让「网页 / API → 本体映射」在离线时也能看到样例。
"""

from __future__ import annotations

from html import escape
from typing import Any

POWER_OUTAGES: list[dict[str, Any]] = [
    {"编号": "ON-2026-001", "变电站": "城东变电站", "设备": "E001", "开始时间": "2026-12-15T08:00:00", "结束时间": "2026-12-15T12:00:00", "原因": "主变冷却器检修", "状态": "已发布"},
    {"编号": "ON-2026-002", "变电站": "城西变电站", "设备": "E010", "开始时间": "2026-12-16T09:00:00", "结束时间": "2026-12-16T17:00:00", "原因": "开关柜受潮处理", "状态": "已发布"},
    {"编号": "ON-2026-003", "变电站": "高新变电站", "设备": "E015", "开始时间": "2026-12-17T07:30:00", "结束时间": "2026-12-17T11:30:00", "原因": "主变高压侧接头处理", "状态": "待执行"},
    {"编号": "ON-2026-004", "变电站": "滨江变电站", "设备": "E019", "开始时间": "2026-12-18T13:00:00", "结束时间": "2026-12-18T18:00:00", "原因": "开关柜机械闭锁检修", "状态": "待执行"},
    {"编号": "ON-2026-005", "变电站": "科技园开关站", "设备": "E022", "开始时间": "2026-12-19T09:00:00", "结束时间": "2026-12-19T12:00:00", "原因": "配变换油", "状态": "草稿"},
    {"编号": "ON-2026-006", "变电站": "城东变电站", "设备": "E004", "开始时间": "2026-12-20T08:30:00", "结束时间": "2026-12-20T16:30:00", "原因": "开关柜局放处理", "状态": "已发布"},
]

POWER_MEASUREMENTS: list[dict[str, Any]] = [
    {"id": "API-M-001", "equipment_id": "E001", "measured_at": "2026-12-14T12:00:00", "load_rate": 0.96, "temperature_c": 86.4, "voltage_kv": 219.6},
    {"id": "API-M-002", "equipment_id": "E007", "measured_at": "2026-12-14T12:00:00", "load_rate": 0.91, "temperature_c": 81.2, "voltage_kv": 109.4},
    {"id": "API-M-003", "equipment_id": "E015", "measured_at": "2026-12-14T12:00:00", "load_rate": 0.93, "temperature_c": 84.1, "voltage_kv": 109.1},
    {"id": "API-M-004", "equipment_id": "E003", "measured_at": "2026-12-14T12:00:00", "load_rate": 0.82, "temperature_c": 62.3, "voltage_kv": 218.7},
    {"id": "API-M-005", "equipment_id": "E022", "measured_at": "2026-12-14T12:00:00", "load_rate": 0.88, "temperature_c": 78.6, "voltage_kv": 9.9},
    {"id": "API-M-006", "equipment_id": "E010", "measured_at": "2026-12-14T12:00:00", "load_rate": 0.79, "temperature_c": 74.8, "voltage_kv": 34.7},
    {"id": "API-M-007", "equipment_id": "E017", "measured_at": "2026-12-14T12:00:00", "load_rate": 0.76, "temperature_c": 70.2, "voltage_kv": 34.9},
    {"id": "API-M-008", "equipment_id": "E012", "measured_at": "2026-12-14T12:00:00", "load_rate": 0.71, "temperature_c": 65.4, "voltage_kv": 109.8},
]

SERVICE_FOLLOWUPS: list[dict[str, Any]] = [
    {"回访编号": "FU-001", "工单号": "T20260001", "评分": 3.6, "反馈": "抢修及时，但停电通知较晚", "渠道": "95598 热线", "响应分钟": 32},
    {"回访编号": "FU-002", "工单号": "T20260002", "评分": 3.9, "反馈": "现场处理专业", "渠道": "网上国网 App", "响应分钟": 78},
    {"回访编号": "FU-003", "工单号": "T20260003", "评分": 3.2, "反馈": "响应较慢，希望加快派单", "渠道": "微信公众号", "响应分钟": 126},
    {"回访编号": "FU-004", "工单号": "T20260005", "评分": 2.8, "反馈": "停电造成损失，沟通不充分", "渠道": "95598 热线", "响应分钟": 45},
    {"回访编号": "FU-005", "工单号": "T20260007", "评分": 3.4, "反馈": "电压波动仍有发生", "渠道": "微信公众号", "响应分钟": 92},
    {"回访编号": "FU-006", "工单号": "T20260008", "评分": 4.2, "反馈": "恢复供电较快", "渠道": "95598 热线", "响应分钟": 28},
    {"回访编号": "FU-007", "工单号": "T20260012", "评分": 2.5, "反馈": "计划停电未提前通知", "渠道": "微信公众号", "响应分钟": 41},
    {"回访编号": "FU-008", "工单号": "T20260009", "评分": 4.6, "反馈": "保电服务到位", "渠道": "95598 热线", "响应分钟": 22},
]

CUSTOMER_SATISFACTION: list[dict[str, Any]] = [
    {"id": "API-S-001", "ticket_no": "T20260001", "score": 3.5, "feedback": "复电速度可以，告知不足", "channel": "hotline", "response_minutes": 30},
    {"id": "API-S-002", "ticket_no": "T20260003", "score": 3.0, "feedback": "报装进度查询不便", "channel": "wechat", "response_minutes": 118},
    {"id": "API-S-003", "ticket_no": "T20260005", "score": 2.7, "feedback": "停电损失沟通不充分", "channel": "hotline", "response_minutes": 48},
    {"id": "API-S-004", "ticket_no": "T20260008", "score": 4.4, "feedback": "现场恢复迅速", "channel": "app", "response_minutes": 26},
    {"id": "API-S-005", "ticket_no": "T20260012", "score": 2.4, "feedback": "计划停电通知不及时", "channel": "wechat", "response_minutes": 39},
    {"id": "API-S-006", "ticket_no": "T20260006", "score": 3.1, "feedback": "服务态度需改进", "channel": "app", "response_minutes": 142},
]


def _page(title: str, subtitle: str, headers: list[str], rows: list[dict[str, Any]]) -> str:
    head = "".join(f"<th>{escape(str(item))}</th>" for item in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(str(row.get(item, '')))}</td>" for item in headers) + "</tr>"
        for row in rows
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>{escape(title)}</title>
<style>
body{{margin:0;background:#07111e;color:#dbeafe;font-family:'Microsoft YaHei',sans-serif;padding:28px}}
h1{{font-size:24px;margin:0 0 6px}}p{{color:#93a9c4;font-size:13px;margin:0 0 18px}}
table{{border-collapse:collapse;width:100%;font-size:12px}}th,td{{border:1px solid #1e3a5f;padding:8px 10px;text-align:left}}
th{{background:#0b2138;color:#67e8f9}}tr:nth-child(even){{background:#0a192b}}
.badge{{display:inline-block;border:1px solid #22d3ee55;border-radius:999px;padding:2px 8px;color:#67e8f9;font-size:10px}}
</style></head><body>
<h1>{escape(title)}</h1><p>{escape(subtitle)} <span class="badge">MOCK WEB · {len(rows)} 条</span></p>
<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>
</body></html>"""


def power_outage_html() -> str:
    return _page(
        "城东供电 · 停电公告",
        "本页面模拟外部网页数据源，供「网页 → 本体」映射演示；内容为虚构数据。",
        ["编号", "变电站", "设备", "开始时间", "结束时间", "原因", "状态"],
        POWER_OUTAGES,
    )


def service_followup_html() -> str:
    return _page(
        "供电服务 · 满意度回访",
        "本页面模拟外部服务回访网页，供「网页 → 本体」映射演示；内容为虚构数据。",
        ["回访编号", "工单号", "评分", "反馈", "渠道", "响应分钟"],
        SERVICE_FOLLOWUPS,
    )


def power_measurements_json() -> dict[str, Any]:
    return {"source": "模拟实时量测 API", "unit": {"load_rate": "ratio", "temperature_c": "℃"}, "items": POWER_MEASUREMENTS}


def customer_satisfaction_json() -> dict[str, Any]:
    return {"source": "模拟客户满意度 API", "items": CUSTOMER_SATISFACTION}
