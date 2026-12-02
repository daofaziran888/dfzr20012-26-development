import { request } from './client'

export type ScanAttachment = {
  id: number
  附件名称: string
  所属扫描报告: string
  案卷编号: string
  交付状态: string
  流转限制: string
  可读校验: string
  登记编号: string
  status: string
  [field: string]: string | number | boolean
}

export type EvidenceCheck = {
  item: string
  ok: boolean
  detail: string
}

export type MissingItem = {
  scan_id: number
  type: string
  detail: string
  attachment_id?: number
  attachment_code?: string
}

export type EvidenceManifest = {
  package_code: string
  schema_version: string
  purpose: string
  case_code: string
  completeness: string
  complete: boolean
  rule_engine_version: string
  rule_catalog_fingerprint: string
  custody_declaration: string
  scan_count: number
  verifiable_scan_count: number
  contains_restricted_material: boolean
  scans: {
    scan_id: number
    scan_code: string
    custody_result: string
    verifiable: boolean
    source_checksum: string | null
    attachments: { attachment_code: string; name: string; delivery_status: string; checksum: string }[]
    conclusions: {
      rule_id: string
      rule_name: string
      rule_version: string
      risk_level: string
      input_checksum: string | null
      excerpts: { excerpt: string; start: number | null; end: number | null }[]
      suggestion: string
      risk_code: string | null
      replacement_code: string | null
    }[]
    missing_evidence: MissingItem[]
  }[]
  missing_items: MissingItem[]
}

export type VerifyResult = {
  ok: boolean
  complete: boolean
  completeness: string
  package_code: string
  checks: EvidenceCheck[]
  problems: string[]
  missing_items: MissingItem[]
}

export type Receipt = {
  receipt_code: string
  package_code: string
  received_at: string
  receiver: string
  custody_scope: string
  complete: boolean
  items: {
    scan_id: number
    scan_code: string
    custody_result: string
    verifiable: boolean
    attachment_codes: string[]
    risks: string[]
    replacements: string[]
    missing_evidence: MissingItem[]
  }[]
}

async function postJson<T>(path: string, body: unknown = {}): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  const payload = await response.json()
  if (!response.ok) throw new Error(payload.detail ?? '操作失败')
  return payload as T
}

// ---- 扫描附件 ----
export async function registerAttachment(input: {
  scan_id: number
  case_code: string
  name: string
  content: string
  restricted?: boolean
  owner?: string
}): Promise<{ entry: ScanAttachment }> {
  return postJson('/api/evidence/attachments', input)
}

export async function attachmentAction(
  id: number,
  action: 'send' | 'confirm-readable' | 'read-failed' | 'withdraw',
  reason = '',
): Promise<{ ok: boolean; message: string }> {
  return postJson(`/api/evidence/attachments/${id}/${action}`, { reason })
}

// ---- 扫描证据包 ----
export async function createEvidencePackage(input: {
  case_code: string
  purpose: string
  scan_ids: number[]
  contract_name?: string
  role: string
}): Promise<{ entry: Record<string, unknown>; message: string }> {
  return postJson('/api/evidence/packages', input)
}

export async function fetchManifest(packageId: number): Promise<{ manifest: EvidenceManifest }> {
  const response = await request(`/api/evidence/packages/${packageId}`)
  if (!response.ok) throw new Error('证据包读取失败')
  return response.json()
}

export async function verifyStoredPackage(packageId: number): Promise<{ result: VerifyResult }> {
  return postJson(`/api/evidence/packages/${packageId}/verify`)
}

export async function verifyUploadedManifest(manifest: unknown): Promise<{ result: VerifyResult }> {
  return postJson('/api/evidence/verify', manifest)
}

export async function intakePackage(
  packageId: number,
  input: { archive_id?: number; receiver: string; role: string },
): Promise<{ message: string; receipt: Receipt; verification: { ok: boolean } }> {
  return postJson(`/api/evidence/packages/${packageId}/intake`, input)
}

export async function rebuildPackage(
  packageId: number,
  role: string,
): Promise<{ message: string; entry: Record<string, unknown> }> {
  return postJson(`/api/evidence/packages/${packageId}/rebuild`, { role })
}

export async function fetchReceipts(packageId: number): Promise<{ receipts: Receipt[] }> {
  const response = await request(`/api/evidence/packages/${packageId}/receipts`)
  if (!response.ok) throw new Error('签收回执读取失败')
  return response.json()
}

export async function linkArchive(
  archiveId: number,
  packageId: number,
): Promise<{ ok: boolean; message: string }> {
  return postJson(`/api/evidence/archives/${archiveId}/link`, { package_id: packageId })
}

export function downloadUrl(packageId: number, role: string): string {
  const base = import.meta.env.VITE_API_BASE ?? ''
  return `${base}/api/evidence/packages/${packageId}/download?role=${encodeURIComponent(role)}`
}
