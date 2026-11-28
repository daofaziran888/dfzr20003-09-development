<template>
  <section class="interview-panel" data-testid="interview-panel">
    <header class="panel-head">
      <div>
        <h3>待归类访谈办理台</h3>
        <p class="panel-desc">
          同一段原录音可以先后走「已确认门类」和「待归类」两个入口；原件只登记一次，
          凭采集凭证接收，凭交付编号回查。
        </p>
      </div>
      <button class="link" type="button" @click="$emit('changed')">刷新列表</button>
    </header>

    <div class="interview-grid">
      <form class="interview-form" data-testid="claim-form" @submit.prevent="submitClaim">
        <h4>提交访谈回执</h4>
        <label>
          <span>原录音编号</span>
          <input v-model="claim.recording_no" data-testid="claim-recording" placeholder="如 REC-2026-0001" required />
        </label>
        <label>
          <span>访谈对象</span>
          <input v-model="claim.interviewee" data-testid="claim-interviewee" placeholder="可留空，按原录音回填" />
        </label>
        <label>
          <span>提交入口</span>
          <select v-model="claim.entrance" data-testid="claim-entrance">
            <option value="survey">田野调查入口（带调查记录）</option>
            <option value="pending">待归类接收入口（凭原录音编号）</option>
          </select>
        </label>
        <label v-if="claim.entrance === 'survey'">
          <span>调查记录 ID</span>
          <input v-model="claim.survey_id" data-testid="claim-survey" placeholder="如 4" />
        </label>
        <label>
          <span>门类 ID / 名称</span>
          <span class="pair">
            <input v-model="claim.category_id" data-testid="claim-category-id" placeholder="如 4（竹编）/ 5（藤编）" />
            <input v-model="claim.category_name" data-testid="claim-category-name" placeholder="门类名称" />
          </span>
        </label>
        <label>
          <span>调查员</span>
          <input v-model="claim.investigator" data-testid="claim-investigator" placeholder="如 调查员乙" />
        </label>
        <label>
          <span>备注</span>
          <input v-model="claim.note" data-testid="claim-note" placeholder="如 藤编分类更正" />
        </label>
        <button class="btn primary" data-testid="submit-claim" type="submit" :disabled="busy">
          {{ busy ? '提交中…' : '登记回执并领取采集凭证' }}
        </button>
      </form>

      <div class="interview-side">
        <form class="interview-form" data-testid="lookup-form" @submit.prevent="runLookup">
          <h4>凭原录音编号回查</h4>
          <label>
            <span>原录音编号</span>
            <input v-model="lookupNumber" data-testid="lookup-recording" placeholder="REC-2026-0001" required />
          </label>
          <button class="btn" data-testid="lookup-submit" type="submit">回查原件与认领记录</button>
        </form>

        <form class="interview-form" data-testid="delivery-form" @submit.prevent="runDelivery">
          <h4>凭交付编号寻回原件</h4>
          <label>
            <span>交付编号</span>
            <input v-model="deliveryNumber" data-testid="delivery-input" placeholder="DLV-0001" required />
          </label>
          <button class="btn" data-testid="delivery-submit" type="submit">按交付编号寻回</button>
        </form>

        <form class="interview-form" data-testid="receive-form" @submit.prevent="runReceive">
          <h4>数字化采集接收</h4>
          <label>
            <span>待归类采集凭证</span>
            <input v-model="voucher" data-testid="receive-voucher" placeholder="VCH-0001" required />
          </label>
          <button class="btn accent" data-testid="receive-submit" type="submit">凭凭证接收素材</button>
        </form>
      </div>
    </div>

    <p v-if="message" class="interview-message" data-testid="interview-message" :data-ok="messageOk">
      {{ message }}
    </p>

    <section v-if="lookupResult" class="interview-result" data-testid="lookup-result">
      <h4>原录音 {{ lookupResult.original?.原录音编号 }}</h4>
      <dl class="interview-facts">
        <div><dt>访谈对象</dt><dd>{{ lookupResult.readable?.访谈对象 }}</dd></div>
        <div><dt>调查记录</dt><dd>{{ lookupResult.readable?.调查记录编号 || lookupResult.readable?.调查记录ID || '—' }}</dd></div>
        <div><dt>签收状态</dt><dd>{{ lookupResult.readable?.签收状态 }}</dd></div>
        <div><dt>存放位置</dt><dd>{{ lookupResult.readable?.存放位置 }}</dd></div>
        <div><dt>交付编号</dt><dd>{{ lookupResult.readable?.交付编号 || '—' }}</dd></div>
        <div><dt>有效门类</dt><dd>{{ (lookupResult.readable?.门类 || []).join('、') || '—' }}</dd></div>
      </dl>
      <table class="data-table">
        <thead>
          <tr><th>受理号</th><th>采集凭证</th><th>门类</th><th>门类状态</th><th>回执状态</th><th>存放位置</th><th>交付编号</th></tr>
        </thead>
        <tbody>
          <tr v-for="claimRow in lookupResult.claims" :key="String(claimRow.id)" :data-testid="`claim-row-${claimRow.受理号}`">
            <td>{{ claimRow.受理号 }}</td>
            <td>{{ claimRow.采集凭证 }}</td>
            <td>{{ claimRow.门类名称 || '未定' }}</td>
            <td>{{ claimRow.门类状态 }}</td>
            <td>{{ claimRow.status }}</td>
            <td>{{ claimRow.存放位置 }}</td>
            <td>{{ claimRow.交付编号 || '—' }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="lookupResult.catalog?.length" class="catalog-note">
        正式门类目录：{{ lookupResult.catalog.map((item: any) => item.门类名称).join('、') }}
      </p>
      <p v-else class="catalog-note">正式门类目录：暂无编目（未确认门类只能进待复核区）</p>
    </section>

    <section class="interview-catalog" data-testid="catalog-section">
      <h4>正式门类目录</h4>
      <table class="data-table">
        <thead>
          <tr><th>交付编号</th><th>原录音编号</th><th>访谈对象</th><th>门类</th><th>编目时间</th><th>状态</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in catalogRows" :key="String(item.id)">
            <td>{{ item.交付编号 }}</td>
            <td>{{ item.原录音编号 }}</td>
            <td>{{ item.访谈对象 }}</td>
            <td>{{ item.门类名称 }}</td>
            <td>{{ item.编目时间 }}</td>
            <td>{{ item.状态 || '有效' }}</td>
          </tr>
          <tr v-if="!catalogRows.length">
            <td colspan="6" class="empty-state">暂无编目记录</td>
          </tr>
        </tbody>
      </table>
    </section>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { fetchJson, request } from '@/api/client'

const emit = defineEmits<{ changed: [] }>()

const claim = ref({
  recording_no: '',
  interviewee: '',
  entrance: 'survey',
  survey_id: '',
  category_id: '',
  category_name: '',
  investigator: '',
  note: '',
})
const lookupNumber = ref('')
const deliveryNumber = ref('')
const voucher = ref('')
const busy = ref(false)
const message = ref('')
const messageOk = ref(true)
const lookupResult = ref<any>(null)
const catalogRows = ref<any[]>([])

function setMessage(text: string, ok: boolean) {
  message.value = text
  messageOk.value = ok
}

async function postJson(path: string) {
  const response = await request(path, { method: 'POST' })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(payload.detail || `接口返回 ${response.status}`)
  }
  return payload
}

async function submitClaim() {
  busy.value = true
  setMessage('', true)
  try {
    const body: Record<string, unknown> = {
      recording_no: claim.value.recording_no.trim(),
      interviewee: claim.value.interviewee.trim(),
      investigator: claim.value.investigator.trim(),
      note: claim.value.note.trim(),
    }
    if (claim.value.entrance === 'survey' && claim.value.survey_id.trim()) {
      body.survey_id = Number(claim.value.survey_id.trim())
    }
    if (claim.value.category_id.trim()) {
      body.category_id = Number(claim.value.category_id.trim())
    }
    if (claim.value.category_name.trim()) {
      body.category_name = claim.value.category_name.trim()
    }
    const response = await request('/api/cross/interview/claims', {
      method: 'POST',
      body: JSON.stringify(body),
    })
    const payload = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(payload.detail || `接口返回 ${response.status}`)
    setMessage(payload.message, true)
    lookupNumber.value = payload.entry?.原录音编号 || body.recording_no as string
    voucher.value = payload.entry?.采集凭证 || ''
    await runLookup()
    emit('changed')
  } catch (error) {
    setMessage(error instanceof Error ? error.message : '提交失败', false)
  } finally {
    busy.value = false
  }
}

async function runLookup() {
  try {
    lookupResult.value = await fetchJson<any>(
      `/api/cross/interview/lookup?recording_no=${encodeURIComponent(lookupNumber.value.trim())}`,
    )
    setMessage(lookupResult.value.message, true)
  } catch (error) {
    setMessage(error instanceof Error ? error.message : '回查失败', false)
  }
}

async function runDelivery() {
  try {
    const result = await fetchJson<any>(
      `/api/cross/interview/delivery/${encodeURIComponent(deliveryNumber.value.trim())}`,
    )
    lookupResult.value = result
    setMessage(`已按交付编号 ${deliveryNumber.value.trim()} 寻回原件 ${result.original?.原录音编号}`, true)
  } catch (error) {
    setMessage(error instanceof Error ? error.message : '寻回失败', false)
  }
}

async function runReceive() {
  try {
    const result = await postJson(
      `/api/cross/interview/receipts/by-voucher/${encodeURIComponent(voucher.value.trim())}/receive`,
    )
    setMessage(result.message, true)
    await loadCatalog()
    emit('changed')
  } catch (error) {
    setMessage(error instanceof Error ? error.message : '接收失败', false)
  }
}

async function loadCatalog() {
  try {
    const data = await fetchJson<any>('/api/cross/interview/catalog')
    catalogRows.value = data.items || []
  } catch {
    catalogRows.value = []
  }
}

onMounted(loadCatalog)
</script>
