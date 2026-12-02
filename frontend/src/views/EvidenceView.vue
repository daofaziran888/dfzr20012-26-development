<template>
  <section class="page" data-module="evidence_package">
    <header class="page-head">
      <div>
        <h2>扫描证据包</h2>
        <p class="page-desc">
          为扫描案卷生成可核验导出文件：包内仅含已发送或确认可读的附件，逐结论固定输入指纹、规则版本与引文位置；
          缺件不得记作完整原文，归档入库须关联签收回执。
        </p>
      </div>
      <div class="page-actions">
        <button
          v-for="tab in tabs"
          :key="tab.key"
          class="btn"
          :class="{ primary: activeTab === tab.key }"
          type="button"
          @click="activeTab = tab.key"
        >
          {{ tab.label }}
        </button>
      </div>
    </header>

    <p v-if="message" class="status-legend" :class="{ 'error-text': !messageOk }">{{ message }}</p>

    <!-- ============ 附件登记 ============ -->
    <template v-if="activeTab === 'attachments'">
      <form class="filter-bar" @submit.prevent="submitAttachment">
        <label class="filter-item"><span>扫描报告ID</span>
          <input v-model.number="attachmentForm.scan_id" data-testid="att-scan-id" required />
        </label>
        <label class="filter-item"><span>案卷编号</span>
          <input v-model="attachmentForm.case_code" data-testid="att-case" required />
        </label>
        <label class="filter-item"><span>附件名称</span>
          <input v-model="attachmentForm.name" data-testid="att-name" required />
        </label>
        <label class="filter-item"><span>附件内容（原文）</span>
          <input v-model="attachmentForm.content" data-testid="att-content" required />
        </label>
        <label class="filter-item"><span>流转限制</span>
          <input type="checkbox" v-model="attachmentForm.restricted" data-testid="att-restricted" />
        </label>
        <button class="btn primary" data-testid="att-submit" type="submit">登记附件</button>
      </form>

      <div class="table-scroll"><table class="data-table">
        <thead>
          <tr><th>登记编号</th><th>附件名称</th><th>所属扫描报告</th><th>交付状态</th><th>流转限制</th><th>可读校验</th><th>处置</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in attachments" :key="row.id" :data-status="String(row.status)">
            <td>{{ row.登记编号 }}</td>
            <td>{{ row.附件名称 }}</td>
            <td>{{ row.所属扫描报告 }}</td>
            <td>{{ row.交付状态 }}</td>
            <td>{{ row.流转限制 }}</td>
            <td>{{ row.可读校验 }}</td>
            <td class="row-actions">
              <button class="link" type="button" @click="doAttachmentAction(row.id, 'send')">发送附件</button>
              <button class="link" type="button" @click="doAttachmentAction(row.id, 'confirm-readable')">确认可读</button>
              <button class="link" type="button" @click="doAttachmentAction(row.id, 'read-failed')">标记读取失败</button>
              <button class="link" type="button" @click="doAttachmentAction(row.id, 'withdraw')">撤回附件</button>
            </td>
          </tr>
          <tr v-if="!attachments.length">
            <td colspan="7" class="empty-state">暂无扫描附件，先登记原始证据</td>
          </tr>
        </tbody>
      </table></div>
    </template>

    <!-- ============ 证据包 ============ -->
    <template v-if="activeTab === 'packages'">
      <form class="filter-bar" @submit.prevent="submitPackage">
        <label class="filter-item"><span>案卷编号</span>
          <input v-model="packageForm.case_code" data-testid="pkg-case" required />
        </label>
        <label class="filter-item"><span>归档用途</span>
          <input v-model="packageForm.purpose" data-testid="pkg-purpose" placeholder="如：案卷交接归档" required />
        </label>
        <label class="filter-item"><span>扫描报告ID（逗号分隔）</span>
          <input v-model="packageForm.scan_ids_text" data-testid="pkg-scans" placeholder="如：1,2" required />
        </label>
        <label class="filter-item"><span>接收角色</span>
          <select v-model="packageForm.role" data-testid="pkg-role">
            <option>法务</option>
            <option>高级法务</option>
            <option>法务负责人</option>
            <option>业务人员</option>
          </select>
        </label>
        <button class="btn primary" data-testid="pkg-submit" type="submit">生成证据包</button>
      </form>

      <div class="table-scroll"><table class="data-table">
        <thead>
          <tr><th>证据包编号</th><th>案卷</th><th>归档用途</th><th>完整性</th><th>可核验/总数</th><th>缺件</th><th>状态</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in packages" :key="row.id" :data-status="String(row.status)">
            <td>{{ row.证据包编号 }}</td>
            <td>{{ row.案卷编号 }}</td>
            <td>{{ row.归档用途 }}</td>
            <td :class="{ 'error-text': row.完整性 === '缺件' }">{{ row.完整性 }}</td>
            <td>{{ row.可核验数 }} / {{ row.扫描报告数 }}</td>
            <td>{{ row.缺件数 }}</td>
            <td>{{ row.status }}</td>
            <td class="row-actions">
              <button class="link" type="button" data-testid="pkg-open" @click="openPackage(Number(row.id))">查看清单</button>
              <button class="link" type="button" @click="doVerify(Number(row.id))">核验</button>
              <button class="link" type="button" @click="doDownload(Number(row.id))">下载</button>
              <button class="link" type="button" @click="doRebuild(Number(row.id))">重建</button>
              <button class="link" type="button" @click="doIntake(Number(row.id))">核验入库</button>
              <button class="link" type="button" @click="openReceipts(Number(row.id))">签收回执</button>
            </td>
          </tr>
          <tr v-if="!packages.length">
            <td colspan="8" class="empty-state">暂无证据包，选择扫描报告后生成</td>
          </tr>
        </tbody>
      </table></div>

      <div v-if="manifest" class="modal-backdrop" data-testid="manifest-modal">
        <div class="modal wide">
          <h3>证据包清单 {{ manifest.package_code }}（{{ manifest.completeness }}）</h3>
          <p class="page-desc">{{ manifest.custody_declaration }}</p>
          <p class="page-desc">
            规则引擎：{{ manifest.rule_engine_version }} ｜ 规则目录指纹：{{ manifest.rule_catalog_fingerprint }}
          </p>
          <div v-for="scan in manifest.scans" :key="scan.scan_id" class="stat-card">
            <strong>{{ scan.scan_code }} — {{ scan.custody_result }}</strong>
            <p class="page-desc">输入指纹：{{ scan.source_checksum ?? '缺失' }} ｜ 附件 {{ scan.attachments.length }} 份 ｜ 结论 {{ scan.conclusions.length }} 条</p>
            <ul>
              <li v-for="c in scan.conclusions" :key="c.rule_id">
                {{ c.rule_name }}（{{ c.risk_level }}，规则 {{ c.rule_version }}）：
                引文 <code v-for="(e, i) in c.excerpts" :key="i">[{{ e.start }},{{ e.end }})「{{ e.excerpt }}」</code>
                <span v-if="c.risk_code">｜风险 {{ c.risk_code }}</span>
                <span v-if="c.replacement_code">｜建议 {{ c.replacement_code }}</span>
              </li>
            </ul>
            <p v-if="scan.missing_evidence.length" class="error-text">
              缺件：<span v-for="(m, i) in scan.missing_evidence" :key="i">[{{ m.type }}] {{ m.detail }}　</span>
            </p>
          </div>
          <div class="page-actions">
            <button class="btn" type="button" @click="manifest = null">关闭</button>
          </div>
        </div>
      </div>

      <div v-if="verifyResult" class="modal-backdrop" data-testid="verify-modal">
        <div class="modal wide">
          <h3>核验结果：{{ verifyResult.ok ? '通过' : '未通过' }}（{{ verifyResult.completeness }}）</h3>
          <ul>
            <li v-for="(check, i) in verifyResult.checks" :key="i" :class="{ 'error-text': !check.ok }">
              {{ check.ok ? '✓' : '✗' }} {{ check.item }} — {{ check.detail }}
            </li>
          </ul>
          <p v-for="(p, i) in verifyResult.problems" :key="`p${i}`" class="error-text">{{ p }}</p>
          <div class="page-actions">
            <button class="btn" type="button" @click="verifyResult = null">关闭</button>
          </div>
        </div>
      </div>

      <div v-if="receipts.length" class="modal-backdrop" data-testid="receipt-modal">
        <div class="modal wide">
          <h3>签收回执（{{ receipts.length }} 份）</h3>
          <div v-for="receipt in receipts" :key="receipt.receipt_code" class="stat-card">
            <strong>{{ receipt.receipt_code }} — {{ receipt.custody_scope }}</strong>
            <p class="page-desc">接收人：{{ receipt.receiver }} ｜ 时间：{{ receipt.received_at }}</p>
            <ul>
              <li v-for="item in receipt.items" :key="item.scan_id">
                {{ item.scan_code }}：{{ item.custody_result }}
                ｜风险 {{ item.risks.join('、') || '无' }}
                ｜建议 {{ item.replacements.join('、') || '无' }}
                <span v-if="item.missing_evidence.length" class="error-text">
                  ｜缺件 {{ item.missing_evidence.map((m) => m.type).join('、') }}
                </span>
              </li>
            </ul>
          </div>
          <div class="page-actions">
            <button class="btn" type="button" @click="receipts = []">关闭</button>
          </div>
        </div>
      </div>
    </template>

    <!-- ============ 归档关联 ============ -->
    <template v-if="activeTab === 'archives'">
      <form class="filter-bar" @submit.prevent="submitLink">
        <label class="filter-item"><span>归档记录ID</span>
          <input v-model.number="linkForm.archive_id" data-testid="link-archive" required />
        </label>
        <label class="filter-item"><span>证据包ID</span>
          <input v-model.number="linkForm.package_id" data-testid="link-package" required />
        </label>
        <button class="btn primary" type="submit">关联证据包</button>
      </form>
      <p class="page-desc">
        关联后到「归档记录」模块执行入库归档：系统只在证据包核验通过且完整签收时确认入库；
        缺件包仅保留部分保管回执，补齐证据并重建后才能完整签收。
      </p>
      <div class="table-scroll"><table class="data-table">
        <thead><tr><th>归档ID</th><th>归档分类</th><th>关联证据包</th><th>状态</th><th>说明</th></tr></thead>
        <tbody>
          <tr v-for="row in archives" :key="row.id">
            <td>{{ row.id }}</td>
            <td>{{ row.归档分类 }}</td>
            <td>{{ row.关联证据包 ?? '—' }}</td>
            <td>{{ row.status }}</td>
            <td>{{ row.备注说明 }}</td>
          </tr>
        </tbody>
      </table></div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { listEntries } from '@/api/backend-service'
import {
  attachmentAction,
  createEvidencePackage,
  downloadUrl,
  fetchManifest,
  fetchReceipts,
  intakePackage,
  linkArchive,
  rebuildPackage,
  registerAttachment,
  verifyStoredPackage,
  type EvidenceManifest,
  type Receipt,
  type ScanAttachment,
  type VerifyResult,
} from '@/api/evidence-service'
import type { EntryRow } from '@/data/types'

const tabs = [
  { key: 'attachments', label: '扫描附件' },
  { key: 'packages', label: '证据包与核验' },
  { key: 'archives', label: '归档关联' },
] as const
const activeTab = ref<(typeof tabs)[number]['key']>('attachments')

const message = ref('')
const messageOk = ref(true)
function notify(text: string, ok = true) {
  message.value = text
  messageOk.value = ok
}

const attachments = ref<ScanAttachment[]>([])
const attachmentForm = ref({ scan_id: 1, case_code: '', name: '', content: '', restricted: false })

const packages = ref<EntryRow[]>([])
const packageForm = ref({ case_code: '', purpose: '案卷交接归档', scan_ids_text: '', role: '法务' })
const manifest = ref<EvidenceManifest | null>(null)
const verifyResult = ref<VerifyResult | null>(null)
const receipts = ref<Receipt[]>([])

const archives = ref<EntryRow[]>([])
const linkForm = ref({ archive_id: 1, package_id: 1 })

async function reloadAttachments() {
  attachments.value = (await listEntries('scan_attachment')).items as unknown as ScanAttachment[]
}
async function reloadPackages() {
  packages.value = (await listEntries('evidence_package')).items
}
async function reloadArchives() {
  archives.value = (await listEntries('archive')).items
}

async function submitAttachment() {
  try {
    await registerAttachment({ ...attachmentForm.value })
    notify('扫描附件已登记')
    await reloadAttachments()
  } catch (error) {
    notify(error instanceof Error ? error.message : '附件登记失败', false)
  }
}

async function doAttachmentAction(id: number, action: 'send' | 'confirm-readable' | 'read-failed' | 'withdraw') {
  try {
    const reason = action === 'withdraw' ? '来源更正后撤回原证据' : action === 'read-failed' ? '接收方无法读取附件' : ''
    const result = await attachmentAction(id, action, reason)
    notify(result.message)
    await reloadAttachments()
  } catch (error) {
    notify(error instanceof Error ? error.message : '附件操作失败', false)
  }
}

async function submitPackage() {
  try {
    const scan_ids = packageForm.value.scan_ids_text
      .split(',')
      .map((part) => Number(part.trim()))
      .filter((id) => Number.isInteger(id) && id > 0)
    if (!scan_ids.length) throw new Error('请填写至少一个扫描报告ID')
    const result = await createEvidencePackage({
      case_code: packageForm.value.case_code,
      purpose: packageForm.value.purpose,
      scan_ids,
      role: packageForm.value.role,
    })
    notify(`${result.message}：${(result.entry.证据包编号 as string) ?? ''}`)
    await reloadPackages()
  } catch (error) {
    notify(error instanceof Error ? error.message : '证据包生成失败', false)
  }
}

async function openPackage(id: number) {
  try {
    manifest.value = (await fetchManifest(id)).manifest
  } catch (error) {
    notify(error instanceof Error ? error.message : '清单读取失败', false)
  }
}

async function doVerify(id: number) {
  try {
    verifyResult.value = (await verifyStoredPackage(id)).result
  } catch (error) {
    notify(error instanceof Error ? error.message : '核验失败', false)
  }
}

function doDownload(id: number) {
  window.open(downloadUrl(id, packageForm.value.role), '_blank')
}

async function doRebuild(id: number) {
  try {
    const result = await rebuildPackage(id, packageForm.value.role)
    notify(result.message)
    await reloadPackages()
  } catch (error) {
    notify(error instanceof Error ? error.message : '重建失败', false)
  }
}

async function doIntake(id: number) {
  try {
    const result = await intakePackage(id, { receiver: '接收法务', role: packageForm.value.role })
    notify(result.message, result.receipt.complete)
    await reloadPackages()
    await reloadArchives()
  } catch (error) {
    notify(error instanceof Error ? error.message : '入库失败', false)
  }
}

async function openReceipts(id: number) {
  try {
    receipts.value = (await fetchReceipts(id)).receipts
    if (!receipts.value.length) notify('该证据包尚无签收回执')
  } catch (error) {
    notify(error instanceof Error ? error.message : '回执读取失败', false)
  }
}

async function submitLink() {
  try {
    const result = await linkArchive(linkForm.value.archive_id, linkForm.value.package_id)
    notify(result.message)
    await reloadArchives()
  } catch (error) {
    notify(error instanceof Error ? error.message : '关联失败', false)
  }
}

onMounted(() => {
  void reloadAttachments()
  void reloadPackages()
  void reloadArchives()
})
</script>
