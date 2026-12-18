"""银行科技金融场景：数据、规则、反向推理、报告与页面。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from app import db
from app.main import app
from app.services import agent as agent_service
from app.services import bank, mapping, offline
from tests.helpers import AuthenticatedTestClient as TestClient


def test_bank_data_model_is_seeded():
    overview = bank.data_overview()
    assert overview["cases"] == 50
    assert overview["grades_expected"] == {"高": 12, "中": 10, "无": 28}
    assert overview["mappings"] >= 8
    assert overview["rules"] >= 14
    assert overview["ontology_version"] == "v1.1.0"
    assert "bank-scitech-finance-v1.1.0.ttl" in overview["ontology_file"]
    assert overview["rows_by_table"]["enterprises"] == 50
    assert overview["rows_by_table"]["core_products"] == 100
    assert overview["rows_by_table"]["personnel_events"] >= 200
    assert overview["rows_by_table"]["time_points"] >= 300
    assert db.get_ontology("bank-scitech-finance")["status"] == "ready"
    assert {rule["code"] for rule in db.list_rules("bank-scitech-finance")} >= {
        "BK_HIGH_RISK",
        "BK_MEDIUM_RISK",
        "BK_NO_RISK",
        "BK_BACKUP_BREAK",
        "BK_PREMISE_FAIL",
    }


def test_bank_multi_database_isolation():
    demo_tables = {item["name"] for item in mapping.list_tables()}
    bank_tables = {item["name"] for item in mapping.list_tables("bank_scitech")}
    assert "equipment" in demo_tables
    assert "enterprises" not in demo_tables
    assert "equipment" not in bank_tables
    assert {"enterprises", "core_products", "personnel_events"}.issubset(bank_tables)
    result = mapping.run_sql(
        "SELECT COUNT(*) AS n FROM personnel_events WHERE is_signal = 1",
        database="bank_scitech",
    )
    assert result["rows"][0]["n"] > 100
    all_tables = {item["name"] for item in mapping.list_all_tables()}
    assert {"equipment", "enterprises"} <= all_tables


def test_bank_rules_and_reverse_validation():
    verification = bank.verify_ontology_model()
    assert verification["cases"] == 50
    assert verification["ontology_version"]["active_version"] == "v1.1.0"
    assert verification["ontology_version"]["ok"] is True
    assert verification["expected_vs_rule"]["matched"] == 50
    assert verification["expected_vs_rule"]["accuracy"] == 1.0
    assert verification["expected_vs_rule"]["mismatches"] == []
    assert verification["reverse_reasoning"]["complete"] == 50
    assert verification["reverse_reasoning"]["path_incomplete_for_risk_cases"] == []
    assert verification["critical_ontology_links"]["coverage"] == 1.0
    assert verification["domain_range"]["violation_count"] == 0
    assert verification["counterfactual"]["backup_override_all_high_cases_become_no_risk"]
    assert verification["counterfactual"]["weak_only_all_high_cases_become_medium"]
    rules = {item["code"]: item for item in verification["rule_evaluation"]["rules_meta"]}
    assert rules["BK_HIGH_RISK"]["hits"] == 12
    assert rules["BK_MEDIUM_RISK"]["hits"] == 10
    assert rules["BK_BACKUP_BREAK"]["hits"] == 5


def test_bank_report_matches_business_template():
    report = bank.build_report("ENT0001")
    assert report["grade"] == "高"
    assert report["report_no"].startswith("ALM-")
    assert report["alert_card"] is not None
    assert len(report["alert_card"]) == 8
    assert len(report["alert_card"]["one_line"]) <= 80
    assert len(report["premises"]) == 4
    assert len(report["decision"]["triggers"]) == 4
    assert len(report["chain"]["steps"]) == 6
    assert len(report["disclaimer"]) == 2
    assert report["facts"]["open"] and report["facts"]["closed"]
    assert report["grade"] == report["decision"]["grade"]
    assert "核心技术人员" in report["summary"]
    markdown = bank.report_markdown(report)
    for title in [
        "一、风险结论摘要",
        "二、事实汇总",
        "三、风险边界前提校验",
        "四、风险判定结果",
        "五、标准化风险传导链路",
        "六、风险潜在影响说明",
        "七、银行参考处置建议",
        "八、免责与使用边界",
    ]:
        assert title in markdown
    assert "本结果为情报辅助研判" in markdown


def test_bank_reverse_explanation_and_counterfactual():
    reverse = bank.reverse_explain("CASE-0001")
    assert reverse["rule"]["code"] == "BK_HIGH_RISK"
    assert reverse["all_conditions_satisfied"] is True
    assert reverse["ontology_path"]["complete"] is True
    assert reverse["ontology_path"]["verified_edges"] == reverse["ontology_path"]["total_edges"]
    assert reverse["what_if"]["backup_confirmed"]["baseline"] == "高"
    assert reverse["what_if"]["backup_confirmed"]["after"] == "无"
    assert reverse["what_if"]["weak_only"]["after"] == "中"
    assert reverse["open_facts"] and reverse["closed_facts"]


def test_bank_api_and_pages():
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        chat_page = client.get("/chat/bank-scitech-demo")
        assert chat_page.status_code == 200
        assert "生成A企业的研判报告" in chat_page.text
        assert client.get("/reports").status_code == 404
        assert client.get("/reports/CASE-0001").status_code == 404
        overview = client.get("/api/bank/overview").json()
        assert overview["cases"] == 50
        cases = client.get("/api/bank/cases").json()
        assert cases["total"] == 50
        assert cases["items"][0]["grade"] == "高"
        reverse = client.get("/api/bank/cases/CASE-0001/reverse").json()
        assert reverse["ontology_path"]["complete"] is True
        markdown = client.get("/api/bank/reports/CASE-0001?format=md").text
        assert "研判报告" in markdown
        pdf_response = client.get("/api/bank/reports/CASE-0001?format=pdf&download=true")
        assert pdf_response.status_code == 200
        assert pdf_response.headers["content-type"] == "application/pdf"
        assert pdf_response.content.startswith(b"%PDF")
        assert "filename*=UTF-8''" in pdf_response.headers["content-disposition"]
        report = client.get("/api/bank/reports/CASE-0001?format=json").json()
        assert report["alert_card"]["risk_grade"] == "高"
        data_page = client.get("/data?database=bank_scitech&table=enterprises")
        assert data_page.status_code == 200
        assert "enterprises" in data_page.text
        mappings_page = client.get("/mappings")
        assert mappings_page.status_code == 200
        assert "map-bank-enterprises" in mappings_page.text


def test_bank_report_is_generated_inside_agent_chat(monkeypatch):
    report = bank.report_for_question("生成A企业的研判报告")
    assert report is not None
    assert report["enterprise_id"] == "ENT0001"
    template = bank.report_markdown(report)
    marker = "【本轮由模型实际撰写-MARKER】"
    generated = template + "\n\n" + marker
    seen: dict[str, object] = {}

    class FakeState:
        def model_dump_json(self):
            return "{}"

    class FakeAgent:
        state = FakeState()

        async def reply_stream(self, user_msg, yield_final_msg=True):
            seen["user_text"] = user_msg.get_text_content() or ""
            yield SimpleNamespace(
                type="TOOL_CALL_START",
                tool_call_id="call-1",
                tool_call_name="bank_report_evidence",
            )
            yield SimpleNamespace(
                type="TOOL_CALL_DELTA",
                tool_call_id="call-1",
                delta='{"case": "CASE-0001"}',
            )
            yield SimpleNamespace(type="TOOL_CALL_END", tool_call_id="call-1")
            yield SimpleNamespace(
                type="TOOL_RESULT_START",
                tool_call_id="call-1",
                tool_call_name="bank_report_evidence",
            )
            yield SimpleNamespace(
                type="TOOL_RESULT_TEXT_DELTA",
                tool_call_id="call-1",
                delta="# 结构化证据",
            )
            yield SimpleNamespace(
                type="TOOL_RESULT_END", tool_call_id="call-1", state="success"
            )
            yield SimpleNamespace(
                type="THINKING_BLOCK_DELTA",
                delta="先读取结构化证据，再复核规则与传导链路。",
            )
            yield SimpleNamespace(type="TEXT_BLOCK_DELTA", delta=generated)
            yield SimpleNamespace(
                type="MODEL_CALL_END", input_tokens=321, output_tokens=654
            )
            yield SimpleNamespace(type="REPLY_END", finished_reason="stop", error="")

    calls = []

    def fake_create_agent(
        session, model, analysis_mode, context_mode, report_request=None
    ):
        calls.append(
            {
                "session": session,
                "analysis_mode": analysis_mode,
                "context_mode": context_mode,
                "report_request": report_request,
            }
        )
        return FakeAgent()

    monkeypatch.setattr(agent_service.llm, "build_model", lambda: object())
    monkeypatch.setattr(agent_service, "create_agent", fake_create_agent)
    with TestClient(app) as client:
        created = client.post(
            "/api/chat/sessions",
            json={
                "title": "对话内研判报告测试",
                "ontology_ids": ["bank-scitech-finance"],
                "analysis_mode": "reasoning",
            },
        )
        assert created.status_code == 200
        session_id = created.json()["id"]
        try:
            with client.stream(
                "POST",
                f"/api/chat/sessions/{session_id}/stream",
                json={"message": "生成A企业的研判报告"},
            ) as response:
                assert response.status_code == 200
                events = [
                    json.loads(line[6:])
                    for line in response.iter_lines()
                    if line and line.startswith("data: ")
                ]
            report_events = [item for item in events if item.get("type") == "report"]
            assert report_events
            meta = report_events[0]["report"]
            assert calls and calls[0]["report_request"]["case_id"] == "CASE-0001"
            assert "本轮任务：生成研判报告" in seen["user_text"]
            assert meta["generated_by"] == "llm"
            assert meta["report_id"].startswith("rpt-")
            assert meta["usage"]["input_tokens"] == 321
            assert meta["usage"]["output_tokens"] == 654
            assert meta["sections_missing"] == []
            assert meta["case_id"] == "CASE-0001"
            assert meta["enterprise_name"] == "企业A科技有限公司"
            assert meta["downloads"]["markdown"].endswith("format=md&download=true")
            assert meta["downloads"]["markdown"].startswith("/api/chat/reports/")
            assert meta["downloads"]["pdf"].endswith("format=pdf&download=true")
            assert meta["downloads"]["pdf"].startswith("/api/chat/reports/")
            text = "".join(
                item.get("delta", "") for item in events if item.get("type") == "text"
            )
            assert "一、风险结论摘要" in text
            assert "八、免责与使用边界" in text
            assert marker in text
            assert any(item.get("type") == "tool_call" for item in events)
            assert any(item.get("type") == "thinking" for item in events)
            # 下载内容必须来自本轮模型实际生成的正文，而不是模板重新拼装。
            markdown = client.get(meta["downloads"]["markdown"]).text
            assert marker in markdown
            pdf_response = client.get(meta["downloads"]["pdf"])
            assert pdf_response.status_code == 200
            assert pdf_response.headers["content-type"] == "application/pdf"
            assert pdf_response.content.startswith(b"%PDF")
            assert "filename*=UTF-8''" in pdf_response.headers["content-disposition"]
            payload = client.get(meta["downloads"]["json"]).json()
            assert payload["generated_by"] == "llm"
            assert marker in payload["markdown"]
            session = client.get(f"/api/chat/sessions/{session_id}").json()
            assistants = [item for item in session["messages"] if item["role"] == "assistant"]
            assert assistants[-1]["meta"]["report"]["case_id"] == "CASE-0001"
            assert assistants[-1]["meta"]["report"]["generated_by"] == "llm"
            assert len(assistants[-1]["meta"]["trace"]) == 1
            assert "先读取结构化证据" in assistants[-1]["meta"]["reasoning"]
            assert assistants[-1]["meta"]["usage"]["calls"] == 1
            assert "科创企业关键技术人员异动风险监测" in assistants[-1]["content"]
        finally:
            client.delete(f"/api/chat/sessions/{session_id}")


def test_bank_report_offline_fallback_is_labeled_and_downloadable(monkeypatch):
    monkeypatch.setattr(agent_service.llm, "build_model", lambda: None)
    with TestClient(app) as client:
        created = client.post(
            "/api/chat/sessions",
            json={
                "title": "离线报告兜底测试",
                "ontology_ids": ["bank-scitech-finance"],
                "analysis_mode": "reasoning",
            },
        )
        session_id = created.json()["id"]
        try:
            with client.stream(
                "POST",
                f"/api/chat/sessions/{session_id}/stream",
                json={"message": "生成A企业的研判报告"},
            ) as response:
                events = [
                    json.loads(line[6:])
                    for line in response.iter_lines()
                    if line and line.startswith("data: ")
                ]
            report_events = [item for item in events if item.get("type") == "report"]
            assert report_events
            meta = report_events[0]["report"]
            assert meta["generated_by"] == "offline"
            assert meta["downloads"]["markdown"].startswith("/api/chat/reports/")
            text = "".join(
                item.get("delta", "") for item in events if item.get("type") == "text"
            )
            assert "八、免责与使用边界" in text
            markdown = client.get(meta["downloads"]["markdown"]).text
            assert "本结果为情报辅助研判" in markdown
            pdf_response = client.get(meta["downloads"]["pdf"])
            assert pdf_response.status_code == 200
            assert pdf_response.content.startswith(b"%PDF")
            session = client.get(f"/api/chat/sessions/{session_id}").json()
            assistants = [item for item in session["messages"] if item["role"] == "assistant"]
            assert assistants[-1]["meta"]["mode"] == "offline"
            assert assistants[-1]["meta"]["report"]["generated_by"] == "offline"
        finally:
            client.delete(f"/api/chat/sessions/{session_id}")


def test_bank_offline_question_answer():
    answer = offline.offline_answer(
        "哪些企业当前命中了高风险规则？请给出企业名单和判定依据。",
        {"hits": [], "text": ""},
        ["bank-scitech-finance"],
    )
    assert answer["mode"] == "offline"
    assert "高风险企业名单（12 家）" in answer["text"]
    assert "企业A科技有限公司" in answer["text"]
    reverse = offline.offline_answer(
        "反向校验本体的建模可靠性：把规则结论反推回本体关系与数据事实，准确率如何？",
        {"hits": [], "text": ""},
        ["bank-scitech-finance"],
    )
    assert "50/50" in reverse["text"]
    what_if = offline.offline_answer(
        "如果企业A科技有限公司已经备案了可落地的备用人员，结论会如何变化？",
        {"hits": [], "text": ""},
        ["bank-scitech-finance"],
    )
    assert "无风险" in what_if["text"]
    report = offline.offline_answer(
        "生成企业A科技有限公司的完整研判报告。",
        {"hits": [], "text": ""},
        ["bank-scitech-finance"],
    )
    assert "研判报告" in report["text"]
    assert "八、免责与使用边界" in report["text"]
