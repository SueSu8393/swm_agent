"""示例数据初始化：两个本体、一张 SQLite 运维库、七条映射与一个示例会话。

首次启动自动执行；也可手工运行 `python scripts/seed_demo.py --force`。
"""

from __future__ import annotations

import json
import random
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .. import db
from ..config import SAMPLE_DIR, settings
from ..services import ontology as onto

SEED_VERSION = "4"
POWER_NS = "https://phantom.example/ontology/power#"
SERVICE_NS = "https://phantom.example/ontology/service#"
BANK_ID = "bank-scitech-finance"
BANK_NS = "https://phantom.example/ontology/bank-scitech#"
DATA_NS = "https://phantom.example/data"

POWER_ID = "power-ops"
SERVICE_ID = "customer-service"


def _seed_ttl(name: str, target_id: str) -> Path:
    settings.ontology_dir.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve().parent / name
    target = settings.ontology_dir / f"{target_id}.ttl"
    if not target.exists():
        shutil.copyfile(source, target)
    return target


def _register_ontology(
    ontology_id: str,
    name: str,
    description: str,
    ttl_name: str,
) -> None:
    if db.get_ontology(ontology_id):
        return
    path = _seed_ttl(ttl_name, ontology_id)
    graph = onto.load_graph(path, "turtle")
    stats = onto.graph_stats(graph)
    db.upsert_ontology(
        {
            "id": ontology_id,
            "name": name,
            "namespace": stats["namespace"],
            "description": description,
            "file_name": path.name,
            "file_path": str(path.resolve()),
            "format": "turtle",
            "triple_count": stats["triple_count"],
            "class_count": stats["class_count"],
            "object_property_count": stats["object_property_count"],
            "datatype_property_count": stats["datatype_property_count"],
            "individual_count": stats["individual_count"],
            "status": "ready",
            "error": "",
            "signature": onto.file_signature(path),
        }
    )


# ---------------------------------------------------------------------------
# 演示数据库
# ---------------------------------------------------------------------------

SUBSTATIONS = [
    ("S01", "城东变电站", 220, "城东", 2008),
    ("S02", "城西变电站", 110, "城西", 2012),
    ("S03", "高新变电站", 110, "高新", 2016),
    ("S04", "滨江变电站", 35, "城东", 2003),
    ("S05", "科技园开关站", 10, "高新", 2020),
]

SUPPLIERS = [
    ("SUP01", "华辰电气", "A", "城东"),
    ("SUP02", "远东高压", "B", "城西"),
    ("SUP03", "恒信开关", "C", "高新"),
    ("SUP04", "瑞泰保护", "A", "城东"),
    ("SUP05", "联创传感", "D", "高新"),
    ("SUP06", "中原变压器", "B", "城西"),
]

EQUIPMENT = [
    ("E001", "城东#1主变", "transformer", "S01", 120.0, 220, "运行", 2010, "SUP06"),
    ("E002", "城东#2主变", "transformer", "S01", 120.0, 220, "运行", 2011, "SUP01"),
    ("E003", "城东220kV母联断路器", "breaker", "S01", None, 220, "运行", 2012, "SUP02"),
    ("E004", "城东10kVⅠ段开关柜", "switchgear", "S01", None, 10, "运行", 2015, "SUP03"),
    ("E005", "城东主变保护装置", "protection", "S01", None, 220, "运行", 2014, "SUP04"),
    ("E006", "城东主变油温传感器", "sensor", "S01", None, 10, "运行", 2019, "SUP05"),
    ("E007", "城西#1主变", "transformer", "S02", 63.0, 110, "运行", 2009, "SUP06"),
    ("E008", "城西#2主变", "transformer", "S02", 63.0, 110, "运行", 2013, "SUP01"),
    ("E009", "城西110kV进线断路器", "breaker", "S02", None, 110, "运行", 2012, "SUP02"),
    ("E010", "城西35kV开关柜", "switchgear", "S02", None, 35, "检修", 2014, "SUP03"),
    ("E011", "城西局放传感器", "sensor", "S02", None, 10, "运行", 2021, "SUP05"),
    ("E012", "高新#1主变", "transformer", "S03", 50.0, 110, "运行", 2017, "SUP01"),
    ("E013", "高新110kV分段断路器", "breaker", "S03", None, 110, "运行", 2018, "SUP02"),
    ("E014", "高新线路保护装置", "protection", "S03", None, 110, "运行", 2018, "SUP04"),
    ("E015", "高新#2主变", "transformer", "S03", 50.0, 110, "运行", 2022, "SUP06"),
    ("E016", "高新10kV开关柜", "switchgear", "S03", None, 10, "运行", 2019, "SUP03"),
    ("E017", "滨江#1主变", "transformer", "S04", 31.5, 35, "运行", 2005, "SUP06"),
    ("E018", "滨江35kV断路器", "breaker", "S04", None, 35, "运行", 2010, "SUP02"),
    ("E019", "滨江10kV开关柜", "switchgear", "S04", None, 10, "运行", 2011, "SUP03"),
    ("E020", "滨江母线保护装置", "protection", "S04", None, 35, "运行", 2015, "SUP04"),
    ("E021", "滨江温度传感器", "sensor", "S04", None, 10, "运行", 2018, "SUP05"),
    ("E022", "科技园#1配变", "transformer", "S05", 20.0, 10, "运行", 2020, "SUP01"),
    ("E023", "科技园10kV环网断路器", "breaker", "S05", None, 10, "运行", 2020, "SUP02"),
    ("E024", "科技园10kV环网柜", "switchgear", "S05", None, 10, "运行", 2021, "SUP03"),
]

DEFECT_SPECS = [
    ("E001", "主变油温异常升高", "高", "2026-12-10", "处理中", "过载运行", "连续三日油温超过 85℃，负载率长期高于 90%。"),
    ("E001", "主变本体轻微渗油", "中", "2026-09-18", "已消缺", "安装缺陷", "法兰连接处渗油，已紧固处理。"),
    ("E003", "断路器分闸时间超标", "中", "2026-10-22", "处理中", "材料缺陷", "分闸时间较出厂值偏大 12ms。"),
    ("E004", "开关柜局部放电", "高", "2026-11-30", "待处理", "绝缘老化", "超声波检测异常，疑似绝缘件老化。"),
    ("E005", "保护装置通信中断", "中", "2026-10-05", "已消缺", "安装缺陷", "光纤接头松动，已重新熔接。"),
    ("E007", "主变负载率持续偏高", "高", "2026-11-28", "处理中", "过载运行", "城西负荷增长，主变长期重载。"),
    ("E007", "冷却器风扇异响", "低", "2026-09-25", "已消缺", "材料缺陷", "风扇轴承磨损，已更换。"),
    ("E009", "断路器 SF6 气压低", "高", "2026-12-08", "待处理", "材料缺陷", "气压降至告警值，存在泄漏。"),
    ("E010", "开关柜柜内温度偏高", "中", "2026-11-12", "处理中", "过载运行", "柜内温度 68℃，散热条件不足。"),
    ("E012", "主变套管末屏介损偏大", "中", "2026-10-30", "已消缺", "绝缘老化", "介损值 0.8%，已安排检修。"),
    ("E014", "线路保护装置定值不匹配", "高", "2026-12-02", "处理中", "安装缺陷", "定值与调度下发单不一致。"),
    ("E015", "主变高压侧接头过热", "高", "2026-12-05", "待处理", "材料缺陷", "红外测温 95℃，接头接触电阻偏大。"),
    ("E017", "主变本体锈蚀", "低", "2026-09-10", "已消缺", "安装缺陷", "外壳局部锈蚀，已除锈刷漆。"),
    ("E019", "开关柜机械闭锁卡涩", "中", "2026-11-20", "处理中", "材料缺陷", "操作机构卡涩，需停电处理。"),
    ("E020", "母线保护装置告警", "中", "2026-10-16", "已消缺", "安装缺陷", "二次回路接触不良，已处理。"),
    ("E022", "配变漏油", "中", "2026-11-08", "待处理", "材料缺陷", "密封圈老化导致渗漏。"),
    ("E001", "主变冷却器控制回路故障", "中", "2026-12-11", "处理中", "安装缺陷", "冷却器自动切换失败，已转手动。"),
    ("E003", "断路器操作机构渗水", "低", "2026-09-30", "已消缺", "安装缺陷", "机构箱密封不良。"),
    ("E004", "开关柜带电显示异常", "低", "2026-10-12", "已消缺", "材料缺陷", "带电显示器损坏。"),
    ("E008", "主变有载调压滑档", "中", "2026-11-18", "处理中", "材料缺陷", "调压开关动作异常。"),
    ("E010", "开关柜电缆头受潮", "高", "2026-12-06", "待处理", "安装缺陷", "电缆沟积水导致受潮。"),
    ("E013", "断路器合闸线圈烧毁", "高", "2026-11-26", "已消缺", "材料缺陷", "线圈绝缘击穿。"),
    ("E016", "开关柜仪表读数漂移", "低", "2026-09-22", "已消缺", "材料缺陷", "电流表精度下降。"),
    ("E018", "断路器机构箱加热器故障", "低", "2026-10-28", "已消缺", "材料缺陷", "加热器回路断路。"),
    ("E021", "温度传感器漂移", "低", "2026-09-15", "已消缺", "材料缺陷", "采样值偏高 3℃。"),
    ("E023", "环网断路器遥控失败", "中", "2026-11-05", "处理中", "安装缺陷", "通信模块异常。"),
    ("E024", "环网柜柜门密封不良", "低", "2026-10-08", "已消缺", "安装缺陷", "密封条老化。"),
    ("E015", "主变油色谱乙炔超标", "高", "2026-11-22", "处理中", "绝缘老化", "乙炔含量 12μL/L，超过注意值。"),
    ("E012", "主变冷却器电源切换异常", "中", "2026-10-19", "已消缺", "安装缺陷", "双电源切换装置故障。"),
    ("E008", "主变油位偏低", "低", "2026-09-08", "已消缺", "材料缺陷", "补油后恢复正常。"),
]

CREWS = ["抢修一班", "抢修二班", "试验班"]
ORDER_TYPES = ["计划检修", "临时检修", "状态检修"]

COMPLAINTS = [
    ("C001", "城东锦绣小区 12 户", "95598 热线", "停电投诉", "高", "2026-12-12T09:20:00", "已答复", "E001", "小区连续停电两次，居民反映强烈。", 35, 3.5),
    ("C002", "城西产业园 王先生", "网上国网 App", "电压质量", "中", "2026-12-11T14:05:00", "现场处理", "E007", "电压波动导致设备跳闸。", 80, 4.0),
    ("C003", "高新科技公司 李女士", "微信公众号", "业扩报装", "中", "2026-12-10T10:30:00", "转派处理", "E015", "增容报装进度查询。", 120, 3.8),
    ("C004", "滨江花园 赵先生", "营业厅", "电费争议", "低", "2026-12-09T15:40:00", "已答复", "", "对本月电费有疑问。", 20, 4.2),
    ("C005", "城东商铺 周女士", "95598 热线", "停电投诉", "高", "2026-12-08T08:15:00", "现场处理", "E004", "商铺冰柜因停电造成损失。", 45, 2.8),
    ("C006", "城西小区 吴先生", "网上国网 App", "服务态度", "低", "2026-12-07T16:20:00", "转派处理", "", "对抢修人员沟通方式不满意。", 150, 3.0),
    ("C007", "高新园区 郑先生", "微信公众号", "电压质量", "中", "2026-12-06T11:10:00", "现场处理", "E016", "精密设备受电压波动影响。", 90, 3.6),
    ("C008", "滨江学校 孙老师", "95598 热线", "停电投诉", "高", "2026-12-05T07:50:00", "已答复", "E019", "早高峰停电影响教学。", 30, 4.1),
    ("C009", "城东医院 钱主任", "95598 热线", "保供电", "高", "2026-12-04T13:25:00", "现场处理", "E001", "申请重要用户保电。", 25, 4.5),
    ("C010", "城西商户 冯先生", "营业厅", "业扩报装", "中", "2026-12-03T09:45:00", "转派处理", "", "新装用电申请。", 110, 3.9),
    ("C011", "高新住户 陈女士", "网上国网 App", "电费争议", "低", "2026-12-02T18:30:00", "已答复", "", "峰谷电价咨询。", 15, 4.4),
    ("C012", "滨江工厂 褚先生", "微信公众号", "停电投诉", "高", "2026-12-01T06:40:00", "现场处理", "E017", "计划停电未提前通知。", 40, 2.5),
]


def _create_demo_db(force: bool = False) -> Path:
    path = settings.demo_db_path
    if path.exists() and not force:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE substations (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, voltage_kv REAL,
            region TEXT, commissioned_year INTEGER
        );
        CREATE TABLE suppliers (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, credit_rating TEXT, region TEXT
        );
        CREATE TABLE equipment (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, type TEXT NOT NULL,
            substation_id TEXT, rated_capacity_mva REAL, voltage_kv REAL,
            status TEXT, commissioned_year INTEGER, supplier_id TEXT,
            FOREIGN KEY (substation_id) REFERENCES substations(id),
            FOREIGN KEY (supplier_id) REFERENCES suppliers(id)
        );
        CREATE TABLE defects (
            id TEXT PRIMARY KEY, equipment_id TEXT NOT NULL, title TEXT NOT NULL,
            severity TEXT, found_at TEXT, status TEXT, cause_category TEXT, description TEXT,
            FOREIGN KEY (equipment_id) REFERENCES equipment(id)
        );
        CREATE TABLE work_orders (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, equipment_id TEXT, defect_id TEXT,
            order_type TEXT, planned_start TEXT, planned_end TEXT, actual_end TEXT,
            status TEXT, crew TEXT, cost_yuan REAL,
            FOREIGN KEY (equipment_id) REFERENCES equipment(id),
            FOREIGN KEY (defect_id) REFERENCES defects(id)
        );
        CREATE TABLE measurements (
            id TEXT PRIMARY KEY, equipment_id TEXT NOT NULL, measured_at TEXT NOT NULL,
            load_rate REAL, temperature_c REAL, measured_voltage_kv REAL,
            FOREIGN KEY (equipment_id) REFERENCES equipment(id)
        );
        CREATE TABLE complaints (
            id TEXT PRIMARY KEY, ticket_no TEXT, customer_name TEXT, channel TEXT,
            category TEXT, priority TEXT, created_at TEXT, status TEXT,
            related_equipment_id TEXT, summary TEXT, response_minutes INTEGER,
            satisfaction_score REAL
        );
        """
    )
    conn.executemany("INSERT INTO substations VALUES (?,?,?,?,?)", SUBSTATIONS)
    conn.executemany("INSERT INTO suppliers VALUES (?,?,?,?)", SUPPLIERS)
    conn.executemany("INSERT INTO equipment VALUES (?,?,?,?,?,?,?,?,?)", EQUIPMENT)

    defects = []
    for index, spec in enumerate(DEFECT_SPECS, start=1):
        defects.append((f"D{index:03d}", *spec))
    conn.executemany("INSERT INTO defects VALUES (?,?,?,?,?,?,?,?)", defects)

    rng = random.Random(42)
    orders = []
    base = datetime(2026, 11, 1)
    overdue_status = ["待处理", "进行中"]
    for index in range(1, 21):
        equipment_id = EQUIPMENT[(index * 3) % len(EQUIPMENT)][0]
        related = next((item for item in defects if item[1] == equipment_id), None)
        start = base + timedelta(days=index * 2)
        end = start + timedelta(days=5)
        status = "已完成" if index <= 9 else overdue_status[index % 2]
        actual = (end + timedelta(days=1)).date().isoformat() if status == "已完成" else None
        orders.append(
            (
                f"W{index:03d}",
                f"{equipment_id} {'缺陷处理' if related else '例行检修'}",
                equipment_id,
                related[0] if related else None,
                ORDER_TYPES[index % len(ORDER_TYPES)],
                start.date().isoformat(),
                end.date().isoformat(),
                actual,
                status,
                CREWS[index % len(CREWS)],
                round(3200 + rng.random() * 18000, 2),
            )
        )
    conn.executemany("INSERT INTO work_orders VALUES (?,?,?,?,?,?,?,?,?,?,?)", orders)

    high_load = {
        "E001": [0.93, 0.95, 0.97],
        "E007": [0.86, 0.88, 0.90],
        "E015": [0.89, 0.91, 0.92],
        "E003": [0.74, 0.78, 0.80],
        "E017": [0.68, 0.72, 0.74],
        "E022": [0.78, 0.82, 0.84],
        "E004": [0.70, 0.73, 0.76],
        "E010": [0.66, 0.71, 0.75],
    }
    measurements = []
    times = ["2026-11-15T10:00:00", "2026-12-01T10:00:00", "2026-12-13T10:00:00"]
    for equipment_id, _, equipment_type, _, _, voltage, _, _, _ in EQUIPMENT:
        rates = high_load.get(equipment_id)
        for index, measured_at in enumerate(times):
            if rates:
                rate = rates[index]
            else:
                rate = round(0.42 + rng.random() * 0.33, 2)
            temperature = round(38 + rate * 45 + rng.random() * 4, 1)
            measured_voltage = round(voltage * (0.97 + rng.random() * 0.05), 2)
            measurements.append(
                (
                    f"M{equipment_id}-{index + 1}",
                    equipment_id,
                    measured_at,
                    rate,
                    temperature,
                    measured_voltage,
                )
            )
    conn.executemany("INSERT INTO measurements VALUES (?,?,?,?,?,?)", measurements)

    complaints = [
        (item[0], f"T{20260000 + index}", *item[1:])
        for index, item in enumerate(COMPLAINTS, start=1)
    ]
    conn.executemany("INSERT INTO complaints VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", complaints)
    conn.commit()
    conn.close()
    return path


# ---------------------------------------------------------------------------
# 映射
# ---------------------------------------------------------------------------


def _mapping(
    mapping_id: str,
    ontology_id: str,
    name: str,
    table: str,
    class_iri: str,
    config: dict,
) -> dict:
    return {
        "id": mapping_id,
        "ontology_id": ontology_id,
        "name": name,
        "table_name": table,
        "class_iri": class_iri,
        "config": config,
        "enabled": 1,
    }


def _mappings() -> list[dict]:
    def data(table: str, column: str = "id") -> str:
        return f"{DATA_NS}/{table}/" + "{" + column + "}"

    return [
        _mapping(
            "map-substations", POWER_ID, "变电站", "substations",
            POWER_NS + "Substation",
            {
                "id_column": "id",
                "subject_template": data("substation"),
                "label_column": "name",
                "properties": [
                    {"column": "voltage_kv", "predicate": POWER_NS + "voltageKv", "kind": "literal", "datatype": "xsd:decimal"},
                    {"column": "region", "predicate": POWER_NS + "regionName", "kind": "literal"},
                    {"column": "commissioned_year", "predicate": POWER_NS + "commissionedYear", "kind": "literal", "datatype": "xsd:integer"},
                ],
            },
        ),
        _mapping(
            "map-equipment", POWER_ID, "设备", "equipment", POWER_NS + "Equipment",
            {
                "id_column": "id",
                "class_column": "type",
                "class_map": {
                    "transformer": POWER_NS + "Transformer",
                    "breaker": POWER_NS + "CircuitBreaker",
                    "switchgear": POWER_NS + "Switchgear",
                    "protection": POWER_NS + "ProtectionDevice",
                    "sensor": POWER_NS + "Sensor",
                },
                "subject_template": data("equipment"),
                "label_column": "name",
                "properties": [
                    {"column": "voltage_kv", "predicate": POWER_NS + "voltageKv", "kind": "literal", "datatype": "xsd:decimal"},
                    {"column": "rated_capacity_mva", "predicate": POWER_NS + "ratedCapacityMva", "kind": "literal", "datatype": "xsd:decimal"},
                    {"column": "commissioned_year", "predicate": POWER_NS + "commissionedYear", "kind": "literal", "datatype": "xsd:integer"},
                    {"column": "status", "predicate": POWER_NS + "status", "kind": "literal"},
                    {"column": "substation_id", "predicate": POWER_NS + "locatedIn", "kind": "iri", "object_template": data("substation", "value")},
                    {"column": "supplier_id", "predicate": POWER_NS + "suppliedBy", "kind": "iri", "object_template": data("supplier", "value")},
                ],
            },
        ),
        _mapping(
            "map-defects", POWER_ID, "缺陷", "defects", POWER_NS + "Defect",
            {
                "id_column": "id",
                "subject_template": data("defect"),
                "label_column": "title",
                "properties": [
                    {"column": "severity", "predicate": POWER_NS + "severity", "kind": "literal"},
                    {"column": "found_at", "predicate": POWER_NS + "foundAt", "kind": "literal", "datatype": "xsd:dateTime"},
                    {"column": "status", "predicate": POWER_NS + "status", "kind": "literal"},
                    {"column": "description", "predicate": POWER_NS + "description", "kind": "literal"},
                    {
                        "column": "cause_category",
                        "predicate": POWER_NS + "causedBy",
                        "kind": "iri",
                        "value_map": {
                            "绝缘老化": POWER_NS + "InsulationAging",
                            "过载运行": POWER_NS + "OverloadOperation",
                            "雷击": POWER_NS + "Lightning",
                            "安装缺陷": POWER_NS + "InstallationDefect",
                            "材料缺陷": POWER_NS + "MaterialDefect",
                        },
                    },
                    {"column": "equipment_id", "predicate": POWER_NS + "defectOf", "kind": "iri", "object_template": data("equipment", "value")},
                ],
            },
        ),
        _mapping(
            "map-work-orders", POWER_ID, "检修工单", "work_orders", POWER_NS + "WorkOrder",
            {
                "id_column": "id",
                "subject_template": data("workorder"),
                "label_column": "title",
                "properties": [
                    {"column": "status", "predicate": POWER_NS + "status", "kind": "literal"},
                    {"column": "planned_start", "predicate": POWER_NS + "plannedStart", "kind": "literal", "datatype": "xsd:date"},
                    {"column": "planned_end", "predicate": POWER_NS + "plannedEnd", "kind": "literal", "datatype": "xsd:date"},
                    {"column": "actual_end", "predicate": POWER_NS + "actualEnd", "kind": "literal", "datatype": "xsd:date"},
                    {"column": "cost_yuan", "predicate": POWER_NS + "costYuan", "kind": "literal", "datatype": "xsd:decimal"},
                    {"column": "equipment_id", "predicate": POWER_NS + "workOrderFor", "kind": "iri", "object_template": data("equipment", "value")},
                    {"column": "defect_id", "predicate": POWER_NS + "addressesDefect", "kind": "iri", "object_template": data("defect", "value")},
                    {
                        "column": "order_type",
                        "predicate": POWER_NS + "maintenanceType",
                        "kind": "iri",
                        "value_map": {
                            "计划检修": POWER_NS + "PlannedMaintenance",
                            "临时检修": POWER_NS + "EmergencyMaintenance",
                            "状态检修": POWER_NS + "ConditionBasedMaintenance",
                        },
                    },
                    {
                        "column": "crew",
                        "predicate": POWER_NS + "assignedTo",
                        "kind": "iri",
                        "value_map": {
                            "抢修一班": POWER_NS + "CrewRepair1",
                            "抢修二班": POWER_NS + "CrewRepair2",
                            "试验班": POWER_NS + "CrewTest",
                        },
                    },
                ],
            },
        ),
        _mapping(
            "map-suppliers", POWER_ID, "供应商", "suppliers", POWER_NS + "Supplier",
            {
                "id_column": "id",
                "subject_template": data("supplier"),
                "label_column": "name",
                "properties": [
                    {"column": "credit_rating", "predicate": POWER_NS + "creditRating", "kind": "literal"},
                    {"column": "region", "predicate": POWER_NS + "regionName", "kind": "literal"},
                ],
            },
        ),
        _mapping(
            "map-measurements", POWER_ID, "量测记录", "measurements", POWER_NS + "Measurement",
            {
                "id_column": "id",
                "subject_template": data("measurement"),
                "label_column": "id",
                "properties": [
                    {"column": "load_rate", "predicate": POWER_NS + "loadRate", "kind": "literal", "datatype": "xsd:decimal"},
                    {"column": "temperature_c", "predicate": POWER_NS + "temperatureC", "kind": "literal", "datatype": "xsd:decimal"},
                    {"column": "measured_voltage_kv", "predicate": POWER_NS + "measuredVoltageKv", "kind": "literal", "datatype": "xsd:decimal"},
                    {"column": "measured_at", "predicate": POWER_NS + "measuredAt", "kind": "literal", "datatype": "xsd:dateTime"},
                    {"column": "equipment_id", "predicate": POWER_NS + "measures", "kind": "iri", "object_template": data("equipment", "value")},
                ],
            },
        ),
        _mapping(
            "map-complaints", SERVICE_ID, "客户投诉", "complaints", SERVICE_NS + "Complaint",
            {
                "id_column": "id",
                "subject_template": f"{DATA_NS}/complaint/" + "{id}",
                "label_column": "ticket_no",
                "properties": [
                    {"column": "ticket_no", "predicate": SERVICE_NS + "ticketNo", "kind": "literal"},
                    {"column": "priority", "predicate": SERVICE_NS + "priority", "kind": "literal"},
                    {"column": "category", "predicate": SERVICE_NS + "category", "kind": "literal"},
                    {"column": "summary", "predicate": SERVICE_NS + "summary", "kind": "literal"},
                    {"column": "created_at", "predicate": SERVICE_NS + "createdAt", "kind": "literal", "datatype": "xsd:dateTime"},
                    {"column": "response_minutes", "predicate": SERVICE_NS + "responseMinutes", "kind": "literal", "datatype": "xsd:integer"},
                    {"column": "satisfaction_score", "predicate": SERVICE_NS + "satisfactionScore", "kind": "literal", "datatype": "xsd:decimal"},
                    {
                        "column": "channel",
                        "predicate": SERVICE_NS + "channel",
                        "kind": "iri",
                        "value_map": {
                            "95598 热线": SERVICE_NS + "ChannelHotline",
                            "网上国网 App": SERVICE_NS + "ChannelApp",
                            "微信公众号": SERVICE_NS + "ChannelWeChat",
                            "营业厅": SERVICE_NS + "ChannelWalkIn",
                        },
                    },
                    {
                        "column": "status",
                        "predicate": SERVICE_NS + "resolution",
                        "kind": "iri",
                        "value_map": {
                            "已答复": SERVICE_NS + "ResolutionAnswer",
                            "现场处理": SERVICE_NS + "ResolutionOnsite",
                            "转派处理": SERVICE_NS + "ResolutionTransfer",
                        },
                    },
                    {"column": "related_equipment_id", "predicate": SERVICE_NS + "relatedAsset", "kind": "iri", "object_template": data("equipment", "value")},
                ],
            },
        ),
    ]


def _seed_mappings() -> None:
    for mapping in _mappings():
        if not db.get_mapping(mapping["id"]):
            db.upsert_mapping(mapping)


# ---------------------------------------------------------------------------
# 规则（参考建木 rule-studio：规则是本体模型的一部分）
# ---------------------------------------------------------------------------


def _power_rules() -> list[dict]:
    def rule(code, name, category, target, severity, priority, when, then, evidence, description):
        return {
            "id": "rule-" + code.lower().replace("_", "-"),
            "ontology_id": POWER_ID,
            "code": code,
            "name": name,
            "category": category,
            "target": POWER_NS + target,
            "severity": severity,
            "priority": priority,
            "enabled": True,
            "description": description,
            "source": "swm 电网设备运维用例",
            "when": when,
            "then": then,
            "evidence": evidence,
            "version": 1,
        }

    return [
        rule(
            "PO_LOAD_HIGH", "主变过载风险", "risk", "Equipment", "高", 10,
            {"field": "maxLoadRate", "op": "gte", "value": 0.85},
            {"type": "risk_level", "field": "riskLevel", "value": "高",
             "reason": "最大负载率 {maxLoadRate} ≥ 0.85"},
            [{"label": "最大负载率", "field": "maxLoadRate"},
             {"label": "缺陷数", "field": "defectCount"}],
            "设备最大负载率达到 85% 时触发过载风险，需结合缺陷与温度复核。",
        ),
        rule(
            "PO_LOAD_MEDIUM", "重载关注", "risk", "Equipment", "中", 20,
            {"field": "maxLoadRate", "op": "gte", "value": 0.70},
            {"type": "risk_level", "field": "riskLevel", "value": "中",
             "reason": "最大负载率 {maxLoadRate} ≥ 0.70，进入关注区间"},
            [{"label": "最大负载率", "field": "maxLoadRate"}],
            "70%–85% 为重载关注区间，应纳入负荷监测与转供预案。",
        ),
        rule(
            "PO_RECURRING_DEFECT", "重复缺陷预警", "alert", "Equipment", "高", 15,
            {"field": "defectCount", "op": "gte", "value": 2},
            {"type": "alert", "title": "{label} 关联缺陷 {defectCount} 条",
             "summary": "同一设备重复出现缺陷，可能存在系统性根因。",
             "advice": "核查缺陷成因与检修记录，安排专项检修。"},
            [{"label": "缺陷数", "field": "defectCount"},
             {"label": "高危缺陷数", "field": "highSeverityDefectCount"}],
            "同一设备缺陷 ≥2 条时触发，对应 DKE 反馈化控制中的重复偏离。",
        ),
        rule(
            "PO_WORK_ORDER_OVERDUE", "检修工单逾期", "alert", "WorkOrder", "中", 30,
            {"field": "overdueDays", "op": "gte", "value": 1},
            {"type": "alert", "title": "工单逾期 {overdueDays} 天：{label}",
             "summary": "计划完成日期已过且工单仍未关闭。",
             "advice": "确认现场进度，必要时升级为临时检修。"},
            [{"label": "逾期天数", "field": "overdueDays"},
             {"label": "状态", "field": "status"}],
            "工单计划完成日期早于今天且状态未完成时触发。",
        ),
        rule(
            "PO_DEFECT_HIGH", "高危缺陷", "alert", "Defect", "高", 10,
            {"field": "severity", "op": "eq", "value": "高"},
            {"type": "alert", "title": "高危缺陷：{label}",
             "summary": "缺陷严重度为高，关联设备为 {equipment}。",
             "advice": "优先安排消缺，并检查同类设备。"},
            [{"label": "严重度", "field": "severity"},
             {"label": "设备", "field": "equipment"}],
            "缺陷严重度为高时触发，用于把严重缺陷从工单队列中前置。",
        ),
        rule(
            "PO_SUPPLIER_CREDIT", "低信用供应商", "risk", "Supplier", "高", 20,
            {"field": "creditRating", "op": "in", "value": ["C", "D", "E"]},
            {"type": "risk_level", "field": "creditRating", "value": "高",
             "reason": "供应商信用评级为 {creditRating}"},
            [{"label": "信用评级", "field": "creditRating"}],
            "供应商信用评级为 C/D/E 时纳入高风险采购名单。",
        ),
        rule(
            "PO_TEMP_HIGH", "设备温度异常", "alert", "Equipment", "中", 25,
            {"field": "maxTemperatureC", "op": "gte", "value": 80},
            {"type": "alert", "title": "{label} 温度达到 {maxTemperatureC}℃",
             "summary": "量测温度超过 80℃，需排查冷却与负载。",
             "advice": "检查冷却器、油温与负载率，必要时降负荷。"},
            [{"label": "最高温度", "field": "maxTemperatureC"},
             {"label": "最大负载率", "field": "maxLoadRate"}],
            "设备量测最高温度 ≥80℃ 时触发温度异常预警。",
        ),
        rule(
            "PO_CAUSE_OVERLOAD", "过载成因标签", "tag", "Defect", "低", 40,
            {"field": "causeCategory", "op": "eq", "value": "过载运行"},
            {"type": "tag", "tag": "过载成因", "category": "缺陷成因", "color": "#FBBF24"},
            [{"label": "缺陷成因", "field": "causeCategory"},
             {"label": "设备", "field": "equipment"}],
            "把过载运行导致的缺陷打上标签，供主题化标引与统计复用。",
        ),
        rule(
            "PO_TRANSFORMER_CAPACITY", "主变容量与负载不匹配", "risk", "Transformer", "中", 35,
            {"all": [{"field": "maxLoadRate", "op": "gte", "value": 0.90},
                     {"field": "ratedCapacityMva", "op": "lte", "value": 60}]},
            {"type": "risk_level", "field": "riskLevel", "value": "中",
             "reason": "容量 {ratedCapacityMva} MVA、最大负载率 {maxLoadRate}"},
            [{"label": "额定容量", "field": "ratedCapacityMva"},
             {"label": "最大负载率", "field": "maxLoadRate"}],
            "小容量主变长期高负载，建议评估增容或负荷转供。",
        ),
    ]


def _service_rules() -> list[dict]:
    def rule(code, name, category, target, severity, priority, when, then, evidence, description):
        return {
            "id": "rule-" + code.lower().replace("_", "-"),
            "ontology_id": SERVICE_ID,
            "code": code,
            "name": name,
            "category": category,
            "target": SERVICE_NS + target,
            "severity": severity,
            "priority": priority,
            "enabled": True,
            "description": description,
            "source": "swm 客户服务用例",
            "when": when,
            "then": then,
            "evidence": evidence,
            "version": 1,
        }

    return [
        rule(
            "CS_COMPLAINT_URGENT", "高优投诉预警", "alert", "Complaint", "高", 10,
            {"field": "priority", "op": "eq", "value": "高"},
            {"type": "alert", "title": "高优投诉：{label}",
             "summary": "投诉优先级为高，需在规定时限内响应。",
             "advice": "立即分派服务班组并回访客户。"},
            [{"label": "优先级", "field": "priority"},
             {"label": "关联设备", "field": "relatedAsset"}],
            "投诉优先级为高时触发，对应客户服务任务范式的时效约束。",
        ),
        rule(
            "CS_RESPONSE_SLOW", "响应超时预警", "alert", "Complaint", "中", 20,
            {"field": "responseMinutes", "op": "gte", "value": 120},
            {"type": "alert", "title": "响应超时：{label}（{responseMinutes} 分钟）",
             "summary": "响应时长超过 120 分钟。",
             "advice": "核查受理与派单环节，优化班组调度。"},
            [{"label": "响应时长(分钟)", "field": "responseMinutes"},
             {"label": "渠道", "field": "channel"}],
            "响应时长 ≥120 分钟时触发，用于发现服务流程瓶颈。",
        ),
        rule(
            "CS_LOW_SATISFACTION", "满意度偏低", "risk", "Complaint", "高", 15,
            {"field": "satisfactionScore", "op": "lte", "value": 3.0},
            {"type": "risk_level", "field": "satisfactionRisk", "value": "高",
             "reason": "满意度评分 {satisfactionScore} ≤ 3.0"},
            [{"label": "满意度", "field": "satisfactionScore"}],
            "满意度评分 ≤3.0 时进入服务质量风险清单。",
        ),
        rule(
            "CS_OUTAGE_COMPLAINT", "停电投诉升级", "alert", "Complaint", "高", 12,
            {"field": "category", "op": "eq", "value": "停电投诉"},
            {"type": "alert", "title": "停电投诉：{label}",
             "summary": "停电类投诉与设备实体态关联，需同步运维侧。",
             "advice": "关联设备缺陷与停电记录，启动联合处置。"},
            [{"label": "投诉分类", "field": "category"},
             {"label": "关联设备", "field": "relatedAsset"}],
            "停电投诉优先级提升，并与电网设备运维用例做实体态对齐。",
        ),
        rule(
            "CS_ASSET_LINKED", "投诉关联设备标签", "tag", "Complaint", "低", 30,
            {"field": "relatedAsset", "op": "exists"},
            {"type": "tag", "tag": "关联设备", "category": "服务—设备对齐", "color": "#A78BFA"},
            [{"label": "关联设备", "field": "relatedAsset"}],
            "投诉指向具体设备时打标签，打通客户声音与设备运维。",
        ),
        rule(
            "CS_HIGH_PRIORITY_LOW_SCORE", "高优且不满意", "alert", "Complaint", "极高", 8,
            {"all": [{"field": "priority", "op": "eq", "value": "高"},
                     {"field": "satisfactionScore", "op": "lte", "value": 3.0}]},
            {"type": "alert", "title": "重点回访：{label}",
             "summary": "高优投诉且满意度 ≤3.0，存在升级风险。",
             "advice": "由服务主管回访并形成闭环整改记录。"},
            [{"label": "优先级", "field": "priority"},
             {"label": "满意度", "field": "satisfactionScore"}],
            "高优先级与低满意度同时出现时触发最高等级预警。",
        ),
    ]


def _seed_rules() -> None:
    for rule in _power_rules() + _service_rules():
        if not db.get_rule_by_code(rule["ontology_id"], rule["code"]):
            db.upsert_rule(rule)


def _seed_sources() -> None:
    from ..services import mapping as mapping_service
    from ..services import sources

    for preset in sources.sample_sources():
        if db.get_source(preset["id"]):
            continue
        records = preset.pop("records")
        mapped = mapping_service.materialize_records(preset["mapping"], records)
        preset.update(
            {
                "enabled": True,
                "status": "ready",
                "last_error": "",
                "last_count": len(records),
                "last_triples": mapped["triple_count"],
                "last_synced_at": db.now_iso(),
                "records": records,
            }
        )
        db.upsert_source(preset, records)


def _seed_session() -> None:
    if db.list_sessions(limit=1):
        return
    session_id = "demo-overload"
    db.create_session(
        {
            "id": session_id,
            "title": "示例：变压器过载研判",
            "ontology_ids": [POWER_ID, SERVICE_ID],
            "context_mode": "auto",
            "analysis_mode": "general",
            "focus": [
                POWER_NS + "Transformer",
                POWER_NS + "Measurement",
                POWER_NS + "Defect",
            ],
        }
    )
    db.add_message(
        session_id,
        "assistant",
        "已挂载 **城市电网设备运维本体** 与 **客户服务本体**，按 SWM 的社会底图、任务范式与信息表达完成 7 张表的 RDF 映射。\n\n"
        "可以试试：\n"
        "- 用社会底图描述城东变电站的行业、领域、层级与区域。\n"
        "- 用任务范式拆解一次变压器过载研判。\n"
        "- DKE 八法里，关联化分析如何定位缺陷根因？\n"
        "- 运行 PO_LOAD_HIGH，看看哪些设备命中过载规则？\n"
        "- 网页停电公告和 API 实时量测里有什么新事实？\n"
        "- 客户投诉如何通过社会物理实体态对齐接入设备运维？",
        {"demo": True, "welcome": True},
    )


def _seed_bank_session() -> None:
    session_id = "bank-scitech-demo"
    if db.get_session(session_id):
        return
    db.create_session(
        {
            "id": session_id,
            "title": "银行科技金融 · 关键人员异动监测",
            "ontology_ids": [BANK_ID],
            "context_mode": "auto",
            "analysis_mode": "reasoning",
            "focus": [
                BANK_NS + "SciTechEnterprise",
                BANK_NS + "CoreProduct",
                BANK_NS + "CoreTechnicalAsset",
                BANK_NS + "CoreTechnicalPersonnel",
                BANK_NS + "EmployeeDeparture",
            ],
        }
    )
    db.add_message(
        session_id,
        "assistant",
        "已挂载 **商业银行科技金融本体（v1.1.0）**，并接通独立的银行场景库、规则与映射："
        "50 个模拟企业案例、8 条映射、14 条规则。\n\n"
        "本会话支持真正的反向推理：从风险等级反查前提、规则、事实与"
        "`企业—产品—技术—人员—行为`本体关系，并可校验建模是否自洽。\n\n"
        "可以试试：\n"
        "- 哪些企业当前命中了高风险规则？\n"
        "- 对企业A科技有限公司反向推理：为什么判定为高风险？\n"
        "- 反向校验本体建模的可靠性，准确率如何？\n"
        "- 如果企业A备案了备用人员，结论会怎么变化？\n"
        "- 生成A企业的研判报告。\n\n"
        "所有数据均为模拟数据，仅用于业务闭环验证，不替代人工风控审批。",
        {"demo": True, "welcome": True, "scene": "bank-scitech"},
    )


def seed_all(force: bool = False) -> dict:
    """初始化示例；force=True 时重建演示数据库与示例会话（不覆盖用户本体）。"""

    settings.ontology_dir.mkdir(parents=True, exist_ok=True)
    settings.materialized_dir.mkdir(parents=True, exist_ok=True)
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    _register_ontology(
        POWER_ID,
        "城市电网设备运维本体",
        "SWM 行业应用本体：社会底图（行业 / 领域 / 层级 / 区域）+ 任务范式（过载研判、缺陷根因、检修决策）+ 信息表达（量测、缺陷、工单、供应商）。",
        "power_ops.ttl",
    )
    _register_ontology(
        SERVICE_ID,
        "客户服务本体",
        "SWM 行业应用本体：社会底图（客户 / 渠道 / 组织）+ 任务范式（投诉受理、服务请求）+ 信息表达（工单、满意度），并与设备实体态对齐。",
        "customer_service.ttl",
    )
    _register_ontology(
        BANK_ID,
        "商业银行科技金融本体",
        "商业银行科技金融场景本体：银行侧组织与岗位、科创企业与核心技术人员、核心产品、核心技术资产、专利与人员行为。"
        "支撑‘企业—产品—技术—关键人员’绑定关系与人员异动风险监测。",
        "bank_scitech.ttl",
    )
    _create_demo_db(force=force)
    from .bank_seed import seed_bank

    bank_summary = seed_bank(force=force)
    _seed_mappings()
    _seed_rules()
    _seed_sources()
    _seed_session()
    _seed_bank_session()
    db.set_settings({"seed.version": SEED_VERSION, "seed.at": db.now_iso()})
    db.log_activity(
        "seed",
        "示例环境初始化完成",
        {
            "ontologies": [POWER_ID, SERVICE_ID, BANK_ID],
            "tables": 7,
            "mappings": 7,
            "bank": bank_summary,
        },
    )
    return {
        "ontologies": [POWER_ID, SERVICE_ID, BANK_ID],
        "demo_db": str(settings.demo_db_path),
        "bank_db": bank_summary["database"],
        "mappings": len(_mappings()),
        "bank_mappings": bank_summary["mappings"],
        "bank_rules": bank_summary["rules"],
    }


def ensure_seed() -> None:
    if db.get_setting("seed.version") == SEED_VERSION:
        return
    seed_all(force=False)


if __name__ == "__main__":  # pragma: no cover
    print(json.dumps(seed_all(force=True), ensure_ascii=False, indent=2))
