"""风险成熟度：六阶语义、角色视角、版本控制、失效联动与页面可访问性。"""

from __future__ import annotations

import re
from html.parser import HTMLParser

import pytest

from app import db
from app.config import settings
from app.services import risk

from tests.helpers import AuthenticatedTestClient as TestClient
from app.main import app


class _MarkupChecker(HTMLParser):
    """轻量标签栈：服务器模板必须闭合正确，不能靠浏览器容错把阶段内容挤到主容器外。"""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, dict[str, str | None]]] = []
        self.mismatches: list[tuple[str, tuple[int, int]]] = []
        self.ancestors: dict[str, list[tuple[str, dict[str, str | None]]]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.VOID:
            return
        attributes = dict(attrs)
        self.stack.append((tag, attributes))
        ident = attributes.get("id")
        if ident:
            self.ancestors[ident] = list(self.stack[:-1])

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        return

    def handle_endtag(self, tag: str) -> None:
        if tag in self.VOID:
            return
        if self.stack and self.stack[-1][0] == tag:
            self.stack.pop()
            return
        self.mismatches.append((tag, self.getpos()))
        # 模拟浏览器的错误恢复：弹到最近的同名开始标签，便于报告后续所有错位。
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break


@pytest.fixture()
def isolated_risk(tmp_path):
    """在独立临时库上从零初始化，避免写操作污染演示数据。"""

    target = tmp_path / "phantom-risk-test.db"
    original = settings.db_path
    object.__setattr__(settings, "db_path", target)
    risk.reset_runtime_state_for_tests()
    db.init_db()
    risk.ensure_initialized()
    try:
        yield target
    finally:
        risk.reset_runtime_state_for_tests()
        object.__setattr__(settings, "db_path", original)


def _task_id(wf: dict, *, status: str | None = None) -> str:
    tasks = wf["warnings"]["w02"]
    for task in tasks:
        if status is None or task["status"] == status:
            return task["id"]
    return tasks[0]["id"]


def test_roles_see_different_risk_content(isolated_risk):
    manager = risk.home_view("customer_manager")
    reviewer = risk.home_view("risk_reviewer")
    management = risk.home_view("management")

    assert manager["counts"]["visible"] == 17
    assert reviewer["counts"]["visible"] == 15
    assert management["counts"]["visible"] == 50
    assert manager["role"] == "customer_manager" and "客户经理" in manager["persona"]["label"]
    assert reviewer["role"] == "risk_reviewer"
    assert management["role"] == "management"

    # 客户经理只看到贷前经办企业，且只有中风险待核实告警，不见高风险卡片。
    for wf in risk.visible_workflows("customer_manager"):
        assert wf["loan_stage"] == "贷前"
    assert manager["alerts"] and {a["risk_level"] for a in manager["alerts"]} == {"中"}
    assert manager["counts"]["alerts_active"] == 10
    assert manager["counts"]["alerts_invalid"] == 0
    assert manager["w01"] and {w["level"] for w in manager["w01"]} <= {"关注", "提示"}

    # 风控审查人员：高风险、冲突线索与结论变化件，能看到高风险红标和失效件。
    assert "高" in {a["risk_level"] for a in reviewer["alerts"]}
    assert any(wf["needs_review"] for wf in reviewer["assessments"])
    visible_ids = {wf["enterprise_id"] for wf in risk.visible_workflows("risk_reviewer")}
    assert "ENT0001" in visible_ids and "ENT0008" in visible_ids
    assert "ENT0002" not in visible_ids and "ENT0005" not in visible_ids

    # 业务管理人员：全量名单，重点提醒中同时出现失效件与更新待复核件。
    assert management["counts"]["alerts_active"] == 21
    assert management["counts"]["alerts_invalid"] == 1
    assert management["counts"]["needs_review"] == 2
    assert management["alerts"][0]["status"] == "invalid"
    risk_levels = {a["risk_level"] for a in management["alerts"]}
    assert risk_levels == {"高", "中"}
    assert any(a["status"] == "invalid" for a in management["alerts"])
    assert any(a["needs_review"] for a in management["assessments"])
    assert management["ladder"][0]["code"] == "发现" and management["ladder"][-1]["code"] == "判定"
    assert [s["key"] for s in management["ladder"]] == [
        "discover",
        "predict",
        "warn",
        "alert",
        "assess",
        "judge",
    ]


def test_predictions_are_conclusions_not_risk_levels(isolated_risk):
    wf = risk.get_workflow("ENT0001")
    pred = wf["prediction"]
    assert pred["tag"] == "预测结论" and pred["not_risk_level"] is True
    items = pred["items"]
    assert [i["code"] for i in items] == ["P01", "P02", "P03", "P04"]
    assert "信号强度" in items[0]["name"]
    assert "脆弱" in items[1]["name"]
    assert "备用" in items[2]["name"] and "缺口" in items[2]["name"]
    assert "传导" in items[3]["name"]
    assert all(i["label"] and 0 <= i["score"] <= 100 for i in items)
    assert all(not i["label"].startswith(("高风险", "中风险", "无风险")) for i in items)
    # 同一预测不写入告警等级字段。
    assert "risk_level" not in pred and "grade" not in pred

    # 无风险企业同样有预测结论，但不生成告警卡片或评估。
    safe = risk.get_workflow("ENT0046")
    assert safe["prediction"]["tag"] == "预测结论"
    assert safe["alert"] is None and safe["alert_status"] == "none"
    assert safe["assessment"] is None and safe["judgment"] is None


def test_warning_levels_and_manual_verification_are_mandatory(isolated_risk):
    levels = set()
    found_returned = False
    for wf in risk._workflows():
        bundle = wf["warnings"]
        for warning in bundle["w01"]:
            levels.add(warning["level"])
            assert warning["code"] == "W01"
            assert warning["verification_label"] == "待人工核实"
            assert warning["requires_manual"] is True
        for task in bundle["w02"]:
            assert task["code"] == "W02"
            assert task["status"] in {"待核查", "核查中", "已回流"}
            if task["returned_facts"]:
                found_returned = True
                assert all(f["source"] and f["credibility"] for f in task["returned_facts"])
    assert levels == {"关注", "提示"}
    assert found_returned
    # 弱信号企业当前没有高可信印证，S01 必须落在“单一弱信号 / 冲突”。
    wf = risk.get_workflow("ENT0002")
    assert wf["assessment"]["s01"]["kind"] == "single_weak"
    assert wf["assessment"]["s01"]["label"] == "单一弱信号"
    assert wf["alert"]["risk_level"] == "中"
    assert "待人工核实" in wf["alert"]["one_line_conclusion"]


def test_alert_card_only_for_high_or_medium_with_fixed_fields(isolated_risk):
    active = 0
    invalid = 0
    for wf in risk._workflows():
        alert = wf["alert"]
        if wf["alert_status"] == "none":
            assert alert is None
            assert wf["current_grade"] == "无"
            continue
        assert alert is not None
        assert alert["risk_level"] in {"高", "中"}
        assert re.fullmatch(r"ALM-\d{8}-\d{3}", alert["alert_id"])
        assert alert["enterprise_id"] == wf["enterprise_id"] and alert["enterprise_name"] == wf["enterprise_name"]
        assert len(alert["one_line_conclusion"]) <= 80
        assert alert["one_line_conclusion"]
        if alert["risk_level"] == "中":
            assert "待人工核实" in alert["one_line_conclusion"]
        assert alert["source_tags"] and alert["source_tags_list"]
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", alert["generated_at"])
        assert alert["detail_label"] == "查看完整研判报告"
        assert alert["detail_url"] == f"/risk/enterprises/{wf['enterprise_id']}/report"
        assert alert["version"] >= 1
        if wf["alert_status"] == "active":
            active += 1
            assert alert["valid"] is True and alert["status"] == "active"
        else:
            invalid += 1
            assert alert["status"] == "invalid" and alert["valid"] is False
            assert alert["invalid_reason"]
            assert wf["assessment"]["status"] == "invalid"
            assert wf["judgment"]["status"] == "invalid"
            assert wf["judgment"]["j01"]["report"]["status"] == "invalid"
    assert active == 21 and invalid == 1

    # 基线无风险不存在卡片；只有失效历史件可以带“告警失效”标记。
    assert risk.get_workflow("ENT0003")["alert"] is None
    assert risk.get_workflow("ENT0046")["alert"] is None
    assert risk.get_workflow("ENT0034")["alert"]["status"] == "invalid"
    assert risk.get_workflow("ENT0034")["alert"]["version"] == 2


def test_assessment_covers_s01_to_s04_and_syncs_version(isolated_risk):
    high = risk.get_workflow("ENT0001")["assessment"]
    assert high["s01"]["kind"] == "corroborated" and high["s01"]["label"] == "印证"
    assert high["s03"]["level"] == "高"
    steps = [s["text"] for s in high["s02"]["steps"]]
    assert len(steps) == 6
    assert steps[1] == "技术持有人缺位" and steps[-1] == "授信还款能力潜在波动"
    assert steps[2].startswith("技术") and "可持续性下降" in steps[2]
    assert "产能与迭代不确定性上升" in steps[3]
    assert high["s02"]["breakpoint"]["status"] == "none"
    for key in ("pre_loan", "during_loan", "post_loan"):
        assert high["s04"][key]["text"]

    conflict = risk.get_workflow("ENT0008")["assessment"]
    assert conflict["s01"]["kind"] == "conflict" and conflict["s01"]["label"] == "冲突"
    assert conflict["s02"]["breakpoint"]["status"] == "pending"
    assert conflict["s03"]["level"] == "待核实"

    single = risk.get_workflow("ENT0005")["assessment"]
    assert single["s01"]["kind"] == "single_source"
    assert single["s03"]["level"] == "中"

    weak = risk.get_workflow("ENT0002")["assessment"]
    assert weak["s01"]["kind"] == "single_weak"
    assert weak["s03"]["level"] == "待核实"
    assert weak["s02"]["breakpoint"]["status"] == "pending"

    invalid = risk.get_workflow("ENT0034")["assessment"]
    assert invalid["status"] == "invalid" and invalid["valid"] is False
    assert "前提4" in invalid["invalid_reason"]
    assert invalid["version"] == 2


def test_judgment_has_nine_chapters_and_traceability(isolated_risk):
    wf = risk.get_workflow("ENT0001")
    judgment = wf["judgment"]
    j01, j02 = judgment["j01"], judgment["j02"]
    assert j01["chapter_count"] == 9 and len(j01["chapters"]) == 9
    assert [c["title"] for c in j01["chapters"]] == [
        "报告头", "一、风险结论摘要", "二、事实汇总", "三、风险边界前提校验", "四、风险判定结果",
        "五、标准化风险传导链路", "六、风险潜在影响说明", "七、银行参考处置建议", "八、免责与使用边界",
    ]
    assert j01["report_url"] == "/risk/enterprises/ENT0001/report"
    assert j02["trace_id"].startswith("TRC-ENT0001-V1-")
    assert j02["version"] == 1 and len(j02["digest"]) >= 16
    report = j01["report"]
    assert report["status"] == "active"
    assert report["abstract"]["summary"] == wf["alert"]["one_line_conclusion"]
    assert len(report["premises"]) == 4
    assert len(report["chain"]["steps"]) == 6
    assert len(report["facts"]["open"]) + len(report["facts"]["closed"]) >= 4
    assert len(report["disclaimers"]) == 2

    invalid = risk.get_workflow("ENT0034")["judgment"]
    assert invalid["status"] == "invalid" and invalid["j02"]["status"] == "invalid"
    assert invalid["j02"]["trace_id"].startswith("TRC-ENT0034-V2-")
    assert invalid["j01"]["report"]["status"] == "invalid"
    assert invalid["j01"]["report"]["title"] == "科创企业关键技术人员异动风险监测 · 研判报告"  # 标题固定，失效通过状态与标记表达


def test_refresh_unchanged_does_not_regenerate(isolated_risk):
    before = risk.get_workflow("ENT0001")
    versions_before = risk.get_versions("ENT0001")
    summary = risk.refresh_all("scheduled", "测试")
    after = risk.get_workflow("ENT0001")
    assert summary["alerts_generated"] == 0
    assert summary["alerts_version_updated"] == 0
    assert summary["alerts_invalidated"] == 0
    assert summary["predictions_updated"] == 0 and summary["warnings_updated"] == 0
    assert summary["assessments_updated"] == 0 and summary["judgments_updated"] == 0
    assert "未变" in summary["message"] and "不重新生成" in summary["message"]
    assert after["alert_version"] == before["alert_version"] == 1
    assert after["alert"] == before["alert"]
    assert after["assessment"] == before["assessment"]
    assert after["judgment"] == before["judgment"]
    assert len(risk.get_versions("ENT0001")) == len(versions_before) == 1


def test_weak_feedback_updates_prediction_warning_not_alert_version(isolated_risk):
    wf = risk.get_workflow("ENT0001")
    alert_before = dict(wf["alert"])
    assessment_before = wf["assessment"]
    judge_before = wf["judgment"]
    task_id = _task_id(wf, status="已回流")

    result = risk.submit_feedback(task_id, "weak_signal", actor="陈静", persona="customer_manager")
    summary = result["summary"]
    assert summary["predictions_updated"] >= 1
    assert summary["warnings_updated"] >= 1
    assert summary["alerts_version_updated"] == 0 and summary["alerts_invalidated"] == 0
    assert "告警版本未变，未重新生成" in summary["message"]
    assert "结论已更新，请复核" not in summary["message"]

    after = risk.get_workflow("ENT0001")
    # 预测与预警均已重算，弱信号内容发生变化（即使某数值恰好不变，更新时间/任务也应更新）。
    assert after["warning_revision"] == wf["warning_revision"] + 1
    assert any(item["event_type"] == "走访发现的外部求职线索" for item in after["warnings"]["w01"])
    assert any(task.get("overlay_kind") == "signal" for task in after["warnings"]["w02"])
    assert after["facts"]["total"] == wf["facts"]["total"] + 1
    # 低可信弱信号不改变判定证据，告警固定字段、版本、生成时间、评估、判定全部保持不变。
    assert after["alert_version"] == 1
    assert after["alert"]["generated_at"] == alert_before["generated_at"]
    assert after["alert"]["content_hash"] == alert_before["content_hash"]
    assert after["alert"]["risk_level"] == alert_before["risk_level"]
    assert after["assessment"] == assessment_before
    assert after["judgment"] == judge_before
    assert after["needs_review"] is False
    assert len(risk.get_versions("ENT0001")) == 1


def test_high_feedback_bumps_version_and_prompts_review(isolated_risk):
    wf = risk.get_workflow("ENT0001")
    old_trace = wf["judgment"]["j02"]["trace_id"]
    task_id = _task_id(wf)

    result = risk.submit_feedback(task_id, "high_signal", actor="陈静", persona="customer_manager")
    assert result["summary"]["alerts_version_updated"] == 1
    assert result["summary"]["assessments_updated"] == 1 and result["summary"]["judgments_updated"] == 1
    assert "结论已更新，请复核" in result["message"]
    after = risk.get_workflow("ENT0001")
    assert after["alert_status"] == "active"
    assert after["alert_version"] == 2 and after["alert"]["version"] == 2
    assert after["alert"]["alert_id"] == wf["alert"]["alert_id"]
    assert after["needs_review"] is True and after["alert"]["needs_review"] is True
    assert after["assessment"]["version"] == 2 and after["judgment"]["version"] == 2
    assert after["assessment"]["needs_review"] is True and after["judgment"]["needs_review"] is True
    assert after["judgment"]["j02"]["trace_id"] != old_trace
    assert after["judgment"]["j02"]["trace_id"].startswith("TRC-ENT0001-V2-")
    # 新增事实进入事实底稿和交叉核验（高可信来源增加）。
    assert after["facts"]["total"] == wf["facts"]["total"] + 1
    assert after["assessment"]["s01"]["kind"] == "corroborated"
    assert "银行核查回流（书面凭证）" in after["assessment"]["s01"]["summary"]
    versions = risk.get_versions("ENT0001")
    assert [v["version"] for v in versions] == [2, 1]
    assert all(v["status"] == "active" for v in versions)

    # 版本未再变化时重复刷新，不得再次升级或清除待复核提示。
    summary = risk.refresh_all("scheduled", "测试")
    again = risk.get_workflow("ENT0001")
    assert summary["alerts_version_updated"] == 0
    assert again["alert_version"] == 2 and again["alert"] == after["alert"]
    assert again["needs_review"] is True
    assert again["judgment"]["j02"]["trace_id"] == after["judgment"]["j02"]["trace_id"]
    assert len(risk.get_versions("ENT0001")) == 2


def test_backup_confirmation_invalidates_alert_assessment_and_report(isolated_risk):
    wf = risk.get_workflow("ENT0001")
    task_id = _task_id(wf)
    result = risk.submit_feedback(
        task_id,
        "backup_confirmed",
        actor="陈静",
        persona="customer_manager",
        fact_description="客户经理现场核实：备用人员已到岗并完成授权交接，可覆盖核心技术。",
    )
    assert result["summary"]["alerts_invalidated"] == 1
    assert "告警已失效" in result["message"] or "告警失效" in result["message"]
    assert "请复核" in result["message"]
    after = risk.get_workflow("ENT0001")
    assert after["current_grade"] == "无"
    assert after["alert_status"] == "invalid"
    assert after["alert"]["status"] == "invalid" and after["alert"]["valid"] is False
    assert after["alert"]["version"] == 2 and after["alert_version"] == 2
    assert "告警失效" not in after["alert"]["one_line_conclusion"]  # 卡片保留原结论，只叠加失效状态
    assert "前提4" in after["alert"]["invalid_reason"] and "技术持有人缺位" in after["alert"]["invalid_reason"]
    assert after["needs_review"] is True
    assert after["assessment"]["status"] == "invalid" and after["assessment"]["valid"] is False
    assert "前提4" in after["assessment"]["invalid_reason"]
    assert after["judgment"]["status"] == "invalid" and after["judgment"]["valid"] is False
    report = after["judgment"]["j01"]["report"]
    assert report["status"] == "invalid" and report["valid"] is False
    assert report["invalid_reason"] == after["judgment"]["invalid_reason"]
    assert "前提4" in report["invalid_reason"]
    assert after["judgment"]["j02"]["status"] == "invalid"
    assert after["judgment"]["j02"]["trace_id"].startswith("TRC-ENT0001-V2-")
    statuses = {n["key"]: n["status"] for n in after["timeline"]}
    assert statuses["discover"] == "已完成" and statuses["predict"] == "已完成"
    assert statuses["alert"] == "已失效" and statuses["assess"] == "已失效" and statuses["judge"] == "已失效"
    # 新回流事实进入事实底稿，预测 P03 反映缺口关闭。
    assert any("备用人员已到岗" in item["description"] for item in after["facts"]["groups"][1]["items"])
    p03 = next(item for item in after["prediction"]["items"] if item["code"] == "P03")
    assert "缺口关闭" in p03["label"]
    versions = risk.get_versions("ENT0001")
    assert [v["version"] for v in versions] == [2, 1]
    assert versions[0]["status"] == "invalid" and versions[1]["status"] == "active"

    # 失效状态稳定；刷新不重复升级，不重新生成无风险告警卡。
    summary = risk.refresh_all("scheduled", "测试")
    stable = risk.get_workflow("ENT0001")
    assert summary["alerts_invalidated"] == 0 and summary["alerts_version_updated"] == 0
    assert stable["alert_version"] == 2 and stable["alert"] == after["alert"]
    assert stable["assessment"] == after["assessment"] and stable["judgment"] == after["judgment"]
    assert len(risk.get_versions("ENT0001")) == 2


def test_invalid_seed_and_updated_seed_are_consistent(isolated_risk):
    invalid = risk.get_workflow("ENT0034")
    assert invalid["alert_status"] == "invalid" and invalid["alert_version"] == 2
    assert invalid["baseline_grade"] == "高" and invalid["current_grade"] == "无"
    assert invalid["needs_review"] is True
    assert [v["version"] for v in risk.get_versions("ENT0034")] == [2, 1]
    assert risk.get_versions("ENT0034")[1]["status"] == "active"

    updated = risk.get_workflow("ENT0004")
    assert updated["alert_status"] == "active" and updated["alert_version"] == 2
    assert updated["needs_review"] is True
    assert updated["assessment"]["status"] == "active" and updated["assessment"]["version"] == 2
    assert updated["judgment"]["j02"]["trace_id"].startswith("TRC-ENT0004-V2-")
    assert [v["status"] for v in risk.get_versions("ENT0004")] == ["active", "active"]
    assert any("个税代扣代缴记录显示" in item["description"] for item in updated["facts"]["groups"][2]["items"])
    assert "税务 / 个税" in updated["alert"]["source_tags"]


def test_acknowledge_clears_review_without_changing_version(isolated_risk):
    before = risk.get_workflow("ENT0004")
    assert before["needs_review"] is True
    result = risk.acknowledge("ENT0004", actor="周岩", persona="risk_reviewer")
    assert result["needs_review"] is False
    after = risk.get_workflow("ENT0004")
    assert after["needs_review"] is False
    assert after["alert"]["needs_review"] is False
    assert after["assessment"]["needs_review"] is False and after["judgment"]["needs_review"] is False
    assert after["alert_version"] == before["alert_version"] == 2
    assert after["judgment"]["j02"]["trace_id"] == before["judgment"]["j02"]["trace_id"]
    assert after["alert"]["content_hash"] == before["alert"]["content_hash"]
    # 已复核后再次刷新（内容未变）不应把提示重新点亮。
    risk.refresh_all("scheduled", "测试")
    stable = risk.get_workflow("ENT0004")
    assert stable["needs_review"] is False and stable["alert_version"] == 2
    with pytest.raises(PermissionError):
        risk.acknowledge("ENT0004", actor="陈静", persona="customer_manager")


def test_failed_feedback_is_rejected(isolated_risk):
    with pytest.raises(risk.RiskError):
        risk.submit_feedback("VER-NOT-EXIST", "weak_signal", actor="测试", persona="management")
    with pytest.raises(risk.RiskError):
        risk.submit_feedback("VER-EVT0006", "bump_risk", actor="测试", persona="management")
    with pytest.raises(PermissionError):
        risk.submit_feedback("VER-EVT0006", "weak_signal", actor="周岩", persona="risk_reviewer")


# ---------------------------------------------------------------------------
# HTTP / 页面渲染
# ---------------------------------------------------------------------------


def _login(client, username: str, password: str) -> None:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text


def test_home_renders_all_stages_for_default_admin():
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 200
        html = response.text
        for text in (
            "发现", "预测", "预警", "告警", "评估", "判定",
            "发现 <i>→</i> 预测 <i>→</i> 预警 <i>→</i> 告警 <i>→</i> 评估 <i>→</i> 判定",
            "P01", "P02", "P03", "P04", "预测结论", "非风险等级",
            "W01", "W02", "待人工核实", "关注", "提示", "回流事实",
            "S01", "S02", "S03", "S04", "印证", "冲突", "单一弱信号", "技术持有人缺位",
            "授信还款能力潜在波动", "贷前", "贷中", "贷后", "潜在影响",
            "J01", "J02", "完整研判报告入口", "9 章", "追溯标识",
            "D01", "D02", "D03", "D04", "可信",
            "告警失效", "结论已更新，请复核", "ALM-20261216-034", "version 2",
            "有效告警",
        ):
            assert text in html, text
        # 告警卡片八字段齐全、风险等级仅高/中，无风险企业不出现卡片。
        for label in ("告警ID", "企业名称", "企业ID", "风险等级", "一句话结论", "事实来源标签", "生成时间", "详情入口"):
            assert label in html
        assert "ALM-20261216-003" not in html  # 企业C无风险不出卡片
        assert "ALM-20261216-046" not in html
        assert html.count('data-stage="alert"') == 0  # 告警卡片本身用 rk-alert-card，不混用 stage data
        assert html.count("rk-alert-card rk-alert-card--") == 4
        # 无风险企业的详情仍可打开，但告警/评估/判定为未开始。
        safe = client.get("/risk/enterprises/ENT0046")
        assert safe.status_code == 200
        assert "未生成告警卡片" in safe.text
        assert 'data-node="alert" data-status="未开始"' in safe.text
        assert 'data-node="assess" data-status="未开始"' in safe.text
        assert 'data-node="judge" data-status="未开始"' in safe.text


def test_detail_timeline_and_report_pages_render():
    with TestClient(app) as client:
        detail = client.get("/risk/enterprises/ENT0034")
        assert detail.status_code == 200
        html = detail.text
        for label in ("已完成", "待核实", "已完成", "已失效", "告警失效", "同步标失效"):
            assert label in html, label
        assert "风险成熟度时间轴" in html
        assert html.count("已失效") >= 6
        for key in ("discover", "predict", "warn", "alert", "assess", "judge"):
            assert f'data-node="{key}"' in html
        assert 'data-node="alert" data-status="已失效"' in html
        assert 'data-node="assess" data-status="已失效"' in html
        assert 'data-node="judge" data-status="已失效"' in html
        # 时间轴六节点顺序固定。
        positions = [html.index(f'data-node="{key}"') for key in ("discover", "predict", "warn", "alert", "assess", "judge")]
        assert positions == sorted(positions)

        updated = client.get("/risk/enterprises/ENT0004")
        assert updated.status_code == 200
        assert "结论已更新，请复核" in updated.text
        assert 'data-node="alert" data-status="已完成"' in updated.text
        assert "v2" in updated.text and "确认已复核" in updated.text
        assert "TRC-ENT0004-V2-" in updated.text

        report = client.get("/risk/enterprises/ENT0001/report")
        assert report.status_code == 200
        rhtml = report.text
        for chapter in (
            "报告头", "一、风险结论摘要", "二、事实汇总", "三、风险边界前提校验", "四、风险判定结果",
            "五、标准化风险传导链路", "六、风险潜在影响说明", "七、银行参考处置建议", "八、免责与使用边界",
        ):
            assert chapter in rhtml, chapter
        assert rhtml.count('class="rk-report-part"') == 8 and "rk-report-cover" in rhtml
        assert "9 章" in rhtml and "TRC-ENT0001-V1-" in rhtml
        assert "报告编号" in rhtml and "核心技术人员张明远" in rhtml
        # 失效报告同步标记。
        invalid_report = client.get("/risk/enterprises/ENT0034/report")
        assert invalid_report.status_code == 200
        assert "本报告已失效" in invalid_report.text and "告警失效" in invalid_report.text
        assert "TRC-ENT0034-V2-" in invalid_report.text
        # 未生成告警的企业没有报告页。
        assert client.get("/risk/enterprises/ENT0046/report").status_code == 404


@pytest.mark.parametrize("enterprise_id", ["ENT0004", "ENT0034", "ENT0046"])
def test_detail_stage_sections_stay_inside_the_risk_app_container(enterprise_id):
    """详情页的告警/评估/判定阶段不能被错位的闭合标签甩到 .rk-app 外面（否则会滑到侧栏下方）。"""
    with TestClient(app) as client:
        html = client.get(f"/risk/enterprises/{enterprise_id}").text
    checker = _MarkupChecker()
    checker.feed(html)
    checker.close()
    assert checker.mismatches == []
    assert checker.stack == []
    for ident in ("discover", "predict", "warn", "alert", "assess", "judgment", "versions"):
        ancestors = checker.ancestors.get(ident, [])
        assert any(
            "rk-app" in (attrs.get("class") or "").split() for _, attrs in ancestors
        ), (enterprise_id, ident, [tag for tag, _ in ancestors[-4:]])
        assert any(tag == "main" for tag, _ in ancestors), (enterprise_id, ident)


def test_role_logins_show_different_homepages_and_scopes():
    with TestClient(app) as cm:
        _login(cm, "chenjing", "Risk@2026")
        c_html = cm.get("/").text
        c_risk = c_html.split("data-risk-app", 1)[1].split("rk-platform-divider", 1)[0]
        assert "客户经理视角" in c_risk and "把线索核实在一线" in c_risk
        assert "企业A科技有限公司" not in c_risk  # 高风险企业不在客户经理贷前范围
        assert "中风险" in c_risk
        assert "高风险 · v1" not in c_risk
        assert cm.get("/risk/enterprises/ENT0001").status_code == 403
        assert cm.get("/risk/enterprises/ENT0001/report").status_code == 403
        assert cm.get("/risk/enterprises/ENT0002").status_code == 200
        assert cm.get("/risk/enterprises/ENT0005").status_code == 200
        home_api = cm.get("/api/risk/home").json()
        assert home_api["role"] == "customer_manager"
        # 客户经理不能登记“复核”，但可以登记 W02 回流。
        assert cm.post("/api/risk/alerts/ENT0002/ack").status_code == 403

    with TestClient(app) as rv:
        _login(rv, "zhouyan", "Risk@2026")
        r_html = rv.get("/").text
        r_risk = r_html.split("data-risk-app", 1)[1].split("rk-platform-divider", 1)[0]
        assert "风控审查人员视角" in r_risk and "看清每一个结论是否成立" in r_risk
        assert "企业A科技有限公司" in r_risk and "结论已更新，请复核" in r_risk
        assert "企业B智能科技有限公司" not in r_risk
        assert rv.get("/risk/enterprises/ENT0002").status_code == 403
        assert rv.get("/risk/enterprises/ENT0001").status_code == 200
        assert rv.get("/risk/enterprises/ENT0008").status_code == 200
        api = rv.get("/api/risk/home").json()
        assert api["role"] == "risk_reviewer"
        assert api["counts"]["visible"] == 15
        # 风控只读，不登记核查回流；但可以确认复核。
        assert rv.post("/api/risk/tasks/VER-EVT0006/feedback", json={"outcome": "weak_signal"}).status_code == 403

    with TestClient(app) as admin:
        api = admin.get("/api/risk/home").json()
        assert api["role"] == "management" and api["counts"]["visible"] == 50
        status = admin.get("/api/risk/status").json()
        assert status["role"] == "management" and status["pending_review_count"] >= 2


def test_unauthenticated_risk_api_is_blocked():
    with TestClient(app) as client:
        # AuthenticatedTestClient 自动登录；退出后验证匿名拦截。
        client.post("/api/auth/logout")
        response = client.get("/api/risk/home")
        assert response.status_code == 401
        page = client.get("/risk/enterprises/ENT0001", follow_redirects=False)
        assert page.status_code == 302 and page.headers["location"].startswith("/login")


def test_list_page_renders_for_scoped_roles():
    with TestClient(app) as admin:
        page = admin.get("/risk/enterprises")
        assert page.status_code == 200
        assert "风险监测企业清单" in page.text and "企业清单" in page.text
        for eid in ("ENT0001", "ENT0002", "ENT0003", "ENT0034"):
            assert eid in page.text
        assert "告警失效" in page.text and "结论已更新，请复核" in page.text
        # 无风险企业不显示告警卡片字段值，只显示未生成告警。
        assert "ALM-20261216-003" not in page.text
        stage_page = admin.get("/risk/enterprises?stage=judge")
        assert stage_page.status_code == 200
        assert "ENT0001" in stage_page.text and "ENT0046" not in stage_page.text
        assert "当前筛选 22 家" in stage_page.text
