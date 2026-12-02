"""扫描证据包端到端测试：S1/S2 双报告案卷的可核验导出、缺件保管与归档签收。

场景：同一案卷有两份扫描报告。
- S1 已送审、附件确认可读，可独立保全；
- S2 原证据在导出时因更正而撤回，导出文件仍完整交付，但缺一份可复核证据。
覆盖：组包清单、规则版本与引文位置、缺件不计完整、限制流转取回资格、
入库关联与部分保管回执、补齐后重新核验签收、HTTP 接口链路。
"""
from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient

os.environ["WORKBENCH_DB"] = "runtime/test_evidence.sqlite3"

pytestmark = pytest.mark.usefixtures("clean_evidence_db")

TEST_DB = "runtime/test_evidence.sqlite3"


@pytest.fixture()
def clean_evidence_db():
    try:
        os.remove(TEST_DB)
    except FileNotFoundError:
        pass
    import sys
    for key in list(sys.modules.keys()):
        if key.startswith("app.") or key == "app":
            del sys.modules[key]
    yield
    try:
        os.remove(TEST_DB)
    except FileNotFoundError:
        pass


S1_CLAUSE = (
    "第1条 违约责任：违约金超过合同总金额的百分之三十，实际损失难以计算。"
    "甲方有权根据业务需求随时单方解除本合同。"
)
S2_CLAUSE = (
    "第2条 知识产权：合同履行过程中的知识产权归属尚未明确约定。"
    "双方承担无限期保密义务，保密信息包括一切信息。"
)


def _build_case():
    """构造 S1/S2 双报告案卷，并登记各自附件与处置动作。"""
    from app.services.clause_scanner import ClauseScannerService
    from app.services.risk_entry import RiskEntryService
    from app.services.scan_attachment import ScanAttachmentService

    scanner = ClauseScannerService()
    s1 = scanner.scan_contract("证据包测试合同", S1_CLAUSE)
    s2 = scanner.scan_contract("证据包测试合同", S2_CLAUSE)
    s1_id, s2_id = s1["scan_id"], s2["scan_id"]

    # S1 已送审：附件发送并确认可读，可独立保全。
    attachments = ScanAttachmentService()
    a1 = attachments.register_attachment(
        scan_id=s1_id, case_code="CASE-2026-001", name="S1-原始扫描件.pdf",
        content="S1 原始证据全文：" + S1_CLAUSE,
    )
    attachments.send(a1["id"])
    attachments.confirm_readable(a1["id"])

    # S2 附件先发送，导出前因来源更正而撤回。
    a2 = attachments.register_attachment(
        scan_id=s2_id, case_code="CASE-2026-001", name="S2-原始扫描件.pdf",
        content="S2 原始证据全文：" + S2_CLAUSE,
    )
    attachments.send(a2["id"])
    attachments.withdraw(a2["id"], reason="条款更正后来源撤回原证据")

    # 让 S1 的风险与修正建议落地，回执需能逐项查回。
    risks = RiskEntryService().query_by_contract("证据包测试合同")
    s1_risks = [r for r in risks if r.get("_scan_id") == s1_id]
    assert s1_risks
    RiskEntryService().run_action(s1_risks[0]["id"], "登记风险")

    return s1_id, s2_id, a1["id"], a2["id"]


def test_package_contains_only_delivered_attachments_and_flags_missing():
    from app.services.evidence_package import EvidencePackageService

    s1_id, s2_id, a1_id, a2_id = _build_case()
    svc = EvidencePackageService()
    package, message = svc.create_package(
        case_code="CASE-2026-001", purpose="案卷交接归档",
        scan_ids=[s1_id, s2_id], contract_name="证据包测试合同",
    )
    assert package is not None
    manifest = package["_manifest"]

    # 包内只有已发送/确认可读的附件；撤回的 S2 附件不得进入。
    all_attachment_ids = [
        att["attachment_id"]
        for scan in manifest["scans"] for att in scan["attachments"]
    ]
    assert a1_id in all_attachment_ids
    assert a2_id not in all_attachment_ids

    # 缺件被显式登记，且不能被记作已有完整原文；包不得宣称完整。
    assert manifest["complete"] is False
    assert manifest["completeness"] == "缺件"
    missing_types = {item["type"] for item in manifest["missing_items"]}
    assert "证据撤回" in missing_types
    assert "可核验证据缺失" in missing_types
    assert "不得宣称完整" in manifest["custody_declaration"]
    assert package["完整性"] == "缺件"


def test_s1_verifiable_independently_and_custody_results_distinct():
    from app.services.evidence_package import EvidencePackageService

    s1_id, s2_id, _, _ = _build_case()
    svc = EvidencePackageService()
    package, _ = svc.create_package(
        case_code="CASE-2026-001", purpose="案卷交接归档", scan_ids=[s1_id, s2_id],
    )
    scans = {scan["scan_id"]: scan for scan in package["_manifest"]["scans"]}

    # S1 证据能够脱离 S2 独立核验；卷内说明两份材料各自的保管结果。
    assert scans[s1_id]["verifiable"] is True
    assert scans[s1_id]["custody_result"] == "可独立保全"
    assert scans[s2_id]["verifiable"] is False
    assert "无法独立保全" in scans[s2_id]["custody_result"]


def test_conclusions_record_input_rule_version_and_excerpt_positions():
    from app.services.evidence_package import EvidencePackageService
    from app.services.rule_engine import RULE_ENGINE_VERSION, rule_catalog_fingerprint

    s1_id, s2_id, _, _ = _build_case()
    svc = EvidencePackageService()
    package, _ = svc.create_package(
        case_code="CASE-2026-001", purpose="案卷交接归档", scan_ids=[s1_id, s2_id],
    )
    manifest = package["_manifest"]
    s1_scan = next(scan for scan in manifest["scans"] if scan["scan_id"] == s1_id)
    assert s1_scan["conclusions"], "S1 应至少有一条结论"

    for conclusion in s1_scan["conclusions"]:
        assert conclusion["rule_engine_version"] == RULE_ENGINE_VERSION
        assert conclusion["rule_catalog_fingerprint"] == rule_catalog_fingerprint()
        assert conclusion["input_checksum"] == s1_scan["source_checksum"]
        assert conclusion["excerpts"], "每条结论必须带可核对的引文位置"

    # 引文位置可回到原文逐字核对。
    first = s1_scan["conclusions"][0]
    excerpt = first["excerpts"][0]
    assert s1_scan["source_text"][excerpt["start"]:excerpt["end"]] == excerpt["excerpt"]


def test_verify_package_recomputes_fingerprints_and_positions():
    from app.services.evidence_package import EvidencePackageService

    s1_id, s2_id, _, _ = _build_case()
    svc = EvidencePackageService()
    package, _ = svc.create_package(
        case_code="CASE-2026-001", purpose="案卷交接归档", scan_ids=[s1_id, s2_id],
    )
    result = svc.verify_package(package["id"])
    assert result["ok"] is True
    assert result["complete"] is False
    assert all(check["ok"] for check in result["checks"])

    # 篡改任一附件内容即核验失败。
    manifest = svc.get_manifest(package["id"])
    manifest["scans"][0]["attachments"][0]["content"] = "被篡改的证据内容"
    tampered = svc.verify_manifest(manifest)
    assert tampered["ok"] is False
    assert any("附件指纹" in problem for problem in tampered["problems"])


def test_restricted_attachment_requires_legal_role():
    from app.services.evidence_package import EvidencePackageService
    from app.services.scan_attachment import ScanAttachmentService

    s1_id, s2_id, _, _ = _build_case()
    attachments = ScanAttachmentService()
    restricted = attachments.register_attachment(
        scan_id=s1_id, case_code="CASE-2026-001", name="S1-限制流转旁证.pdf",
        content="仅限法务取回的旁证材料", restricted=True,
    )
    attachments.send(restricted["id"])
    attachments.confirm_readable(restricted["id"])

    svc = EvidencePackageService()
    # 业务人员无资格：限制流转附件不进包，并列为缺件；下载被拒绝。
    biz_package, _ = svc.create_package(
        case_code="CASE-2026-001", purpose="案卷交接归档",
        scan_ids=[s1_id, s2_id], role="业务人员",
    )
    assert any(
        item["type"] == "流转限制" for item in biz_package["_manifest"]["missing_items"]
    )
    content, message = svc.download_package(biz_package["id"], role="业务人员")
    assert content is None
    assert "法务" in message

    # 法务有资格：限制流转附件可随包取回。
    legal_package, _ = svc.create_package(
        case_code="CASE-2026-001", purpose="案卷交接归档",
        scan_ids=[s1_id, s2_id], role="法务",
    )
    content, filename = svc.download_package(legal_package["id"], role="法务")
    assert content is not None and filename.endswith(".json")
    exported = json.loads(content)
    assert "S1-限制流转旁证.pdf" in json.dumps(exported, ensure_ascii=False)


def test_intake_with_missing_evidence_keeps_partial_receipt_and_blocks_archive():
    from app.services.archive import ArchiveService
    from app.services.evidence_package import EvidencePackageService

    s1_id, s2_id, _, _ = _build_case()
    svc = EvidencePackageService()
    package, _ = svc.create_package(
        case_code="CASE-2026-001", purpose="案卷交接归档", scan_ids=[s1_id, s2_id],
    )

    archive, missing = ArchiveService().create_entry({
        "归档分类": "合同案卷", "保存位置": "/archive/case-2026-001/", "保管期限": "10年",
    })
    assert archive is not None and not missing

    # 入库请求必须关联扫描证据包：未关联时通用入库动作被拒绝。
    blocked, block_msg = ArchiveService().run_action(archive["id"], "入库归档")
    assert blocked is None and "证据包" in block_msg

    # 立即尝试入库：S1 取得部分保管回执，S2 附件读取失败/撤回依据逐项可查。
    outcome, message = svc.intake_for_archive(
        package_id=package["id"], archive_id=archive["id"], receiver="接收法务",
    )
    assert outcome is not None
    assert "部分保管" in message
    receipt = outcome["receipt"]
    assert receipt["custody_scope"] == "部分保管"
    assert receipt["complete"] is False

    items = {item["scan_id"]: item for item in receipt["items"]}
    assert items[s1_id]["verifiable"] is True
    assert items[s1_id]["risks"], "S1 回执应能查回实际风险"
    assert items[s1_id]["replacements"], "S1 回执应能查回已办理的修正建议"
    s2_missing = " ".join(item["detail"] for item in items[s2_id]["missing_evidence"])
    assert "撤回" in s2_missing

    # 归档记录被关联但仍不能确认完整。
    stored_archive = ArchiveService().get_entry(archive["id"])
    assert stored_archive["关联证据包"] == package["证据包编号"]
    assert stored_archive["status"] != "已确认"
    retry, retry_msg = ArchiveService().run_action(archive["id"], "入库归档")
    assert retry is None and "缺件" in retry_msg


def test_supplement_evidence_then_reverify_allows_full_archive():
    from app.services.archive import ArchiveService
    from app.services.evidence_package import EvidencePackageService
    from app.services.scan_attachment import ScanAttachmentService

    s1_id, s2_id, _, _ = _build_case()
    svc = EvidencePackageService()
    package, _ = svc.create_package(
        case_code="CASE-2026-001", purpose="案卷交接归档", scan_ids=[s1_id, s2_id],
    )
    archive, _ = ArchiveService().create_entry({
        "归档分类": "合同案卷", "保存位置": "/archive/case-2026-001/", "保管期限": "10年",
    })
    svc.intake_for_archive(package_id=package["id"], archive_id=archive["id"])

    # 补齐 S2 证据：重新发送并确认可读，再重建证据包。
    attachments = ScanAttachmentService()
    replacement = attachments.register_attachment(
        scan_id=s2_id, case_code="CASE-2026-001", name="S2-更正后扫描件.pdf",
        content="S2 更正后的完整证据：" + S2_CLAUSE,
    )
    attachments.send(replacement["id"])
    attachments.confirm_readable(replacement["id"])

    rebuilt, rebuild_msg = svc.rebuild_package(package["id"])
    assert rebuilt is not None and rebuilt["完整性"] == "完整"
    assert rebuilt["_manifest"]["complete"] is True

    # 按各自回执再次核验入库，归档方可完整签收。
    outcome, message = svc.intake_for_archive(
        package_id=package["id"], archive_id=archive["id"], receiver="接收法务",
    )
    assert outcome["receipt"]["custody_scope"] == "完整保管"
    assert all(item["verifiable"] for item in outcome["receipt"]["items"])
    stored = ArchiveService().get_entry(archive["id"])
    assert stored["status"] == "已确认"

    # 历史部分保管回执与新回执都保留，可逐项查回。
    receipts = svc.list_receipts(package["id"])
    assert len(receipts) == 2
    assert receipts[0]["custody_scope"] == "部分保管"
    assert receipts[1]["custody_scope"] == "完整保管"


def test_http_routes_cover_full_handover_flow():
    from app.main import app

    s1_id, s2_id, _, a2_id = _build_case()
    client = TestClient(app)

    # 限制流转注册与撤回依据可通过接口读取。
    created = client.post("/api/evidence/attachments", json={
        "scan_id": s1_id, "case_code": "CASE-2026-001",
        "name": "S1-接口登记附件.pdf", "content": "接口登记的证据内容",
    })
    assert created.status_code == 200 and created.json()["ok"]
    new_att_id = created.json()["entry"]["id"]
    assert client.post(f"/api/evidence/attachments/{new_att_id}/send").json()["ok"]
    assert client.post(f"/api/evidence/attachments/{new_att_id}/confirm-readable").json()["ok"]
    failed = client.post(f"/api/evidence/attachments/{a2_id}/read-failed",
                         json={"reason": "接收方打开为乱码"})
    # a2 已被来源撤回，撤回结论优先，读取失败标记不得覆盖撤回记录。
    assert failed.status_code == 200 and failed.json()["ok"] is False
    assert "撤回" in failed.json()["message"]

    packaged = client.post("/api/evidence/packages", json={
        "case_code": "CASE-2026-001", "purpose": "案卷交接归档",
        "scan_ids": [s1_id, s2_id], "role": "法务",
    })
    assert packaged.status_code == 200
    package_id = packaged.json()["entry"]["id"]

    detail = client.get(f"/api/evidence/packages/{package_id}")
    assert detail.status_code == 200
    assert detail.json()["manifest"]["completeness"] == "缺件"

    download = client.get(f"/api/evidence/packages/{package_id}/download?role=法务")
    assert download.status_code == 200
    exported = download.json()

    # 接收人员上传导出文件核验。
    verify = client.post("/api/evidence/verify", json=exported)
    assert verify.status_code == 200 and verify.json()["ok"] is True

    archive = client.post("/api/archive", json={"values": {
        "归档分类": "合同案卷", "保存位置": "/archive/http-case/", "保管期限": "10年",
    }}).json()["entry"]
    link = client.post(f"/api/evidence/archives/{archive['id']}/link",
                       json={"package_id": package_id})
    assert link.status_code == 200 and link.json()["entry"]["关联证据包"]

    intake = client.post(f"/api/evidence/packages/{package_id}/intake",
                         json={"archive_id": archive["id"], "role": "法务"})
    assert intake.status_code == 200
    assert intake.json()["receipt"]["custody_scope"] == "部分保管"

    receipts = client.get(f"/api/evidence/packages/{package_id}/receipts")
    assert receipts.status_code == 200 and len(receipts.json()["receipts"]) == 1


def test_generic_routes_cannot_bypass_evidence_guards():
    from app.main import app

    _build_case()
    client = TestClient(app)

    # 通用表格登记不能绕过附件指纹与证据包清单流程。
    blocked_att = client.post("/api/scan_attachment", json={"values": {
        "附件名称": "x", "所属扫描报告": "扫描报告#1", "案卷编号": "C",
    }})
    assert blocked_att.json()["ok"] is False

    blocked_pkg = client.post("/api/evidence_package", json={"values": {
        "案卷编号": "C", "归档用途": "交接",
    }})
    assert blocked_pkg.json()["ok"] is False

    # 通用动作不能绕过核验直接把证据包标记为完整签收。
    created = client.post("/api/evidence/packages", json={
        "case_code": "CASE-2026-001", "purpose": "案卷交接归档", "scan_ids": [1],
    })
    package_id = created.json()["entry"]["id"]
    signed = client.post(f"/api/evidence_package/{package_id}/actions",
                         json={"action": "完整签收"})
    assert signed.json()["ok"] is False
    assert "专用业务接口" in signed.json()["message"]


def test_archive_export_does_not_silently_claim_completeness():
    """通用 CSV 导出仍可用，但证据完整性只能以证据包清单为准。"""
    from app.services.evidence_package import EvidencePackageService

    s1_id, s2_id, _, _ = _build_case()
    svc = EvidencePackageService()
    package, _ = svc.create_package(
        case_code="CASE-2026-001", purpose="案卷交接归档", scan_ids=[s1_id, s2_id],
    )
    manifest = svc.get_manifest(package["id"])
    # 导出文件可完整交付，但缺件状态被如实标注，接收方核验能看到缺件项。
    exported = json.dumps(manifest, ensure_ascii=False)
    reloaded = json.loads(exported)
    result = svc.verify_manifest(reloaded)
    assert result["complete"] is False
    assert result["missing_items"], "缺件必须随导出文件一并交付说明"
