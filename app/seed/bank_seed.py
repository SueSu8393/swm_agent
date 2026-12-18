"""银行科技金融场景：生成映射数据库、样例数据、映射与规则。"""

from __future__ import annotations

import json
import random
import sqlite3
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .. import db
from ..config import settings
from ..services import bank as bank_service
from ..services.bank import BANK_ID, DATA_NS, NS

ENTERPRISE_COUNT = 50

NAMES = [
    "企业A科技有限公司",
    "企业B智能科技有限公司",
    "企业C半导体有限公司",
    "企业D生物医药有限公司",
    "星澜微电子科技有限公司",
    "澄明生物医药科技有限公司",
    "岚芯微电子科技有限公司",
    "岳川智能装备有限公司",
    "启明量子科技有限公司",
    "青禾新材料科技有限公司",
    "逐日新能源科技有限公司",
    "极瞳医疗科技有限公司",
    "归元机器人科技有限公司",
    "山止半导体有限公司",
    "知微传感科技有限公司",
    "澎湃动力电池科技有限公司",
    "松间数字科技有限公司",
    "观澜工业软件有限公司",
    "原野合成生物科技有限公司",
    "折光光学科技有限公司",
    "云舟卫星科技有限公司",
    "栖雁自动化科技有限公司",
    "太初算力科技有限公司",
    "明月光电子科技有限公司",
    "望舒医疗科技有限公司",
    "风禾储能科技有限公司",
    "青峦材料科技有限公司",
    "深蓝航海科技有限公司",
    "拾光显示科技有限公司",
    "鹿鸣芯片设计有限公司",
    "北辰精密仪器有限公司",
    "灵犀脑机科技有限公司",
    "长川功率半导体有限公司",
    "疏影生物技术有限公司",
    "空谷声学科技有限公司",
    "浮光光子科技有限公司",
    "栖桐智能电网科技有限公司",
    "望岳氢能科技有限公司",
    "听澜海洋科技有限公司",
    "云岫生物医药有限公司",
    "星野智能装备有限公司",
    "见山新材料有限公司",
    "溯洄环保科技有限公司",
    "一苇航天科技有限公司",
    "南枝农业科技有限公司",
    "松风工业互联网有限公司",
    "砚池数据科技有限公司",
    "竹外网络安全有限公司",
    "江晚医疗科技有限公司",
    "雪尽新能源科技有限公司",
]

ARCHETYPES = [
    "high", "medium", "backup", "high", "medium", "backup",
    "high", "medium", "backup", "high", "medium", "backup",
    "high", "medium", "backup", "high", "medium", "noncore_person",
    "high", "medium", "noncore_person", "high", "medium", "noncore_person",
    "high", "medium", "noncore_person", "high", "medium", "noncore_product",
    "high", "internal", "noncore_product", "high", "internal", "noncore_product",
    "immature", "internal", "noncore_product", "immature", "internal", "rumor",
    "immature", "nosignal", "rumor", "not_applicable", "nosignal", "binding_missing",
    "not_applicable", "binding_missing",
]

TRACK_TEMPLATES = {
    "人工智能芯片": {
        "products": ["高能效AI推理芯片", "边缘训练加速模块"],
        "technologies": ["可重构稀疏计算架构", "片上数据流编译技术"],
        "tech_types": ["专有工艺", "算法"],
        "fallback_brand": "A",
    },
    "集成电路": {
        "products": ["高性能MCU芯片", "车规级功率芯片"],
        "technologies": ["高能效计算架构", "低功耗封装工艺"],
        "tech_types": ["专有工艺", "专利技术"],
    },
    "人工智能/软件": {
        "products": ["智能决策算法平台", "多模态数据处理系统"],
        "technologies": ["多模态推理算法", "低资源训练框架"],
        "tech_types": ["算法", "算法"],
    },
    "生物医药": {
        "products": ["靶向治疗候选药物", "伴随诊断检测试剂"],
        "technologies": ["靶向递送专有工艺", "候选分子筛选算法"],
        "tech_types": ["专有工艺", "专利技术"],
    },
    "高端装备": {
        "products": ["高精度智能装配装备", "工业机器人控制单元"],
        "technologies": ["高精度运动控制算法", "核心部件装配工艺"],
        "tech_types": ["专有工艺", "算法"],
    },
    "新材料": {
        "products": ["特种功能复合材料", "高性能涂层材料"],
        "technologies": ["特种配方工艺", "规模化制备技术"],
        "tech_types": ["专有工艺", "专利技术"],
    },
    "新能源": {
        "products": ["高安全储能电芯", "高效氢燃料电池系统"],
        "technologies": ["电芯一致性控制工艺", "热管理算法"],
        "tech_types": ["专有工艺", "算法"],
    },
    "光电子/传感器": {
        "products": ["高精度光学传感模组", "低噪声信号处理单元"],
        "technologies": ["光学模组设计", "高精度标定算法"],
        "tech_types": ["专有工艺", "算法"],
    },
    "空天信息": {
        "products": ["卫星通信终端", "量子安全通信模块"],
        "technologies": ["抗干扰通信技术", "系统调度算法"],
        "tech_types": ["专利技术", "算法"],
    },
    "绿色科技": {
        "products": ["智能环境监测系统", "节能环保装备"],
        "technologies": ["核心控制算法", "专有工艺"],
        "tech_types": ["算法", "专有工艺"],
    },
}

SURNAMES = [
    "张", "王", "李", "赵", "陈", "刘", "杨", "黄", "周", "吴",
    "徐", "孙", "胡", "朱", "高", "林", "何", "郭", "马", "罗",
    "梁", "宋", "郑", "谢", "韩", "唐", "冯", "于", "董", "萧",
    "程", "曹", "袁", "邓", "许", "傅", "沈", "曾", "彭", "吕",
]
GIVEN_NAMES = [
    "伟", "敏", "静", "磊", "洋", "艳", "勇", "军", "杰", "娟",
    "涛", "明", "超", "霞", "平", "刚", "文", "辉", "建", "华",
    "红", "斌", "鹏", "宇", "晨", "思远", "嘉宁", "子涵", "雨辰",
    "知行", "若溪", "明轩", "诗雨", "俊杰", "文博", "佳宁", "一鸣",
]

TRUTH = {
    "high": {
        "grade": "高", "qualification": "技术连续性风险",
        "premises": (1, 1, 1, 1), "triggers": (1, 1, 1, 1), "exclusions": [],
        "reason": "前提成立，多条高可信事实跨来源印证，无备用方案，绑定脆弱。",
    },
    "medium": {
        "grade": "中", "qualification": "待核实线索",
        "premises": (1, 1, 1, 1), "triggers": (1, 1, 1, 1), "exclusions": [],
        "reason": "前提成立，有可溯源信号，但来源单一/可信度不足或备用方案未核实。",
    },
    "backup": {
        "grade": "无", "qualification": "不触发风险",
        "premises": (1, 1, 1, 0), "triggers": (1, 1, 1, 0),
        "exclusions": ["企业已备案可落地的备用人员或替代技术方案"],
        "reason": "识别到异动，但企业已备案可落地备用方案，链路在技术持有人缺位处断开。",
    },
    "noncore_person": {
        "grade": "无", "qualification": "不触发风险",
        "premises": (1, 1, 1, 1), "triggers": (0, 1, 0, 1),
        "exclusions": ["异动人员不属于核心产品对应的关键技术人员"],
        "reason": "异动人员不是核心产品对应的关键技术持有人。",
    },
    "noncore_product": {
        "grade": "无", "qualification": "不触发风险",
        "premises": (0, 1, 1, 1), "triggers": (0, 0, 0, 1),
        "exclusions": ["对应产品非核心营收产品"],
        "reason": "对应产品不是核心营收产品，产品边界不满足。",
    },
    "internal": {
        "grade": "无", "qualification": "不触发风险",
        "premises": (1, 1, 1, 1), "triggers": (1, 1, 1, 1),
        "exclusions": ["仅发生内部调岗，未离开企业"],
        "reason": "仅内部调岗，未发生离开企业的异动。",
    },
    "immature": {
        "grade": "无", "qualification": "不触发风险",
        "premises": (0, 1, 1, 1), "triggers": (0, 0, 0, 1),
        "exclusions": ["对应产品处于预研/试验阶段"],
        "reason": "对应产品尚处预研/试验阶段，产品技术前提不成立。",
    },
    "rumor": {
        "grade": "无", "qualification": "不触发风险",
        "premises": (1, 1, 1, 1), "triggers": (1, 1, 0, 1),
        "exclusions": ["仅有单一、无来源佐证的传闻"],
        "reason": "只有单一、无来源佐证的传闻，不作为判定依据。",
    },
    "nosignal": {
        "grade": "无", "qualification": "不触发风险",
        "premises": (1, 1, 1, 1), "triggers": (0, 1, 0, 1),
        "exclusions": ["未发现可溯源异动信号"],
        "reason": "未发现可溯源异动信号，事件边界不满足。",
    },
    "not_applicable": {
        "grade": "无", "qualification": "不触发风险",
        "premises": (1, 1, 0, 1), "triggers": (1, 1, 1, 1),
        "exclusions": ["对象不适用：技术已组织化沉淀，不高度依赖个人"],
        "reason": "技术已组织化沉淀、资料完整，不属于高度依赖少数骨干的对象。",
    },
    "binding_missing": {
        "grade": "无", "qualification": "不触发风险",
        "premises": (1, 0, 1, 1), "triggers": (0, 1, 0, 1),
        "exclusions": ["产品—技术—人员绑定关系缺失或未核实"],
        "reason": "产品、技术与人员之间的绑定关系缺失，须转人工复核。",
    },
}


def _track_for(name: str, index: int) -> str:
    if index == 0:
        return "人工智能芯片"
    if any(token in name for token in ("半导体", "微电子", "芯片", "功率")):
        return "集成电路"
    if any(token in name for token in ("生物医药", "生物技术", "医疗")):
        return "生物医药"
    if any(token in name for token in ("智能装备", "机器人", "自动化", "精密仪器", "声学", "脑机")):
        return "高端装备"
    if "新材料" in name or "材料" in name:
        return "新材料"
    if any(token in name for token in ("新能源", "储能", "氢能", "电池")):
        return "新能源"
    if any(token in name for token in ("光电子", "光学", "显示", "光子", "传感")):
        return "光电子/传感器"
    if any(token in name for token in ("卫星", "航天", "量子", "算力")):
        return "空天信息"
    if any(token in name for token in ("软件", "数字", "数据", "网络安全", "工业互联网")):
        return "人工智能/软件"
    if any(token in name for token in ("智能电网", "环保", "海洋", "农业")):
        return "绿色科技"
    return "人工智能/软件"


def _short_name(name: str) -> str:
    for suffix in ("股份有限公司", "科技有限公司", "有限公司"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def _brand(name: str) -> str:
    if name.startswith("企业") and len(name) > 2:
        return name[2]
    return _short_name(name)[:2]


def _next_person_name(rng: random.Random, used: set[str]) -> str:
    for _ in range(5000):
        candidate = rng.choice(SURNAMES) + rng.choice(GIVEN_NAMES)
        if candidate not in used:
            used.add(candidate)
            return candidate
    return "技术人员" + str(len(used) + 1)


def _d(day: date) -> str:
    return day.isoformat()


def _dt(day: date) -> str:
    return day.strftime("%Y-%m-%d")


def _iso_ym(day: date) -> str:
    return day.strftime("%Y-%m")


def _generate_dataset() -> dict[str, list[dict[str, Any]]]:
    rng = random.Random(20261216)
    now = datetime.now().astimezone()
    today = now.date()
    generated_at = now.strftime("%Y-%m-%d %H:%M")
    used_names: set[str] = set()
    data: dict[str, list[dict[str, Any]]] = {
        "enterprises": [],
        "core_products": [],
        "core_technologies": [],
        "personnel": [],
        "patents": [],
        "personnel_events": [],
        "backup_arrangements": [],
        "case_truth": [],
        "time_points": [],
    }
    counters: Counter[str] = Counter()
    event_counter = 0

    def next_id(prefix: str) -> str:
        counters[prefix] += 1
        return f"{prefix}{counters[prefix]:04d}"

    def add_event(
        enterprise_id: str,
        person_id: str,
        product_id: str,
        technology_id: str,
        event_type: str,
        event_date: date,
        channel: str,
        credibility: str,
        source_name: str,
        source_tag: str,
        description: str,
        source_detail: str,
        *,
        is_signal: int = 1,
        is_rumor: int = 0,
        conflict: int = 0,
        verified: int = 0,
    ) -> None:
        nonlocal event_counter
        event_counter += 1
        data["personnel_events"].append(
            {
                "id": next_id("EVT"),
                "enterprise_id": enterprise_id,
                "person_id": person_id,
                "product_id": product_id,
                "technology_id": technology_id,
                "event_type": event_type,
                "event_date": _dt(event_date),
                "source_channel": channel,
                "source_name": source_name,
                "source_detail": source_detail,
                "source_tag": source_tag,
                "credibility": credibility,
                "disclosure_method": "线上" if channel == "开源" else "线上+线下",
                "fact_description": description,
                "is_signal": is_signal,
                "is_rumor": is_rumor,
                "conflict_flag": conflict,
                "verified": verified,
                "note": "",
            }
        )

    background_pool = [
        ("研发立项", "闭源", "中", "企业报送研发项目立项材料", "企业报送", "下一代产品研发项目完成内部立项，尚处早期阶段。"),
        ("专利申请", "开源", "中", "国家知识产权局专利公开检索", "国家知识产权局", "企业新增一项发明专利申请进入公开阶段。"),
        ("竞业协议签署", "闭源", "中", "企业报送劳动与竞业协议材料", "企业报送", "核心技术人员竞业限制协议完成续签。"),
        ("岗位变动报备", "闭源", "中", "企业报送岗位变动备案", "企业报送", "研发组织内部岗位职责完成例行调整报备。"),
    ]

    for index, (name, archetype) in enumerate(zip(NAMES, ARCHETYPES)):
        enterprise_id = next_id("ENT")
        track = _track_for(name, index)
        template = TRACK_TEMPLATES[track]
        short_name = _short_name(name)
        brand = _brand(name)
        prefix = brand
        main_tech_id = next_id("TEC")
        second_tech_id = next_id("TEC")
        main_product_id = next_id("PRD")
        second_product_id = next_id("PRD")
        # 人员 ID 预分配，产品与人员互相引用。
        primary_id = next_id("PER")
        secondary_id = next_id("PER")
        ordinary_id = next_id("PER")
        backup_person_id = next_id("PER") if archetype == "backup" else ""

        high_risk = archetype == "high"
        backup_case = archetype == "backup"
        not_applicable = archetype == "not_applicable"
        binding_missing = archetype == "binding_missing"
        main_is_core = archetype not in {"noncore_product", "immature"}
        main_maturity = "预研" if archetype == "immature" else "成熟量产"
        high_dependency = 0 if not_applicable else 1
        listed = index % 3 == 0
        loan_stage = ["贷后", "贷前", "贷中"][index % 3]
        establishment = date(year=2012 + index % 8, month=1 + index % 12, day=1 + (index * 3) % 25)

        enterprise = {
            "id": enterprise_id,
            "name": name,
            "short_name": short_name,
            "industry_track": track,
            "industry_code": f"TRK-{index % 9 + 1:02d}",
            "legal_representative": _next_person_name(rng, used_names),
            "unified_social_credit_code": f"91310000MA{index:02d}SIM{index:02d}X",
            "establishment_date": _d(establishment),
            "registered_capital_wan": round(rng.uniform(800, 30000), 2),
            "employee_count": rng.randint(35, 520),
            "rd_staff_ratio": round(rng.uniform(32, 78), 1),
            "main_business": f"{track}领域核心产品研发、生产与销售",
            "high_dependency_flag": high_dependency,
            "loan_stage": loan_stage,
            "credit_limit_wan": round(rng.uniform(800, 20000), 2),
            "credit_balance_wan": round(rng.uniform(200, 12000), 2),
            "is_simulated": 1,
        }
        data["enterprises"].append(enterprise)

        primary_name = "张明远" if index == 0 else _next_person_name(rng, used_names)
        secondary_name = _next_person_name(rng, used_names)
        ordinary_name = _next_person_name(rng, used_names)
        backup_name = _next_person_name(rng, used_names) if backup_case else ""
        if primary_name not in used_names:
            used_names.add(primary_name)

        employee_status = "在职"
        social_status = "正常"
        patent_status = "正常"
        if archetype in {"high", "backup", "noncore_person", "noncore_product", "immature", "binding_missing", "not_applicable"}:
            employee_status = "已离职"
            social_status = "停保"
        if high_risk:
            patent_status = "已变更（专利登记簿已移除）"
        if archetype == "internal":
            employee_status = "在职（内部调岗）"
        if archetype in {"medium", "rumor"}:
            employee_status = "在职（异动待核实）"
        if archetype == "nosignal":
            employee_status = "在职"
            social_status = "正常"

        primary_department = rng.choice(["研发中心", "芯片架构部", "工艺研发部", "算法平台部"])
        secondary_department = rng.choice(["研发中心", "产品技术部", "工艺放大部"])
        ordinary_department = rng.choice(["研发中心", "工程验证部", "算法平台部"])
        joined_primary = today - timedelta(days=rng.randint(3 * 365, 9 * 365))
        joined_secondary = today - timedelta(days=rng.randint(2 * 365, 7 * 365))
        joined_ordinary = today - timedelta(days=rng.randint(1 * 365, 5 * 365))

        primary_mastered = None if binding_missing else main_tech_id
        primary = {
            "id": primary_id,
            "enterprise_id": enterprise_id,
            "full_name": primary_name,
            "gender": rng.choice(["男", "女"]),
            "birth_year_month": _iso_ym(today - timedelta(days=rng.randint(32 * 365, 52 * 365))),
            "job_position_name": rng.choice(["首席科学家", "研发副总裁", "核心技术负责人", "首席架构师"]),
            "department": primary_department,
            "role_type": "核心技术人员",
            "employment_status": employee_status,
            "social_security_status": social_status,
            "patent_inventor_status": patent_status,
            "non_compete_agreement_status": "已签署" if index % 5 else "未签署",
            "technical_document_contribution": (
                "技术已文档化，个人依赖低"
                if not_applicable
                else "掌握关键工艺参数，尚未形成组织沉淀"
            ),
            "is_key_holder": 1,
            "mastered_technology_id": primary_mastered,
            "contributes_to_product_id": main_product_id,
            "joined_at": _d(joined_primary),
            "left_at": "",
            "education": "博士",
            "note": "模拟关键技术人员",
        }
        secondary = {
            "id": secondary_id,
            "enterprise_id": enterprise_id,
            "full_name": secondary_name,
            "gender": rng.choice(["男", "女"]),
            "birth_year_month": _iso_ym(today - timedelta(days=rng.randint(30 * 365, 50 * 365))),
            "job_position_name": rng.choice(["技术总监", "研发总监", "系统架构师"]),
            "department": secondary_department,
            "role_type": "核心技术人员",
            "employment_status": "在职",
            "social_security_status": "正常",
            "patent_inventor_status": "正常",
            "non_compete_agreement_status": "已签署",
            "technical_document_contribution": "参与关键技术开发，部分文档已沉淀",
            "is_key_holder": 1,
            "mastered_technology_id": second_tech_id,
            "contributes_to_product_id": second_product_id,
            "joined_at": _d(joined_secondary),
            "left_at": "",
            "education": "硕士",
            "note": "模拟核心技术人员",
        }
        ordinary_status = "已离职" if archetype in {"noncore_person"} else "在职"
        ordinary_social = "停保" if archetype == "noncore_person" else "正常"
        ordinary = {
            "id": ordinary_id,
            "enterprise_id": enterprise_id,
            "full_name": ordinary_name,
            "gender": rng.choice(["男", "女"]),
            "birth_year_month": _iso_ym(today - timedelta(days=rng.randint(27 * 365, 42 * 365))),
            "job_position_name": rng.choice(["高级研发工程师", "算法工程师", "工艺工程师"]),
            "department": ordinary_department,
            "role_type": "一般研发人员",
            "employment_status": ordinary_status,
            "social_security_status": ordinary_social,
            "patent_inventor_status": "正常",
            "non_compete_agreement_status": "未签署",
            "technical_document_contribution": "参与模块开发，不掌握关键工艺参数",
            "is_key_holder": 0,
            "mastered_technology_id": None,
            "contributes_to_product_id": main_product_id,
            "joined_at": _d(joined_ordinary),
            "left_at": "",
            "education": "硕士",
            "note": "模拟一般研发人员",
        }
        data["personnel"].extend([primary, secondary, ordinary])
        if backup_case:
            backup_person = {
                "id": backup_person_id,
                "enterprise_id": enterprise_id,
                "full_name": backup_name,
                "gender": rng.choice(["男", "女"]),
                "birth_year_month": _iso_ym(today - timedelta(days=rng.randint(31 * 365, 50 * 365))),
                "job_position_name": "主任工程师（备案备用）",
                "department": primary_department,
                "role_type": "核心技术人员",
                "employment_status": "在职（备案备用）",
                "social_security_status": "正常",
                "patent_inventor_status": "正常",
                "non_compete_agreement_status": "已签署",
                "technical_document_contribution": "已完成技术交接并掌握关键参数",
                "is_key_holder": 0,
                "mastered_technology_id": main_tech_id,
                "contributes_to_product_id": main_product_id,
                "joined_at": _d(today - timedelta(days=rng.randint(2 * 365, 4 * 365))),
                "left_at": "",
                "education": "硕士",
                "note": "模拟已备案备用人员",
            }
            data["personnel"].append(backup_person)

        main_product_name = (
            "A1 高能效AI推理芯片"
            if index == 0
            else f"{prefix}X1 {template['products'][0]}"
        )
        second_product_name = (
            "A2 边缘训练加速模块"
            if index == 0
            else f"{prefix}X2 {template['products'][1]}"
        )
        main_tech_name = (
            "可重构稀疏计算架构"
            if index == 0
            else template["technologies"][0]
        )
        second_tech_name = (
            "片上数据流编译技术"
            if index == 0
            else template["technologies"][1]
        )
        main_revenue = round(rng.uniform(68, 91), 1) if main_is_core else round(rng.uniform(0, 18), 1)
        second_revenue = round(rng.uniform(2, 9), 1)
        main_product = {
            "id": main_product_id,
            "enterprise_id": enterprise_id,
            "product_name": main_product_name,
            "product_category": f"{track}产品",
            "product_maturity": main_maturity,
            "is_core_revenue_product": 1 if main_is_core else 0,
            "revenue_share_pct": main_revenue,
            "capacity_status": (
                "产能稳定，但关键工艺参数依赖个人"
                if high_risk
                else ("已组织化沉淀" if not_applicable else "正常")
            ),
            "iteration_status": "迭代受阻风险待核实" if high_risk else "正常迭代",
            "dependent_technology_id": main_tech_id,
            "description": "模拟核心产品",
        }
        second_product = {
            "id": second_product_id,
            "enterprise_id": enterprise_id,
            "product_name": second_product_name,
            "product_category": f"{track}产品",
            "product_maturity": "小批量" if index % 2 else "预研",
            "is_core_revenue_product": 0,
            "revenue_share_pct": second_revenue,
            "capacity_status": "预研/小批量阶段",
            "iteration_status": "按计划推进",
            "dependent_technology_id": second_tech_id,
            "description": "模拟非核心在研产品",
        }
        data["core_products"].extend([main_product, second_product])

        knowhow = "高" if not_applicable else "低" if archetype in {"high", "backup"} else "中"
        docs = "完整" if not_applicable else "不完整" if archetype in {"high", "backup"} else "部分完整"
        tech_dependency = "低" if not_applicable else "高"
        main_tech = {
            "id": main_tech_id,
            "enterprise_id": enterprise_id,
            "product_id": main_product_id,
            "technology_name": main_tech_name,
            "technology_type": template["tech_types"][0],
            "technology_field": track,
            "technology_readiness_level": "TRL 9" if main_is_core else "TRL 4",
            "know_how_accumulation_level": knowhow,
            "alternative_technology_filed": 1 if backup_case else 0,
            "technical_document_completeness": docs,
            "key_person_dependency": tech_dependency,
            "key_person_id": None if binding_missing else primary_id,
            "supports_core_product": 1 if main_is_core else 0,
            "description": "模拟核心技术资产",
        }
        second_tech = {
            "id": second_tech_id,
            "enterprise_id": enterprise_id,
            "product_id": second_product_id,
            "technology_name": second_tech_name,
            "technology_type": template["tech_types"][1],
            "technology_field": track,
            "technology_readiness_level": "TRL 5",
            "know_how_accumulation_level": "中",
            "alternative_technology_filed": 0,
            "technical_document_completeness": "部分完整",
            "key_person_dependency": "中",
            "key_person_id": secondary_id,
            "supports_core_product": 0,
            "description": "模拟在研技术资产",
        }
        data["core_technologies"].extend([main_tech, second_tech])

        # 备用方案事实（不进入本体类，作为监测/研判输入事实）。
        if backup_case:
            arrangement_type = "备用人员" if index % 2 == 0 else "替代技术"
            backup_name_value = backup_name if arrangement_type == "备用人员" else f"{main_tech_name}替代实现方案"
            backup_status = "已备案到位"
            backup_verified = 1
            backup_details = (
                f"企业已备案{arrangement_type}，完成技术交接、资料移交与授权，可覆盖核心产品对应技术。"
            )
        elif archetype == "medium":
            arrangement_type = "备用人员"
            backup_name_value = "待核实的备用人员"
            backup_status = "已报备未验证"
            backup_verified = 0
            backup_details = "企业口头报备拟由研发骨干接替，但未提供交接记录、授权文件与技术资料清单。"
        else:
            arrangement_type = "无"
            backup_name_value = ""
            backup_status = "未备案（企业确认无）"
            backup_verified = 1
            backup_details = "企业正式报送确认暂无备用人员及替代技术方案。"
        data["backup_arrangements"].append(
            {
                "id": next_id("BAK"),
                "enterprise_id": enterprise_id,
                "arrangement_type": arrangement_type,
                "backup_name": backup_name_value,
                "counterpart_person_id": backup_person_id if backup_case and arrangement_type == "备用人员" else "",
                "counterpart_technology_id": "",
                "status": backup_status,
                "details": backup_details,
                "evidence_source": "企业报送/尽职调查档案",
                "evidence_date": _dt(today - timedelta(days=rng.randint(15, 90))),
                "verified": backup_verified,
                "coverage_of_core_tech": 1 if backup_case else 0,
                "note": "",
            }
        )

        # 专利
        inventor_main = (
            f"其他发明人（原：{primary_name}）"
            if high_risk
            else f"{primary_name}、{secondary_name}"
        )
        patent_application = today - timedelta(days=rng.randint(3 * 365, 7 * 365))
        patent_grant = patent_application + timedelta(days=rng.randint(300, 700))
        application_second = today - timedelta(days=rng.randint(1 * 365, 3 * 365))
        data["patents"].extend(
            [
                {
                    "id": next_id("PAT"),
                    "enterprise_id": enterprise_id,
                    "technology_id": main_tech_id,
                    "patent_name": f"一种{main_tech_name}的实现方法及系统",
                    "application_number": f"CN{patent_application.year}1{index:04d}01",
                    "patent_owner": name,
                    "inventor_names": inventor_main,
                    "legal_status": "有效",
                    "annual_fee_payment_status": "正常",
                    "ownership_change": "发明人变更" if high_risk else "无",
                    "application_date": _d(patent_application),
                    "grant_date": _d(patent_grant),
                    "is_core_patent": 1,
                },
                {
                    "id": next_id("PAT"),
                    "enterprise_id": enterprise_id,
                    "technology_id": second_tech_id,
                    "patent_name": f"一种{second_tech_name}的优化方法",
                    "application_number": f"CN{application_second.year}1{index:04d}02",
                    "patent_owner": name,
                    "inventor_names": f"{secondary_name}、{primary_name}",
                    "legal_status": "审中",
                    "annual_fee_payment_status": "正常",
                    "ownership_change": "无",
                    "application_date": _d(application_second),
                    "grant_date": "",
                    "is_core_patent": 0,
                },
            ]
        )

        # 背景事实：增加样例数据密度，不参与异动判定。
        bg_count = 2 + (1 if backup_case else 0)
        chosen_bg = rng.sample(background_pool, min(bg_count, len(background_pool)))
        if backup_case:
            chosen_bg = [
                ("技术交接", "闭源", "中", "企业报送技术交接记录", "企业报送", "已向备案备用人员完成关键技术交接与授权。")
            ] + chosen_bg[:2]
        for offset, (bg_type, bg_channel, bg_cred, bg_source, bg_tag, bg_desc) in enumerate(chosen_bg):
            add_event(
                enterprise_id,
                primary_id,
                main_product_id,
                main_tech_id,
                bg_type,
                today - timedelta(days=rng.randint(80, 300) + offset * 5),
                bg_channel,
                bg_cred,
                bg_source,
                bg_tag,
                bg_desc,
                "企业报送/公开检索（背景事实）",
                is_signal=0,
                verified=1,
            )

        # 信号事实：按案例原型生成。
        departure_day = None
        if archetype == "high":
            departure_day = today - timedelta(days=rng.randint(12, 34))
            add_event(
                enterprise_id, primary_id, main_product_id, main_tech_id,
                "人员离职", departure_day, "闭源", "高", "地方人社部门", "劳动关系备案",
                f"{primary_name}与原单位解除劳动关系，企业申报减员。",
                "劳动关系备案与减员申报记录",
                verified=1,
            )
            add_event(
                enterprise_id, primary_id, main_product_id, main_tech_id,
                "社保停保", today - timedelta(days=rng.randint(10, 32)), "闭源", "高",
                "全国社会保险公共服务平台", "人社部社保平台",
                f"{primary_name}的社保缴费状态由正常转为停保。",
                "社会保险缴费状态查询结果",
                verified=1,
            )
            add_event(
                enterprise_id, primary_id, main_product_id, main_tech_id,
                "离职公告", today - timedelta(days=rng.randint(8, 28)), "开源", "高",
                "证券交易所公告" if listed else "企业官方公告", "交易所公告/官方披露",
                f"公司披露核心技术人员{primary_name}因个人原因申请离职。",
                "公开披露公告正文",
                verified=1,
            )
            add_event(
                enterprise_id, primary_id, main_product_id, main_tech_id,
                "招聘平台求职动态", today - timedelta(days=rng.randint(5, 26)), "开源", "低",
                "招聘平台公开简历动态", "招聘平台",
                f"{primary_name}的简历状态更新为“考虑新机会”，求职方向与现职高度相关。",
                "招聘平台公开简历动态",
            )
            add_event(
                enterprise_id, primary_id, main_product_id, main_tech_id,
                "官网团队撤换", today - timedelta(days=rng.randint(7, 27)), "开源", "中",
                "企业官网团队页", "企业官网",
                f"企业官网核心技术团队页面已不再显示{primary_name}。",
                "企业官网团队介绍页历史快照比对",
            )
            add_event(
                enterprise_id, primary_id, main_product_id, main_tech_id,
                "专利发明人变更", today - timedelta(days=rng.randint(9, 31)), "闭源", "高",
                "国家知识产权局专利登记簿", "国家知识产权局",
                f"核心专利发明人由{primary_name}变更为其他发明人。",
                "专利登记簿法律状态与发明人变更记录",
                verified=1,
            )
        elif archetype == "medium":
            medium_serial = sum(1 for a in ARCHETYPES[:index] if a == "medium")
            mode = medium_serial % 3
            if mode == 0:
                add_event(
                    enterprise_id, primary_id, main_product_id, main_tech_id,
                    "招聘平台求职动态", today - timedelta(days=rng.randint(8, 40)), "开源", "低",
                    "招聘平台公开简历动态", "招聘平台",
                    f"{primary_name}的简历状态更新为“开放新机会”。",
                    "招聘平台公开简历动态",
                )
                add_event(
                    enterprise_id, primary_id, main_product_id, main_tech_id,
                    "职场社交状态变更", today - timedelta(days=rng.randint(6, 35)), "开源", "低",
                    "职场社交平台公开主页", "职场社交",
                    f"{primary_name}的职场社交主页状态变更为“看机会”。",
                    "职场社交平台公开主页",
                )
            elif mode == 1:
                add_event(
                    enterprise_id, primary_id, main_product_id, main_tech_id,
                    "社保停保", today - timedelta(days=rng.randint(8, 36)), "闭源", "高",
                    "地方社保经办机构", "人社部社保平台",
                    f"{primary_name}的社保缴费记录出现停保。",
                    "社会保险缴费记录",
                    verified=1,
                )
            else:
                add_event(
                    enterprise_id, primary_id, main_product_id, main_tech_id,
                    "招聘平台求职动态", today - timedelta(days=rng.randint(10, 35)), "开源", "低",
                    "招聘平台公开简历动态", "招聘平台",
                    f"{primary_name}的简历状态近期有更新。",
                    "招聘平台公开简历动态",
                )
                add_event(
                    enterprise_id, primary_id, main_product_id, main_tech_id,
                    "官网团队撤换", today - timedelta(days=rng.randint(9, 30)), "开源", "中",
                    "企业官网团队页", "企业官网",
                    f"企业官网团队页出现{primary_name}的撤换痕迹。",
                    "企业官网团队页与历史快照比对",
                )
                add_event(
                    enterprise_id, primary_id, main_product_id, main_tech_id,
                    "官网团队状态矛盾", today - timedelta(days=rng.randint(8, 28)), "开源", "中",
                    "企业官网团队页", "企业官网",
                    f"另一页面仍显示{primary_name}在任，与团队页撤换信息冲突。",
                    "企业官网不同页面交叉比对",
                    conflict=1,
                )
        elif archetype == "backup":
            departure_day = today - timedelta(days=rng.randint(15, 40))
            add_event(
                enterprise_id, primary_id, main_product_id, main_tech_id,
                "人员离职", departure_day, "闭源", "高", "企业报送与社保核验", "劳动关系备案",
                f"{primary_name}已办理离职手续，社保缴费状态同步停保。",
                "企业报送离职材料与社保核验",
                verified=1,
            )
            add_event(
                enterprise_id, primary_id, main_product_id, main_tech_id,
                "社保停保", departure_day + timedelta(days=1), "闭源", "高",
                "地方社保经办机构", "人社部社保平台",
                f"{primary_name}的社保缴费状态为停保。",
                "社会保险缴费记录",
                verified=1,
            )
        elif archetype == "noncore_person":
            departure_day = today - timedelta(days=rng.randint(7, 35))
            add_event(
                enterprise_id, ordinary_id, main_product_id, main_tech_id,
                "人员离职", departure_day, "闭源", "高", "企业报送人事材料", "企业报送",
                f"一般研发人员{ordinary_name}离职，未担任核心产品对应技术持有人。",
                "企业报送离职人员清单",
                verified=1,
            )
            add_event(
                enterprise_id, ordinary_id, main_product_id, main_tech_id,
                "招聘平台求职动态", today - timedelta(days=rng.randint(5, 25)), "开源", "低",
                "招聘平台公开简历动态", "招聘平台",
                f"{ordinary_name}的简历出现求职动态。",
                "招聘平台公开简历动态",
            )
        elif archetype == "noncore_product":
            departure_day = today - timedelta(days=rng.randint(7, 30))
            add_event(
                enterprise_id, primary_id, main_product_id, main_tech_id,
                "人员离职", departure_day, "闭源", "高", "企业报送人事材料", "企业报送",
                f"核心技术人员{primary_name}离职，但其负责的“{main_product_name}”不是核心营收产品。",
                "企业报送离职材料与产品收入结构",
                verified=1,
            )
        elif archetype == "internal":
            add_event(
                enterprise_id, primary_id, main_product_id, main_tech_id,
                "内部调岗", today - timedelta(days=rng.randint(8, 30)), "闭源", "中",
                "企业报送岗位变动备案", "企业报送",
                f"{primary_name}从研发部门调至产品部门，劳动关系仍在本企业。",
                "岗位变动备案材料",
                verified=1,
            )
        elif archetype == "immature":
            departure_day = today - timedelta(days=rng.randint(7, 30))
            add_event(
                enterprise_id, primary_id, main_product_id, main_tech_id,
                "人员离职", departure_day, "闭源", "高", "企业报送人事材料", "企业报送",
                f"预研项目技术负责人{primary_name}离职，对应产品尚未量产。",
                "企业报送离职材料与研发项目阶段说明",
                verified=1,
            )
        elif archetype == "rumor":
            add_event(
                enterprise_id, primary_id, main_product_id, main_tech_id,
                "行业传闻", today - timedelta(days=rng.randint(2, 15)), "开源", "低",
                "行业社群讨论", "行业社群",
                f"行业社群传出{primary_name}可能离岗，但未提供原始来源。",
                "行业社群与技术论坛公开讨论",
                is_rumor=1,
            )
        elif archetype == "not_applicable":
            departure_day = today - timedelta(days=rng.randint(7, 30))
            add_event(
                enterprise_id, primary_id, main_product_id, main_tech_id,
                "人员离职", departure_day, "闭源", "高", "企业报送人事材料", "企业报送",
                f"核心技术人员{primary_name}离职；企业技术体系已完成组织化沉淀，职责可由多人接续。",
                "企业报送离职材料与技术资料清单",
                verified=1,
            )
        elif archetype == "binding_missing":
            departure_day = today - timedelta(days=rng.randint(7, 30))
            add_event(
                enterprise_id, primary_id, main_product_id, main_tech_id,
                "人员离职", departure_day, "闭源", "高", "企业报送人事材料", "企业报送",
                f"技术人员{primary_name}离职，但产品—技术—人员关系资料缺失，无法确认其为对应技术持有人。",
                "企业报送离职材料与尽调档案",
                verified=1,
            )

        if departure_day is not None:
            for person in data["personnel"]:
                if person["enterprise_id"] == enterprise_id and person["id"] == primary_id:
                    person["left_at"] = _d(departure_day)
                    if archetype in {"high", "backup", "noncore_product", "immature", "not_applicable", "binding_missing"}:
                        person["employment_status"] = "已离职"
                        person["social_security_status"] = "停保"
                if person["enterprise_id"] == enterprise_id and person["id"] == ordinary_id and archetype == "noncore_person":
                    person["left_at"] = _d(departure_day)
                    person["employment_status"] = "已离职"
                    person["social_security_status"] = "停保"

        truth = TRUTH[archetype]
        data["case_truth"].append(
            {
                "case_id": f"CASE-{index + 1:04d}",
                "enterprise_id": enterprise_id,
                "alert_id": f"ALM-{today.strftime('%Y%m%d')}-{index + 1:03d}",
                "generated_at": generated_at,
                "expected_grade": truth["grade"],
                "expected_qualification": truth["qualification"],
                "expected_reason": truth["reason"],
                "premise_flags_json": json.dumps(
                    {"p1": bool(truth["premises"][0]), "p2": bool(truth["premises"][1]),
                     "p3": bool(truth["premises"][2]), "p4": bool(truth["premises"][3])},
                    ensure_ascii=False,
                ),
                "trigger_flags_json": json.dumps(
                    {"object": bool(truth["triggers"][0]), "product": bool(truth["triggers"][1]),
                     "event": bool(truth["triggers"][2]), "gap": bool(truth["triggers"][3])},
                    ensure_ascii=False,
                ),
                "exclusion_hits_json": json.dumps(truth["exclusions"], ensure_ascii=False),
                "archetype": archetype,
            }
        )

    # 汇总业务时点：异动/背景事实、入离职、专利日期全部作为 TimePoint 个体。
    dates: set[str] = {_d(today)}
    for event in data["personnel_events"]:
        dates.add(event["event_date"])
    for person in data["personnel"]:
        for key in ("joined_at", "left_at"):
            if person.get(key):
                dates.add(person[key])
    for patent in data["patents"]:
        for key in ("application_date", "grant_date"):
            if patent.get(key):
                dates.add(patent[key])
    for item in sorted(dates):
        data["time_points"].append(
            {"id": item, "label": f"{item} 业务时点", "time_type": "业务时点"}
        )
    return data


SCHEMA = """
CREATE TABLE enterprises (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    short_name TEXT,
    industry_track TEXT,
    industry_code TEXT,
    legal_representative TEXT,
    unified_social_credit_code TEXT,
    establishment_date TEXT,
    registered_capital_wan REAL,
    employee_count INTEGER,
    rd_staff_ratio REAL,
    main_business TEXT,
    high_dependency_flag INTEGER,
    loan_stage TEXT,
    credit_limit_wan REAL,
    credit_balance_wan REAL,
    is_simulated INTEGER
);
CREATE TABLE core_products (
    id TEXT PRIMARY KEY,
    enterprise_id TEXT,
    product_name TEXT,
    product_category TEXT,
    product_maturity TEXT,
    is_core_revenue_product INTEGER,
    revenue_share_pct REAL,
    capacity_status TEXT,
    iteration_status TEXT,
    dependent_technology_id TEXT,
    description TEXT
);
CREATE TABLE core_technologies (
    id TEXT PRIMARY KEY,
    enterprise_id TEXT,
    product_id TEXT,
    technology_name TEXT,
    technology_type TEXT,
    technology_field TEXT,
    technology_readiness_level TEXT,
    know_how_accumulation_level TEXT,
    alternative_technology_filed INTEGER,
    technical_document_completeness TEXT,
    key_person_dependency TEXT,
    key_person_id TEXT,
    supports_core_product INTEGER,
    description TEXT
);
CREATE TABLE personnel (
    id TEXT PRIMARY KEY,
    enterprise_id TEXT,
    full_name TEXT,
    gender TEXT,
    birth_year_month TEXT,
    job_position_name TEXT,
    department TEXT,
    role_type TEXT,
    employment_status TEXT,
    social_security_status TEXT,
    patent_inventor_status TEXT,
    non_compete_agreement_status TEXT,
    technical_document_contribution TEXT,
    is_key_holder INTEGER,
    mastered_technology_id TEXT,
    contributes_to_product_id TEXT,
    joined_at TEXT,
    left_at TEXT,
    education TEXT,
    note TEXT
);
CREATE TABLE patents (
    id TEXT PRIMARY KEY,
    enterprise_id TEXT,
    technology_id TEXT,
    patent_name TEXT,
    application_number TEXT,
    patent_owner TEXT,
    inventor_names TEXT,
    legal_status TEXT,
    annual_fee_payment_status TEXT,
    ownership_change TEXT,
    application_date TEXT,
    grant_date TEXT,
    is_core_patent INTEGER
);
CREATE TABLE personnel_events (
    id TEXT PRIMARY KEY,
    enterprise_id TEXT,
    person_id TEXT,
    product_id TEXT,
    technology_id TEXT,
    event_type TEXT,
    event_date TEXT,
    source_channel TEXT,
    source_name TEXT,
    source_detail TEXT,
    source_tag TEXT,
    credibility TEXT,
    disclosure_method TEXT,
    fact_description TEXT,
    is_signal INTEGER,
    is_rumor INTEGER,
    conflict_flag INTEGER,
    verified INTEGER,
    note TEXT
);
CREATE TABLE backup_arrangements (
    id TEXT PRIMARY KEY,
    enterprise_id TEXT,
    arrangement_type TEXT,
    backup_name TEXT,
    counterpart_person_id TEXT,
    counterpart_technology_id TEXT,
    status TEXT,
    details TEXT,
    evidence_source TEXT,
    evidence_date TEXT,
    verified INTEGER,
    coverage_of_core_tech INTEGER,
    note TEXT
);
CREATE TABLE case_truth (
    case_id TEXT PRIMARY KEY,
    enterprise_id TEXT UNIQUE,
    alert_id TEXT,
    generated_at TEXT,
    expected_grade TEXT,
    expected_qualification TEXT,
    expected_reason TEXT,
    premise_flags_json TEXT,
    trigger_flags_json TEXT,
    exclusion_hits_json TEXT,
    archetype TEXT
);
CREATE TABLE time_points (
    id TEXT PRIMARY KEY,
    label TEXT,
    time_type TEXT
);
"""


def _insert_rows(conn: sqlite3.Connection, table: str, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    columns = list(rows[0].keys())
    placeholders = ",".join("?" for _ in columns)
    conn.executemany(
        f'INSERT INTO "{table}" ({",".join(columns)}) VALUES ({placeholders})',
        [tuple(row.get(column) for column in columns) for row in rows],
    )


def _create_database(path: Path, data: dict[str, list[dict[str, Any]]]) -> None:
    if path.exists():
        path.unlink()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA)
        for table in (
            "enterprises",
            "core_products",
            "core_technologies",
            "personnel",
            "patents",
            "personnel_events",
            "backup_arrangements",
            "case_truth",
            "time_points",
        ):
            _insert_rows(conn, table, data[table])
        conn.commit()
    finally:
        conn.close()


def _mapping(mapping_id: str, name: str, table: str, class_iri: str, config: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": mapping_id,
        "ontology_id": BANK_ID,
        "name": name,
        "table_name": table,
        "class_iri": class_iri,
        "config": {**config, "database": "bank_scitech"},
        "enabled": 1,
    }


def _bank_mappings() -> list[dict[str, Any]]:
    def ent(value: str = "{value}") -> str:
        return f"{DATA_NS}enterprise/{value}"

    def product(value: str = "{value}") -> str:
        return f"{DATA_NS}product/{value}"

    def technology(value: str = "{value}") -> str:
        return f"{DATA_NS}technology/{value}"

    def person(value: str = "{value}") -> str:
        return f"{DATA_NS}personnel/{value}"

    def patent(value: str = "{value}") -> str:
        return f"{DATA_NS}patent/{value}"

    def behavior(value: str = "{value}") -> str:
        return f"{DATA_NS}behavior/{value}"

    def time(value: str = "{value}") -> str:
        return f"{DATA_NS}time/{value}"

    def prop(column: str, local: str, kind: str = "literal", datatype: str = "xsd:string", **extra: Any) -> dict[str, Any]:
        return {
            "column": column,
            "predicate": NS + local,
            "kind": kind,
            "datatype": datatype,
            **extra,
        }

    event_classes = {
        "人员离职": "EmployeeDeparture",
        "外部求职": "ExternalJobSeeking",
        "跳槽": "JobHopping",
        "内部调岗": "InternalTransfer",
        "技术交接": "TechnicalHandover",
        "岗位变动报备": "ReportPositionChange",
        "竞业协议签署": "SignNonCompeteAgreement",
        "研发立项": "RAndDProjectInitiation",
        "专利申请": "PatentApplication",
        "技术文档归档": "ArchiveTechnicalDocument",
        "研发投入": "RAndDInvestment",
        "扩产招人": "CapacityExpansionRecruitment",
    }
    person_classes = {
        "核心技术人员": NS + "CoreTechnicalPersonnel",
        "一般研发人员": NS + "Person",
        "职能人员": NS + "Person",
    }
    return [
        _mapping(
            "map-bank-enterprises", "银行场景·科创企业", "enterprises", NS + "SciTechEnterprise",
            {
                "id_column": "id",
                "subject_template": ent("{id}"),
                "label_column": "name",
                "properties": [
                    prop("legal_entity_name", "legalEntityName"),
                    prop("unified_social_credit_code", "unifiedSocialCreditCode"),
                    prop("establishment_date", "establishmentDate", datatype="xsd:date"),
                    prop("industry_track", "industryTrack"),
                    prop("legal_representative", "legalRepresentativeName"),
                    prop("rd_staff_ratio", "technicalStaffComposition"),
                ],
            },
        ),
        _mapping(
            "map-bank-products", "银行场景·核心产品", "core_products", NS + "CoreProduct",
            {
                "id_column": "id",
                "subject_template": product("{id}"),
                "label_column": "product_name",
                "properties": [
                    prop("id", "productId"),
                    prop("product_category", "productCategory"),
                    prop("product_maturity", "productMaturity"),
                    prop("is_core_revenue_product", "isCoreRevenueProduct", datatype="xsd:boolean"),
                    prop("capacity_status", "capacityAndIterationStatus"),
                    prop("dependent_technology_id", "dependsOn", kind="iri", object_template=technology()),
                ],
            },
        ),
        _mapping(
            "map-bank-product-enterprise", "银行场景·企业生产产品", "core_products", NS + "SciTechEnterprise",
            {
                "id_column": "enterprise_id",
                "subject_template": ent("{id}"),
                "label_column": "",
                "properties": [
                    prop("id", "manufactures", kind="iri", object_template=product()),
                ],
            },
        ),
        _mapping(
            "map-bank-technologies", "银行场景·核心技术资产", "core_technologies", NS + "CoreTechnicalAsset",
            {
                "id_column": "id",
                "subject_template": technology("{id}"),
                "label_column": "technology_name",
                "properties": [
                    prop("id", "technologyId"),
                    prop("technology_name", "technologyName"),
                    prop("technology_type", "technologyType"),
                    prop("technology_field", "technologyField"),
                    prop("technology_readiness_level", "technologyReadinessLevel"),
                    prop("know_how_accumulation_level", "knowHowAccumulationLevel"),
                    prop("alternative_technology_filed", "alternativeTechnologyFiled", datatype="xsd:boolean"),
                    prop("supports_core_product", "supportsCoreProduct", datatype="xsd:boolean"),
                    prop("key_person_id", "attachedTo", kind="iri", object_template=person()),
                ],
            },
        ),
        _mapping(
            "map-bank-personnel", "银行场景·核心技术人员", "personnel", NS + "CoreTechnicalPersonnel",
            {
                "id_column": "id",
                "subject_template": person("{id}"),
                "label_column": "full_name",
                "class_column": "role_type",
                "class_map": person_classes,
                "properties": [
                    prop("full_name", "fullName"),
                    prop("gender", "gender"),
                    prop("birth_year_month", "birthYearMonth"),
                    prop("job_position_name", "jobPositionName"),
                    prop("employment_status", "employmentStatus"),
                    prop("social_security_status", "socialSecurityStatus"),
                    prop("patent_inventor_status", "patentInventorStatus"),
                    prop("non_compete_agreement_status", "nonCompeteAgreementStatus"),
                    prop("technical_document_contribution", "technicalDocumentContribution"),
                    prop("enterprise_id", "affiliatedWith", kind="iri", object_template=ent()),
                    prop("mastered_technology_id", "masters", kind="iri", object_template=technology()),
                    prop("contributes_to_product_id", "contributesTo", kind="iri", object_template=product()),
                    prop("joined_at", "joinedAt", kind="iri", object_template=time()),
                    prop("left_at", "leftAt", kind="iri", object_template=time()),
                ],
            },
        ),
        _mapping(
            "map-bank-patents", "银行场景·核心专利", "patents", NS + "Patent",
            {
                "id_column": "id",
                "subject_template": patent("{id}"),
                "label_column": "patent_name",
                "properties": [
                    prop("application_number", "patentOrApplicationNumber"),
                    prop("patent_owner", "patentOwner"),
                    prop("inventor_names", "inventorRegistration"),
                    prop("legal_status", "patentLegalStatus"),
                    prop("annual_fee_payment_status", "annualFeePaymentStatus"),
                    prop("ownership_change", "patentLicenseTransferPledge"),
                    prop("technology_id", "embodiedAs", kind="iri", object_template=technology()),
                    prop("application_date", "appliedAt", kind="iri", object_template=time()),
                    prop("grant_date", "grantedAt", kind="iri", object_template=time()),
                ],
            },
        ),
        _mapping(
            "map-bank-events", "银行场景·人员与组织行为事实", "personnel_events", NS + "BusinessImplementation",
            {
                "id_column": "id",
                "subject_template": behavior("{id}"),
                "label_column": "fact_description",
                "class_column": "event_type",
                "class_map": {key: NS + value for key, value in event_classes.items()},
                "properties": [
                    prop("person_id", "involves", kind="iri", object_template=person()),
                    prop("product_id", "actsOn", kind="iri", object_template=product()),
                    prop("technology_id", "affects", kind="iri", object_template=technology()),
                    prop("event_date", "occursAt", kind="iri", object_template=time()),
                ],
            },
        ),
        _mapping(
            "map-bank-timepoints", "银行场景·业务时点", "time_points", NS + "TimePoint",
            {
                "id_column": "id",
                "subject_template": time("{id}"),
                "label_column": "label",
                "properties": [],
            },
        ),
    ]


def _seed_bank_mappings() -> int:
    mappings = _bank_mappings()
    for mapping in mappings:
        db.upsert_mapping(mapping)
    return len(mappings)


def _rule(
    code: str,
    name: str,
    category: str,
    severity: str,
    priority: int,
    when: dict[str, Any],
    then: dict[str, Any],
    evidence: list[dict[str, str]],
    description: str,
) -> dict[str, Any]:
    return {
        "id": "rule-" + code.lower().replace("_", "-"),
        "ontology_id": BANK_ID,
        "code": code,
        "name": name,
        "category": category,
        "target": NS + "SciTechEnterprise",
        "severity": severity,
        "priority": priority,
        "enabled": True,
        "description": description,
        "source": "科创企业关键技术人员异动风险监测 · 业务说明与流程 IPO",
        "when": when,
        "then": then,
        "evidence": evidence,
        "version": 1,
    }


def _bank_rules() -> list[dict[str, Any]]:
    premises = [
        {"field": "premiseMaturity", "op": "eq", "value": True},
        {"field": "premiseBinding", "op": "eq", "value": True},
        {"field": "premiseApplicable", "op": "eq", "value": True},
        {"field": "premiseChain", "op": "eq", "value": True},
    ]
    high_when = {
        "all": premises + [
            {"field": "backupStatus", "op": "eq", "value": "none"},
            {"field": "highTrustCoreCount", "op": "gte", "value": 2},
            {"field": "sourceNameCount", "op": "gte", "value": 2},
            {"field": "highTrustMultipleSources", "op": "eq", "value": True},
            {"field": "coreSignalCount", "op": "gte", "value": 1},
            {"field": "triggerEvent", "op": "eq", "value": True},
            {"field": "onlyInternalTransfer", "op": "eq", "value": False},
            {"field": "rumorOnly", "op": "eq", "value": False},
        ]
    }
    medium_when = {
        "all": premises + [
            {"field": "backupStatus", "op": "ne", "value": "confirmed_available"},
            {"field": "coreSignalCount", "op": "gte", "value": 1},
            {"field": "triggerEvent", "op": "eq", "value": True},
            {"field": "onlyInternalTransfer", "op": "eq", "value": False},
            {"field": "rumorOnly", "op": "eq", "value": False},
            {"not": {"all": [
                {"field": "backupStatus", "op": "eq", "value": "none"},
                {"field": "highTrustCoreCount", "op": "gte", "value": 2},
                {"field": "sourceNameCount", "op": "gte", "value": 2},
                {"field": "highTrustMultipleSources", "op": "eq", "value": True},
            ]}},
        ]
    }
    return [
        _rule(
            "BK_HIGH_RISK", "异动高风险判定", "risk", "高", 10, high_when,
            {"type": "risk_level", "field": "riskGrade", "value": "高",
             "reason": "前置假设成立、多源高可信事实交叉印证、无已备案备用方案，判定技术连续性高风险。"},
            [{"label": "高可信核心事实", "field": "highTrustCoreCount"},
             {"label": "独立高可信来源", "field": "sourceNameCount"},
             {"label": "备用方案状态", "field": "backupStatus"}],
            "按业务说明 A01 高风险口径：前置假设成立、四类触发边界满足、高可信多源印证且无可落地备用方案。",
        ),
        _rule(
            "BK_MEDIUM_RISK", "异动中风险待核实", "risk", "中", 20, medium_when,
            {"type": "risk_level", "field": "riskGrade", "value": "中",
             "reason": "前提成立、存在可溯源核心信号，但来源单一/可信度不足或备用方案未核实。"},
            [{"label": "高可信核心事实", "field": "highTrustCoreCount"},
             {"label": "核心异动信号", "field": "coreSignalCount"},
             {"label": "备用方案状态", "field": "backupStatus"}],
            "按业务说明 A01 中风险口径：仅作待人工核实线索，不作确定性风险结论。",
        ),
        _rule(
            "BK_NO_RISK", "不触发风险告警", "tag", "低", 90,
            {"field": "riskDecision", "op": "eq", "value": "no"},
            {"type": "tag", "tag": "不触发风险告警", "category": "边界校验", "color": "#94A3B8"},
            [{"label": "判定", "field": "riskDecision"}],
            "未满足高风险或中风险条件，不生成风险告警卡片；保留完整研判与边界说明。",
        ),
        _rule(
            "BK_BACKUP_BREAK", "已备案备用方案断链", "tag", "低", 40,
            {"field": "backupStatus", "op": "eq", "value": "confirmed_available"},
            {"type": "tag", "tag": "链路在技术持有人缺位处断开", "category": "风险排除", "color": "#34D399"},
            [{"label": "备用方案", "field": "backupStatus"}],
            "已备案可落地的备用人员或替代技术方案，技术能力已沉淀于组织，链路断开。",
        ),
        _rule(
            "BK_INTERNAL_TRANSFER", "仅内部调岗排除", "tag", "低", 45,
            {"field": "onlyInternalTransfer", "op": "eq", "value": True},
            {"type": "tag", "tag": "仅内部调岗，不触发", "category": "风险排除", "color": "#94A3B8"},
            [{"label": "仅内部调岗", "field": "onlyInternalTransfer"}],
            "仅发生企业内部调岗、未离开企业，不属于本场景监测的异动。",
        ),
        _rule(
            "BK_NONCORE_EXCLUDED", "非核心对象/产品排除", "tag", "低", 46,
            {"field": "onlyNonCoreSignal", "op": "eq", "value": True},
            {"type": "tag", "tag": "异动对象/产品不在核心范围", "category": "风险排除", "color": "#94A3B8"},
            [{"label": "仅有非核心信号", "field": "onlyNonCoreSignal"}],
            "异动人员或产品不属于核心范围，对象/产品边界不满足。",
        ),
        _rule(
            "BK_RUMOR_EXCLUDED", "无来源传闻不采信", "tag", "低", 47,
            {"field": "rumorOnly", "op": "eq", "value": True},
            {"type": "tag", "tag": "无来源佐证传闻不采信", "category": "风险排除", "color": "#94A3B8"},
            [{"label": "仅无来源传闻", "field": "rumorOnly"}],
            "单一、无来源佐证的小道传闻或社交碎片，不作为判定依据。",
        ),
        _rule(
            "BK_WEAK_SIGNAL", "弱信号待人工核实", "alert", "中", 30,
            {"all": [
                {"field": "highTrustCoreCount", "op": "eq", "value": 0},
                {"field": "coreSignalCount", "op": "gte", "value": 1},
                {"field": "onlyInternalTransfer", "op": "eq", "value": False},
                {"field": "rumorOnly", "op": "eq", "value": False},
            ]},
            {"type": "alert", "title": "{label} 出现低可信弱信号",
             "summary": "现有信号均为中/低可信线索，单独不作为判定依据。",
             "advice": "标注“待人工核实”，补取社保、个税、劳动关系或专利等闭源证据。"},
            [{"label": "高可信核心事实", "field": "highTrustCoreCount"},
             {"label": "核心信号", "field": "coreSignalCount"}],
            "仅有中/低可信线索时标注弱信号，按 W01 只给关注或提示级预警，不发正式风险告警。",
        ),
        _rule(
            "BK_BACKUP_UNVERIFIED", "备用方案未核实降级", "alert", "中", 28,
            {"all": [
                {"field": "backupStatus", "op": "eq", "value": "unverified"},
                {"field": "coreSignalCount", "op": "gte", "value": 1},
                {"field": "onlyInternalTransfer", "op": "eq", "value": False},
                {"field": "rumorOnly", "op": "eq", "value": False},
            ]},
            {"type": "alert", "title": "{label} 备用方案尚未核实",
             "summary": "企业报备的备用人员或替代技术方案缺少交接、授权与资料证据。",
             "advice": "降为中风险待人工核实，要求企业补交可落地证明材料。"},
            [{"label": "备用方案状态", "field": "backupStatus"}],
            "备用方案未核实则降为中风险待人工核验，不得作高风险确定性结论。",
        ),
        _rule(
            "BK_PREMISE_FAIL", "前提校验未通过", "alert", "中", 15,
            {"field": "premiseAll", "op": "eq", "value": False},
            {"type": "alert", "title": "{label} 前提校验未全部通过",
             "summary": "四条前置假设至少一条不成立，风险告警结论失效或不得作出。",
             "advice": "核对产品成熟度、强绑定关系、对象适用性与传导链断点，必要时转人工复核。"},
            [{"label": "前提1", "field": "premiseMaturity"},
             {"label": "前提2", "field": "premiseBinding"},
             {"label": "前提3", "field": "premiseApplicable"},
             {"label": "前提4", "field": "premiseChain"}],
            "按第三章前置假设边界，任一前提不成立则风险告警结论失效，必须逐条展示校验结果。",
        ),
        _rule(
            "BK_CROSS_VERIFIED", "多源高可信交叉印证", "tag", "中", 30,
            {"field": "highTrustMultipleSources", "op": "eq", "value": True},
            {"type": "tag", "tag": "多源高可信事实交叉印证", "category": "证据质量", "color": "#60A5FA"},
            [{"label": "高可信事实", "field": "highTrustCoreCount"},
             {"label": "独立来源", "field": "sourceNameCount"}],
            "多条高可信事实来自不同独立来源，提高事实可信度；仍须核对对象与产品边界。",
        ),
        _rule(
            "BK_PATENT_CHANGED", "专利发明人变更提示", "alert", "高", 25,
            {"field": "patentInventorChanged", "op": "eq", "value": True},
            {"type": "alert", "title": "{label} 专利发明人发生变更",
             "summary": "专利登记簿或人员发明人身份出现变更，需核验技术控制力与知识沉淀。",
             "advice": "核查专利登记簿、离职交接记录与竞业协议执行情况。"},
            [{"label": "专利发明人变更", "field": "patentInventorChanged"}],
            "专利法律权属通常仍归企业，本规则用于识别技术控制力变化的公开/权威信号。",
        ),
        _rule(
            "BK_FACT_CONFLICT", "多源事实冲突", "alert", "高", 12,
            {"field": "hasFactConflict", "op": "eq", "value": True},
            {"type": "alert", "title": "{label} 多源事实存在冲突",
             "summary": "公开渠道信息相互矛盾，不能直接用于确定性判定。",
             "advice": "转人工核查原始来源与更新时间，不将冲突线索直接作为风险结论。"},
            [{"label": "存在冲突", "field": "hasFactConflict"}],
            "按 S01 交叉核验规则，事实冲突转人工处理。",
        ),
        _rule(
            "BK_NO_SIGNAL", "未发现可溯源核心信号", "tag", "低", 80,
            {"field": "coreSignalCount", "op": "eq", "value": 0},
            {"type": "tag", "tag": "未发现可溯源核心异动信号", "category": "边界校验", "color": "#94A3B8"},
            [{"label": "核心信号数", "field": "coreSignalCount"}],
            "未发现核心产品对应技术持有人的可溯源异动信号，事件边界不满足。",
        ),
    ]


def _seed_bank_rules() -> int:
    rules = _bank_rules()
    for rule in rules:
        db.upsert_rule(rule)
    return len(rules)


def seed_bank(force: bool = False) -> dict[str, Any]:
    """初始化银行场景库、映射与规则；force=True 时重建业务库。"""

    path = settings.bank_db_path
    created = False
    if force or not path.exists():
        data = _generate_dataset()
        _create_database(path, data)
        created = True
    mappings = _seed_bank_mappings()
    rules = _seed_bank_rules()
    bank_service.clear_cache()
    try:
        from ..services import ontology as onto

        onto.registry.invalidate(BANK_ID)
    except Exception:
        pass
    db.log_activity(
        "seed",
        "银行科技金融场景初始化完成",
        {
            "database": str(path),
            "created": created,
            "mappings": mappings,
            "rules": rules,
        },
    )
    return {
        "database": str(path),
        "created": created,
        "mappings": mappings,
        "rules": rules,
    }


if __name__ == "__main__":  # pragma: no cover
    print(json.dumps(seed_bank(force=True), ensure_ascii=False, indent=2))
