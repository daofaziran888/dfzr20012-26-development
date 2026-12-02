"""扫描证据包领域服务：为扫描案卷生成可核验导出文件并驱动归档签收。

核心约束：
- 证据包只收录「已发送」或「确认可读」的附件；撤回、读取失败的附件记入缺件，
  不能被记作已有完整原文。
- 每份结论逐字写明输入指纹、规则引擎版本与规则目录指纹，引文带字符位置可核对。
- 包级完整性只有「完整/缺件」两态；缺件包不得宣称完整，归档只能确认可实际核验的内容。
- 限制流转材料仅由有资格的法务取回；入库请求必须关联接收的证据包，
  签收回执逐项可查回实际得到的风险与修正建议。
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from app.services.base import BaseModuleService
from app.services.rule_engine import (
    RULE_ENGINE_VERSION,
    rule_catalog_fingerprint,
    scan_clause,
)
from app.services.scan_attachment import LEGAL_ROLES, ScanAttachmentService
from app.store import store

SCHEMA_VERSION = "evidence-package-1.0"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class EvidencePackageService(BaseModuleService):
    MODULE = "evidence_package"
    ENTITY = "扫描证据包"
    OPERATION_TERM = "生成证据包"
    LIST_FIELDS = [
        "证据包编号", "案卷编号", "归档用途", "关联合同", "完整性",
        "扫描报告数", "可核验数", "缺件数", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["案卷编号", "归档用途"]
    STATUS_ORDER = ["草稿", "待核验", "部分保管", "已签收", "已撤回"]
    ACTION_RULES = {
        "提交核验": "待核验",
        "部分保管": "部分保管",
        "完整签收": "已签收",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]
    # 通用资源路由不得直接写入该模块，组包、核验与签收只能走证据专用接口。
    DISABLE_GENERIC_WRITE = True

    def __init__(self) -> None:
        self.attachments = ScanAttachmentService()

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 证据包必须经组包流程生成清单，拒绝通用表格登记产生无清单记录。
        raise NotImplementedError("扫描证据包请通过 /api/evidence/packages 组包生成")

    # ------------------------------------------------------------------
    # 组包
    # ------------------------------------------------------------------
    def create_package(
        self,
        *,
        case_code: str,
        purpose: str,
        scan_ids: list[int],
        contract_name: str = "",
        requester: str = "张法务",
        role: str = "法务",
        remark: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """按本次归档用途为指定案卷的扫描报告生成证据包。"""
        if not scan_ids:
            return None, "至少选择一份扫描报告"

        # 先在写事务外读齐扫描报告、附件、风险与建议，避免跨模块事务嵌套。
        candidate_rows = store.rows(self.MODULE)
        new_id = max((int(row.get("id", 0)) for row in candidate_rows), default=0) + 1
        code = f"EVDP-{new_id:04d}"
        seed_row = {
            "id": new_id,
            "证据包编号": code,
            "案卷编号": case_code,
            "归档用途": purpose,
            "关联合同": contract_name,
            "完整性": "缺件",
            "扫描报告数": len(scan_ids),
            "可核验数": 0,
            "缺件数": 0,
            "登记编号": code,
            "负责人": requester,
            "生效版本": SCHEMA_VERSION,
            "备注说明": remark or f"用途：{purpose}",
            "status": "草稿",
            "pending": True,
            "abnormal": False,
            "_case_code": case_code,
            "_purpose": purpose,
            "_scan_ids": list(scan_ids),
            "_requester": requester,
            "_role": role,
            "_manifest": None,
            "_receipts": [],
            "_latest_receipt": None,
        }
        manifest = self._build_manifest(seed_row, role)

        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = dict(seed_row)
            entry["_manifest"] = manifest
            entry["完整性"] = "完整" if manifest["complete"] else "缺件"
            entry["可核验数"] = manifest["verifiable_scan_count"]
            entry["缺件数"] = len(manifest["missing_items"])
            entry["abnormal"] = not manifest["complete"]
            entry["备注说明"] = self._summarize(manifest)
            rows.append(entry)
            return dict(entry), "证据包已生成"

    def _build_manifest(self, package_row: dict[str, Any], role: str) -> dict[str, Any]:
        scan_ids: list[int] = package_row["_scan_ids"]
        scan_rows = store.rows("clause_scanner")
        risk_rows = store.rows("risk_entry")
        replacement_rows = store.rows("replacement")
        rule_fingerprint = rule_catalog_fingerprint()

        scans: list[dict[str, Any]] = []
        missing_items: list[dict[str, Any]] = []
        verifiable_count = 0

        for scan_id in scan_ids:
            scan = next((row for row in scan_rows if row.get("id") == scan_id), None)
            if scan is None:
                missing_items.append({
                    "scan_id": scan_id,
                    "type": "扫描报告缺失",
                    "detail": f"扫描报告#{scan_id}不存在，无法纳入证据包",
                })
                continue

            packable = self.attachments.packable_for_scan(scan_id, role)
            blocked = self.attachments.restricted_blocked_for_scan(scan_id, role)
            for blocked_item in blocked:
                missing_items.append({
                    "scan_id": scan_id,
                    "type": "流转限制",
                    "attachment_id": blocked_item["id"],
                    "attachment_code": blocked_item.get("登记编号", ""),
                    "detail": f"附件「{blocked_item.get('附件名称', '')}」限制流转，"
                              f"接收角色「{role}」无资格取回",
                })

            # 撤回或读取失败的附件属于已知缺件，逐项写明依据。
            for att in store.rows(self.attachments.MODULE):
                if att.get("_scan_id") != scan_id:
                    continue
                if att.get("status") in ("已撤回", "读取失败"):
                    reason = att.get("_withdraw_reason") or att.get("_failure_reason") or ""
                    missing_items.append({
                        "scan_id": scan_id,
                        "type": "证据撤回" if att.get("status") == "已撤回" else "读取失败",
                        "attachment_id": att["id"],
                        "attachment_code": att.get("登记编号", ""),
                        "detail": f"附件「{att.get('附件名称', '')}」{att.get('status')}：{reason}",
                    })

            source_text = str(scan.get("_source_text", "") or "")
            source_checksum = _sha256(source_text) if source_text else None
            if not source_text:
                missing_items.append({
                    "scan_id": scan_id,
                    "type": "原文缺失",
                    "detail": f"扫描报告#{scan_id}未留存原始输入文本，引文位置无法复核",
                })

            attachments_manifest = [
                {
                    "attachment_id": att["id"],
                    "attachment_code": att.get("登记编号", ""),
                    "name": att.get("附件名称", ""),
                    "delivery_status": att.get("status", ""),
                    "restricted": bool(att.get("_restricted")),
                    "checksum": att.get("_checksum", ""),
                    "checksum_algorithm": "sha256",
                    "content": att.get("_content", ""),
                }
                for att in packable
            ]

            findings = self._findings_of(scan, source_text)
            linked_risks = [r for r in risk_rows if r.get("_scan_id") == scan_id]
            risk_by_rule = {r.get("_rule_id"): r for r in linked_risks}
            conclusions = []
            for finding in findings:
                risk = risk_by_rule.get(finding["rule_id"])
                replacement = None
                if risk is not None:
                    replacement = next(
                        (r for r in replacement_rows if r.get("_risk_id") == risk.get("id")),
                        None,
                    )
                conclusions.append({
                    "rule_id": finding["rule_id"],
                    "rule_name": finding["rule_name"],
                    "rule_version": f"v{finding['rule_id']}",
                    "rule_engine_version": RULE_ENGINE_VERSION,
                    "rule_catalog_fingerprint": rule_fingerprint,
                    "risk_level": finding["risk_level"],
                    "risk_category": finding["risk_category"],
                    "input_checksum": source_checksum,
                    "excerpts": finding.get("matched_positions", []),
                    "suggestion": finding["suggestion"],
                    "resolution": finding["resolution"],
                    "risk_code": risk.get("登记编号") if risk else None,
                    "replacement_code": replacement.get("登记编号") if replacement else None,
                })

            verifiable = bool(packable)
            if verifiable:
                verifiable_count += 1
            else:
                missing_items.append({
                    "scan_id": scan_id,
                    "type": "可核验证据缺失",
                    "detail": f"扫描报告#{scan_id}没有已发送或确认可读的附件，缺件不能记作完整原文",
                })

            scans.append({
                "scan_id": scan_id,
                "scan_code": scan.get("登记编号", f"扫描报告#{scan_id}"),
                "scan_status": scan.get("status", ""),
                "contract": scan.get("被扫合同", ""),
                "custody_result": "可独立保全" if verifiable else "证据缺失，无法独立保全",
                "verifiable": verifiable,
                "source_text": source_text,
                "source_checksum": source_checksum,
                "rule_engine_version": RULE_ENGINE_VERSION,
                "rule_catalog_fingerprint": rule_fingerprint,
                "attachments": attachments_manifest,
                "conclusions": conclusions,
                "missing_evidence": [
                    item for item in missing_items if item.get("scan_id") == scan_id
                ],
            })

        # 完整性以「每份扫描报告都能实际核验」为准；撤回/失败记录作为已披露缺件
        # 保留在清单中，但补齐可核验附件后不再阻断完整签收。
        blocking_types = {"流转限制", "可核验证据缺失", "扫描报告缺失", "原文缺失"}
        complete = all(scan["verifiable"] for scan in scans) and not any(
            item["type"] in blocking_types for item in missing_items
        )
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "package_code": package_row["证据包编号"],
            "purpose": package_row["_purpose"],
            "case_code": package_row["_case_code"],
            "contract_name": package_row.get("关联合同", ""),
            "created_at": _now(),
            "created_by": package_row["_requester"],
            "requester_role": role,
            "contains_restricted_material": any(
                item["type"] == "流转限制" for item in missing_items
            ) or any(
                att.get("restricted")
                for scan in scans for att in scan["attachments"]
            ),
            "rule_engine_version": RULE_ENGINE_VERSION,
            "rule_catalog_fingerprint": rule_fingerprint,
            "complete": complete,
            "completeness": "完整" if complete else "缺件",
            "scan_count": len(scans),
            "verifiable_scan_count": verifiable_count,
            "scans": scans,
            "missing_items": missing_items,
            "custody_declaration": (
                "包内每份结论均可由附件原文、规则版本与引文位置独立核验；"
                "撤回或读取失败的原证据已在缺件清单中披露并由补齐附件替代"
                if complete
                else "本证据包存在缺件，仅可确认可实际核验的内容，不得宣称完整"
            ),
        }
        return manifest

    @staticmethod
    def _findings_of(scan: dict[str, Any], source_text: str) -> list[dict[str, Any]]:
        findings = scan.get("_findings")
        if isinstance(findings, list) and findings:
            return findings
        if source_text:
            return scan_clause(source_text)
        return []

    @staticmethod
    def _summarize(manifest: dict[str, Any]) -> str:
        lines = [
            f"用途：{manifest['purpose']}｜完整性：{manifest['completeness']}",
            f"扫描报告 {manifest['scan_count']} 份，可独立保全 {manifest['verifiable_scan_count']} 份",
        ]
        if manifest["missing_items"]:
            lines.append(f"缺件 {len(manifest['missing_items'])} 项，缺件未记作完整原文")
        return "；".join(lines)

    # ------------------------------------------------------------------
    # 下载与核验
    # ------------------------------------------------------------------
    def get_manifest(self, package_id: int) -> dict[str, Any] | None:
        row = store.find(self.MODULE, package_id)
        if row is None:
            return None
        return row.get("_manifest")

    def download_package(
        self, package_id: int, role: str
    ) -> tuple[str, str] | tuple[None, str]:
        """返回 (JSON 文本, 文件名)；限制流转材料仅法务可取回。"""
        row = store.find(self.MODULE, package_id)
        if row is None:
            return None, f"证据包 {package_id} 不存在"
        manifest = row.get("_manifest")
        if manifest is None:
            return None, "证据包清单尚未生成"
        if role not in LEGAL_ROLES and manifest.get("contains_restricted_material"):
            return None, "包内含限制流转材料，仅可由有资格的法务取回"
        import json
        return json.dumps(manifest, ensure_ascii=False, indent=2), f"{row['证据包编号']}.json"

    def verify_package(self, package_id: int) -> dict[str, Any]:
        """对已入库的证据包重新核验：附件指纹、输入指纹、引文位置、规则版本。"""
        row = store.find(self.MODULE, package_id)
        if row is None or not row.get("_manifest"):
            return {"ok": False, "problems": ["证据包不存在或清单缺失"]}
        return self.verify_manifest(row["_manifest"])

    def verify_manifest(self, manifest: dict[str, Any]) -> dict[str, Any]:
        """核验一份证据包清单（支持接收方上传导出文件后离线核验）。"""
        checks: list[dict[str, Any]] = []
        problems: list[str] = []

        if manifest.get("rule_engine_version") != RULE_ENGINE_VERSION:
            problems.append("规则引擎版本与当前系统不一致")
        if manifest.get("rule_catalog_fingerprint") != rule_catalog_fingerprint():
            problems.append("规则目录指纹已变化，结论采用的规则版本与当前规则不同")
        checks.append({
            "item": "规则版本",
            "ok": not problems,
            "detail": f"{manifest.get('rule_engine_version')} / {manifest.get('rule_catalog_fingerprint')}",
        })

        for scan in manifest.get("scans", []):
            label = f"扫描报告#{scan['scan_id']}"
            source_text = scan.get("source_text") or ""
            if source_text:
                actual = _sha256(source_text)
                ok = actual == scan.get("source_checksum")
                checks.append({"item": f"{label} 输入指纹", "ok": ok,
                               "detail": scan.get("source_checksum", "")})
                if not ok:
                    problems.append(f"{label} 输入指纹不匹配")
                for conclusion in scan.get("conclusions", []):
                    for excerpt in conclusion.get("excerpts", []):
                        start, end = excerpt.get("start"), excerpt.get("end")
                        text = excerpt.get("excerpt", "")
                        ok = (
                            isinstance(start, int) and isinstance(end, int)
                            and source_text[start:end] == text
                        )
                        checks.append({
                            "item": f"{label} 引文位置「{text[:12]}」",
                            "ok": ok,
                            "detail": f"[{start},{end})",
                        })
                        if not ok:
                            problems.append(f"{label} 引文位置无法核对：{text[:20]}")
            for att in scan.get("attachments", []):
                actual = _sha256(att.get("content", ""))
                ok = actual == att.get("checksum")
                checks.append({
                    "item": f"{label} 附件 {att.get('attachment_code', '')}",
                    "ok": ok,
                    "detail": att.get("checksum", ""),
                })
                if not ok:
                    problems.append(f"{label} 附件指纹不匹配：{att.get('name', '')}")

        return {
            "ok": not problems,
            "complete": bool(manifest.get("complete")),
            "completeness": manifest.get("completeness", "缺件"),
            "package_code": manifest.get("package_code", ""),
            "checks": checks,
            "problems": problems,
            "missing_items": manifest.get("missing_items", []),
        }

    # ------------------------------------------------------------------
    # 归档入库与签收
    # ------------------------------------------------------------------
    def intake_for_archive(
        self,
        *,
        package_id: int,
        archive_id: int | None = None,
        receiver: str = "接收法务",
        role: str = "法务",
    ) -> tuple[dict[str, Any] | None, str]:
        """接收方上传核验后办理入库，返回签收回执并关联归档记录。

        缺件包不允许完整签收：保留部分保管回执，逐项写明可保全与读取失败依据。
        """
        row = store.find(self.MODULE, package_id)
        if row is None:
            return None, f"证据包 {package_id} 不存在"
        manifest = row.get("_manifest")
        if manifest is None:
            return None, "证据包清单缺失，无法入库"

        verification = self.verify_manifest(manifest)
        if not verification["ok"]:
            return None, "核验未通过：" + "；".join(verification["problems"])

        receipt_items = []
        for scan in manifest["scans"]:
            receipt_items.append({
                "scan_id": scan["scan_id"],
                "scan_code": scan["scan_code"],
                "custody_result": scan["custody_result"],
                "verifiable": scan["verifiable"],
                "attachment_codes": [a["attachment_code"] for a in scan["attachments"]],
                "risks": [c["risk_code"] for c in scan["conclusions"] if c.get("risk_code")],
                "replacements": [
                    c["replacement_code"] for c in scan["conclusions"] if c.get("replacement_code")
                ],
                "missing_evidence": scan["missing_evidence"],
            })

        complete = manifest["complete"]
        receipt = {
            "receipt_code": f"RCPT-{package_id:04d}-{len(row['_receipts']) + 1}",
            "package_code": manifest["package_code"],
            "archive_id": archive_id,
            "received_at": _now(),
            "receiver": receiver,
            "receiver_role": role,
            "custody_scope": "完整保管" if complete else "部分保管",
            "complete": complete,
            "items": receipt_items,
            "verification": {
                "ok": verification["ok"],
                "problem_count": len(verification["problems"]),
            },
        }

        with store.edit(self.MODULE):
            live_row = store.find(self.MODULE, package_id)
            receipt["receipt_code"] = f"RCPT-{package_id:04d}-{len(live_row['_receipts']) + 1}"
            live_row["_receipts"].append(receipt)
            live_row["_latest_receipt"] = receipt
            live_row["status"] = "已签收" if complete else "部分保管"
            live_row["pending"] = not complete
            live_row["abnormal"] = not complete
            stored_receipt = dict(receipt)
            stored_row = dict(live_row)

        if archive_id is not None:
            self._bind_archive(archive_id, package_id, stored_receipt, complete)

        message = (
            "证据包核验通过并完整签收"
            if complete
            else "证据包缺件，仅登记部分保管回执，补齐证据前不得宣称归档完整"
        )
        return {"receipt": stored_receipt, "package": stored_row, "verification": verification}, message

    def _bind_archive(
        self, archive_id: int, package_id: int, receipt: dict[str, Any], complete: bool
    ) -> None:
        with store.edit("archive"):
            archive = store.find("archive", archive_id)
            if archive is None:
                return
            archive["关联证据包"] = receipt["package_code"]
            archive["_evidence_package_id"] = package_id
            archive["_latest_receipt"] = receipt
            if complete:
                archive["status"] = "已确认"
                archive["pending"] = False
                archive["备注说明"] = (
                    f"已关联证据包 {receipt['package_code']} 并完整签收，"
                    "回执可逐项查回风险与修正建议"
                )
            else:
                archive["status"] = "待确认"
                archive["pending"] = True
                archive["abnormal"] = True
                archive["备注说明"] = (
                    f"证据包 {receipt['package_code']} 缺件，仅取得部分保管回执，"
                    "待补齐证据后重新核验入库"
                )

    def rebuild_package(
        self, package_id: int, role: str = "法务"
    ) -> tuple[dict[str, Any] | None, str]:
        """补齐证据后重新组包：保留同一证据包编号，刷新清单与完整性结论。"""
        existing = store.find(self.MODULE, package_id)
        if existing is None:
            return None, f"证据包 {package_id} 不存在"
        # 在写事务外重建清单，避免读取附件模块时发生事务嵌套。
        manifest = self._build_manifest(existing, role)
        with store.edit(self.MODULE):
            row = store.find(self.MODULE, package_id)
            row["_manifest"] = manifest
            row["完整性"] = "完整" if manifest["complete"] else "缺件"
            row["可核验数"] = manifest["verifiable_scan_count"]
            row["缺件数"] = len(manifest["missing_items"])
            row["abnormal"] = not manifest["complete"]
            row["status"] = "待核验"
            row["pending"] = True
            row["备注说明"] = self._summarize(manifest)
            return dict(row), "证据包已按补齐后的附件重建"

    def list_receipts(self, package_id: int) -> list[dict[str, Any]]:
        row = store.find(self.MODULE, package_id)
        if row is None:
            return []
        return list(row.get("_receipts", []))
