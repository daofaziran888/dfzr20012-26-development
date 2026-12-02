"""扫描证据包路由：附件登记、证据包生成/下载/核验、归档入库与签收回执。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.services.archive import ArchiveService
from app.services.evidence_package import EvidencePackageService
from app.services.scan_attachment import ScanAttachmentService

router = APIRouter(prefix="/api/evidence", tags=["扫描证据包"])

attachment_service = ScanAttachmentService()
package_service = EvidencePackageService()
archive_service = ArchiveService()


class AttachmentPayload(BaseModel):
    scan_id: int
    case_code: str
    name: str
    content: str
    restricted: bool = False
    owner: str = "张法务"
    remark: str = ""


class ReasonPayload(BaseModel):
    reason: str = ""


class PackagePayload(BaseModel):
    case_code: str
    purpose: str
    scan_ids: list[int] = Field(min_length=1)
    contract_name: str = ""
    requester: str = "张法务"
    role: str = "法务"
    remark: str = ""


class IntakePayload(BaseModel):
    archive_id: int | None = None
    receiver: str = "接收法务"
    role: str = "法务"


class RolePayload(BaseModel):
    role: str = "法务"


class LinkPayload(BaseModel):
    package_id: int


def _result(entry: dict[str, Any] | None, message: str) -> dict[str, Any]:
    if entry is None:
        raise HTTPException(status_code=404, detail=message)
    return {"ok": True, "message": message, "entry": entry}


# ----------------------------------------------------------------------
# 扫描附件
# ----------------------------------------------------------------------
@router.post("/attachments")
def register_attachment(payload: AttachmentPayload) -> dict[str, Any]:
    entry = attachment_service.register_attachment(
        scan_id=payload.scan_id,
        case_code=payload.case_code,
        name=payload.name,
        content=payload.content,
        restricted=payload.restricted,
        owner=payload.owner,
        remark=payload.remark,
    )
    return {"ok": True, "message": "扫描附件已登记", "entry": _public(entry)}


@router.post("/attachments/{attachment_id}/send")
def send_attachment(attachment_id: int) -> dict[str, Any]:
    entry, message = attachment_service.send(attachment_id)
    return {"ok": entry is not None, "message": message, "entry": _public(entry) if entry else None}


@router.post("/attachments/{attachment_id}/confirm-readable")
def confirm_readable(attachment_id: int) -> dict[str, Any]:
    entry, message = attachment_service.confirm_readable(attachment_id)
    return {"ok": entry is not None, "message": message, "entry": _public(entry) if entry else None}


@router.post("/attachments/{attachment_id}/read-failed")
def mark_read_failed(attachment_id: int, payload: ReasonPayload) -> dict[str, Any]:
    entry, message = attachment_service.mark_read_failed(attachment_id, payload.reason)
    return {"ok": entry is not None, "message": message, "entry": _public(entry) if entry else None}


@router.post("/attachments/{attachment_id}/withdraw")
def withdraw_attachment(attachment_id: int, payload: ReasonPayload) -> dict[str, Any]:
    entry, message = attachment_service.withdraw(attachment_id, payload.reason)
    return {"ok": entry is not None, "message": message, "entry": _public(entry) if entry else None}


# ----------------------------------------------------------------------
# 扫描证据包
# ----------------------------------------------------------------------
@router.post("/packages")
def create_package(payload: PackagePayload) -> dict[str, Any]:
    entry, message = package_service.create_package(
        case_code=payload.case_code,
        purpose=payload.purpose,
        scan_ids=payload.scan_ids,
        contract_name=payload.contract_name,
        requester=payload.requester,
        role=payload.role,
        remark=payload.remark,
    )
    if entry is None:
        raise HTTPException(status_code=400, detail=message)
    return {"ok": True, "message": message, "entry": _public(entry)}


@router.get("/packages/{package_id}")
def get_package(package_id: int) -> dict[str, Any]:
    manifest = package_service.get_manifest(package_id)
    if manifest is None:
        raise HTTPException(status_code=404, detail=f"证据包 {package_id} 不存在")
    return {"ok": True, "manifest": manifest}


@router.get("/packages/{package_id}/download")
def download_package(package_id: int, role: str = Query(default="法务")) -> StreamingResponse:
    content, message = package_service.download_package(package_id, role)
    if content is None:
        raise HTTPException(status_code=403, detail=message)
    filename = message
    return StreamingResponse(
        iter([content]),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/packages/{package_id}/verify")
def verify_stored_package(package_id: int) -> dict[str, Any]:
    result = package_service.verify_package(package_id)
    if "problems" in result and result.get("problems") and not result.get("checks"):
        raise HTTPException(status_code=404, detail="；".join(result["problems"]))
    return {"ok": result["ok"], "result": result}


@router.post("/verify")
def verify_uploaded_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    """接收人员上传导出的证据包文件后离线核验。"""
    result = package_service.verify_manifest(manifest)
    return {"ok": result["ok"], "result": result}


@router.post("/packages/{package_id}/intake")
def intake_package(package_id: int, payload: IntakePayload) -> dict[str, Any]:
    outcome, message = package_service.intake_for_archive(
        package_id=package_id,
        archive_id=payload.archive_id,
        receiver=payload.receiver,
        role=payload.role,
    )
    if outcome is None:
        raise HTTPException(status_code=400, detail=message)
    return {"ok": True, "message": message, **outcome}


@router.post("/packages/{package_id}/rebuild")
def rebuild_package(package_id: int, payload: RolePayload) -> dict[str, Any]:
    entry, message = package_service.rebuild_package(package_id, payload.role)
    if entry is None:
        raise HTTPException(status_code=404, detail=message)
    return {"ok": True, "message": message, "entry": _public(entry)}


@router.get("/packages/{package_id}/receipts")
def list_receipts(package_id: int) -> dict[str, Any]:
    return {"ok": True, "receipts": package_service.list_receipts(package_id)}


# ----------------------------------------------------------------------
# 归档关联
# ----------------------------------------------------------------------
@router.post("/archives/{archive_id}/link")
def link_archive(archive_id: int, payload: LinkPayload) -> dict[str, Any]:
    entry, message = archive_service.link_evidence_package(archive_id, payload.package_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=message)
    return {"ok": True, "message": message, "entry": _public(entry)}


def _public(entry: dict[str, Any] | None) -> dict[str, Any] | None:
    """剥离内部字段，列表/回执接口只暴露可展示内容。"""
    if entry is None:
        return None
    return {key: value for key, value in entry.items() if not key.startswith("_")}
