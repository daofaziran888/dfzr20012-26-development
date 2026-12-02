"""归档记录领域服务：入库必须关联接收的扫描证据包，缺件包不能完成归档。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ArchiveService(BaseModuleService):
    MODULE = "archive"
    ENTITY = "归档"
    OPERATION_TERM = "入库归档"
    ACTION_HOLD = None
    LIST_FIELDS = ["归档分类", "保存位置", "保管期限", "归档日期", "关联证据包", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["归档分类", "保存位置", "保管期限"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"入库归档": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action == "入库归档":
            package_id = entry.get("_evidence_package_id")
            if not package_id:
                return None, "入库请求须关联接收的扫描证据包，请先通过证据包核验入库"
            package = store.find("evidence_package", int(package_id))
            if package is None or not package.get("_manifest"):
                return None, "关联的扫描证据包不存在或清单缺失，无法入库"
            receipt = package.get("_latest_receipt")
            if receipt is None:
                return None, "证据包尚未取得签收回执，无法入库"
            if not receipt.get("complete"):
                entry["status"] = "待确认"
                entry["pending"] = True
                entry["abnormal"] = True
                return None, (
                    "证据包存在缺件，仅取得部分保管回执，"
                    "归档只能确认可实际核验的内容，补齐证据后重新入库"
                )

        return super()._run_action(entry_id, action)

    def link_evidence_package(
        self, archive_id: int, package_id: int
    ) -> tuple[dict[str, Any] | None, str]:
        """登记归档与扫描证据包的关联，入库前的交接凭证。"""
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, archive_id)
            if entry is None:
                return None, f"{self.ENTITY} {archive_id} 不存在或已归档"
            package = store.find("evidence_package", package_id)
            if package is None:
                return None, f"扫描证据包 {package_id} 不存在"
            entry["_evidence_package_id"] = package_id
            entry["关联证据包"] = package.get("证据包编号", f"EVDP-{package_id:04d}")
            entry["status"] = "待确认"
            entry["pending"] = True
            return dict(entry), "归档已关联扫描证据包，待核验入库"
