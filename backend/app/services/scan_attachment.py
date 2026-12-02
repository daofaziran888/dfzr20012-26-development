"""扫描附件领域服务：登记扫描报告的原始证据附件并跟踪交付状态。

只有「已发送」或「确认可读」的附件才允许进入扫描证据包；
撤回或读取失败的附件保留登记记录，但不能被当作可核验证据。
限制流转的附件仅允许有资格的法务取回。
"""
from __future__ import annotations

import hashlib
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 附件可进入证据包的交付状态。
PACKABLE_STATES = ("已发送", "确认可读")
# 限制流转附件仅允许这些角色取回。
LEGAL_ROLES = ("法务", "高级法务", "法务负责人")


class ScanAttachmentService(BaseModuleService):
    MODULE = "scan_attachment"
    ENTITY = "扫描附件"
    OPERATION_TERM = "发送附件"
    LIST_FIELDS = [
        "附件名称", "所属扫描报告", "案卷编号", "交付状态", "流转限制",
        "可读校验", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["附件名称", "所属扫描报告", "案卷编号"]
    STATUS_ORDER = ["草稿", "已发送", "确认可读", "读取失败", "已撤回"]
    ACTION_RULES = {
        "发送附件": "已发送",
        "确认可读": "确认可读",
        "标记读取失败": "读取失败",
        "撤回附件": "已撤回",
    }
    NEGATIVE_ACTIONS = ["标记读取失败", "撤回附件"]
    # 通用资源路由不得直接写入该模块，登记与状态变更只能走证据专用接口。
    DISABLE_GENERIC_WRITE = True

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 附件必须经专用登记计算指纹与交付状态，拒绝通用表格登记绕过校验。
        raise NotImplementedError("扫描附件请通过 /api/evidence/attachments 登记")

    def register_attachment(
        self,
        *,
        scan_id: int,
        case_code: str,
        name: str,
        content: str,
        restricted: bool = False,
        owner: str = "张法务",
        remark: str = "",
    ) -> dict[str, Any]:
        """登记一份扫描证据附件，登记时计算内容指纹并锁定可读校验值。"""
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            new_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            checksum = hashlib.sha256(content.encode("utf-8")).hexdigest()
            entry = {
                "id": new_id,
                "附件名称": name,
                "所属扫描报告": f"扫描报告#{scan_id}",
                "案卷编号": case_code,
                "交付状态": "草稿",
                "流转限制": "限制流转" if restricted else "内部流转",
                "可读校验": checksum[:16],
                "登记编号": f"ATTA-{new_id:04d}",
                "负责人": owner,
                "生效版本": "v1",
                "备注说明": remark or "原始扫描证据附件",
                "status": "草稿",
                "pending": True,
                "abnormal": False,
                "_scan_id": scan_id,
                "_case_code": case_code,
                "_restricted": restricted,
                "_checksum": checksum,
                "_content": content,
                "_failure_reason": "",
            }
            rows.append(entry)
            return dict(entry)

    def send(self, attachment_id: int) -> tuple[dict[str, Any] | None, str]:
        return self.run_action(attachment_id, "发送附件")

    def confirm_readable(self, attachment_id: int) -> tuple[dict[str, Any] | None, str]:
        return self.run_action(attachment_id, "确认可读")

    def mark_read_failed(
        self, attachment_id: int, reason: str
    ) -> tuple[dict[str, Any] | None, str]:
        """登记附件读取失败依据，失败附件不得进入证据包。"""
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, attachment_id)
            if entry is None:
                return None, f"{self.ENTITY} {attachment_id} 不存在"
            if entry.get("status") == "已撤回":
                # 来源撤回是终局决定，读取失败标记不得覆盖撤回结论。
                return None, "附件已被来源撤回，撤回结论优先，不再登记读取失败"
            entry["status"] = "读取失败"
            entry["交付状态"] = "读取失败"
            entry["pending"] = True
            entry["abnormal"] = True
            entry["_failure_reason"] = reason or "接收方无法读取附件"
            entry["备注说明"] = f"读取失败：{entry['_failure_reason']}"
            return dict(entry), "附件已标记读取失败"

    def withdraw(
        self, attachment_id: int, reason: str = ""
    ) -> tuple[dict[str, Any] | None, str]:
        """来源撤回附件：撤回后保留登记，但不再属于可核验证据。"""
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, attachment_id)
            if entry is None:
                return None, f"{self.ENTITY} {attachment_id} 不存在"
            previous_failure = entry.get("_failure_reason", "")
            entry["status"] = "已撤回"
            entry["交付状态"] = "已撤回"
            entry["pending"] = False
            entry["abnormal"] = True
            entry["_withdraw_reason"] = reason or "来源更正后撤回原证据"
            note = f"已撤回：{entry['_withdraw_reason']}"
            if previous_failure:
                note += f"（此前读取失败依据：{previous_failure}）"
            entry["备注说明"] = note
            return dict(entry), "附件已撤回"

    def packable_for_scan(self, scan_id: int, role: str) -> list[dict[str, Any]]:
        """返回指定扫描报告可入包的附件，并执行流转限制取回资格校验。"""
        rows = store.rows(self.MODULE)
        packable: list[dict[str, Any]] = []
        for row in rows:
            if row.get("_scan_id") != scan_id:
                continue
            if row.get("status") not in PACKABLE_STATES:
                continue
            if row.get("_restricted") and role not in LEGAL_ROLES:
                continue
            packable.append(row)
        return packable

    def restricted_blocked_for_scan(self, scan_id: int, role: str) -> list[dict[str, Any]]:
        """列出因接收人无资格而不能取回的限制流转附件。"""
        if role in LEGAL_ROLES:
            return []
        rows = store.rows(self.MODULE)
        return [
            row for row in rows
            if row.get("_scan_id") == scan_id
            and row.get("_restricted")
            and row.get("status") in PACKABLE_STATES
        ]
