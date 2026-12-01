<template>
  <section class="page handover-console" data-testid="handover-console">
    <header class="page-head">
      <div>
        <h2>巡护交接回执 · 桩号16-22 班次流转演练台</h2>
        <p class="page-desc">
          旧班手机发出交班请求，河长临时改派下午班；下午班到达 18 桩后交付回执，
          凭实际接班手续登记下一段。界桩签到永久记在实际走到的人名下，晚班可另办新手续、班次再次切换。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="ho-refresh" type="button" :disabled="loading" @click="refresh">
          刷新状态
        </button>
        <button class="btn" data-testid="ho-setup" type="button" :disabled="busy" @click="onSetup">
          引导16-22场景
        </button>
        <button class="btn primary" data-testid="ho-demo" type="button" :disabled="busy" @click="onDemo">
          {{ busy ? '演练执行中…' : '一键演练完整交班脚本' }}
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text ho-error" role="alert" data-testid="ho-error">{{ errorMessage }}</p>

    <div class="stat-row" v-if="state">
      <article class="stat-card">
        <span class="stat-label">派发单现行班次</span>
        <strong class="stat-value" data-testid="ho-current-shift">{{ state.current_shift?.当前班次 ?? '—' }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">现行接班人</span>
        <strong class="stat-value">{{ state.current_shift?.现行接班人 ?? '—' }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">交接回执（手续）</span>
        <strong class="stat-value">{{ state.receipts.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">16-22桩签到人次</span>
        <strong class="stat-value">{{ checkinCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">交班消息投递</span>
        <strong class="stat-value">{{ state.messages.length }}</strong>
      </article>
    </div>

    <div v-if="steps.length" class="trace-card" data-testid="ho-trace">
      <h3>脚本执行轨迹（{{ steps.filter((s) => s.ok).length }}/{{ steps.length }} 通过）</h3>
      <ol class="trace-list">
        <li v-for="(step, index) in steps" :key="index" :class="{ failed: !step.ok }" :data-testid="`ho-step-${index}`">
          <span class="trace-mark">{{ step.ok ? '✓' : '✕' }}</span>
          <div>
            <div class="trace-name">{{ step.step }}</div>
            <div class="trace-msg">{{ step.message }}</div>
          </div>
        </li>
      </ol>
    </div>

    <div class="ho-grid">
      <section class="panel">
        <h3>从这趟路线回看界桩巡护人（改班不改归属）</h3>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr><th>桩号</th><th>界桩编号</th><th>实际签到人（按签到顺序）</th><th>签到时间</th></tr>
            </thead>
            <tbody>
              <tr v-for="station in state?.stations ?? []" :key="station.桩号" :data-testid="`ho-station-${station.桩号}`">
                <td><strong>{{ station.桩号 }}号桩</strong></td>
                <td>{{ station.界桩编号 ?? '—' }}</td>
                <td>
                  <template v-if="station.签到记录.length">
                    <span v-for="(record, i) in station.签到记录" :key="i" class="person-chip"
                          :class="{ last: i === station.签到记录.length - 1 }">
                      {{ record.签到人 }}<em v-if="record.班次">·{{ record.班次 }}</em>
                    </span>
                  </template>
                  <span v-else class="muted">尚未签到</span>
                </td>
                <td>{{ station.签到记录.map((r) => r.签到时间).filter(Boolean).join('；') || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="panel">
        <h3>任务派发 · 班次流转记录</h3>
        <div class="shift-box" v-if="state?.current_shift">
          <p class="shift-line">
            任务单 <code>{{ state.current_shift.任务单编号 }}</code>
            由河长 <strong>{{ state.current_shift.河长 }}</strong> 派发，
            当前 <span class="badge badge-shift">{{ state.current_shift.当前班次 }}</span>
            责任人 <strong>{{ state.current_shift.现行接班人 }}</strong>
            <template v-if="state.current_shift.接班回执编号">
              ，已绑定回执 <code>{{ state.current_shift.接班回执编号 }}</code>
            </template>
          </p>
          <ul class="shift-log">
            <li v-for="(log, i) in state.current_shift.班次流转 ?? []" :key="i">
              <span class="log-time">{{ String(log['时间'] ?? '') }}</span>
              <span class="log-action">{{ String(log['动作'] ?? '') }}</span>
              <span>{{ log['新班次'] ? `${log['原班次'] ?? ''} → ${log['新班次']}（${log['新责任人'] ?? ''}）` : `${log['班次'] ?? ''}：${log['责任人'] ?? ''}` }}</span>
              <span v-if="log['原因']" class="muted">— {{ String(log['原因']) }}</span>
            </li>
          </ul>
        </div>
        <p v-else class="muted">尚未引导场景。</p>
      </section>

      <section class="panel panel-wide">
        <h3>巡护交接回执（一张手续对应一个回执，可随班次流转）</h3>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>手续编号</th><th>交接班次</th><th>交班人 → 接班人</th><th>状态</th>
                <th>已巡桩/河湾</th><th>待巡桩/河湾</th><th>签收</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="receipt in state?.receipts ?? []" :key="receipt.id" :data-testid="`ho-receipt-${receipt.id}`">
                <td><code>{{ receipt.手续编号 }}</code><br /><span class="muted">{{ receipt.回执编号 }}</span></td>
                <td>{{ receipt.交班班次 }} → {{ receipt.接班班次 }}</td>
                <td>{{ receipt.交班人 }} → <strong>{{ receipt.接班人 }}</strong></td>
                <td><span class="badge" :class="receipt.status === '已签收' ? 'badge-ok' : 'badge-wait'">{{ receipt.status }}</span></td>
                <td class="cell-list">{{ formatList(receipt.已巡桩号) }}<br /><span class="muted">湾：{{ formatList(receipt.已巡河湾) }}</span></td>
                <td class="cell-list">{{ formatList(receipt.待巡桩号) }}<br /><span class="muted">湾：{{ formatList(receipt.待巡河湾) }}</span></td>
                <td>{{ receipt.签收人 ? `${receipt.签收人}<br /><span class="muted">${receipt.签收时间 ?? ''}</span>` : '待交付' }}</td>
              </tr>
              <tr v-if="!state?.receipts.length"><td colspan="7" class="empty-state">暂无交接回执，点击「一键演练」生成完整脚本</td></tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="panel">
        <h3>河段 / 河湾登记（凭回执登记下一段）</h3>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr><th>河段</th><th>状态</th><th>登记人/班次</th><th>手续</th></tr></thead>
            <tbody>
              <tr v-for="segment in state?.segments ?? []" :key="segment.id">
                <td>{{ segment.河湾名称 ?? segment.桩号区间 ?? '—' }}<br /><span class="muted">{{ segment.段类型 }}</span></td>
                <td><span class="badge" :class="segment.status === '已巡' ? 'badge-ok' : 'badge-wait'">{{ segment.status }}</span></td>
                <td>{{ segment.登记人 }}<br /><span class="muted">{{ segment.登记人班次 ?? '' }}</span></td>
                <td><code>{{ segment.手续编号 ?? '引导基线' }}</code></td>
              </tr>
              <tr v-if="!state?.segments.length"><td colspan="4" class="empty-state">暂无河段登记</td></tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="panel">
        <h3>两边手机收到的同一河段交班消息</h3>
        <div class="phone-filter">
          <label>手机筛选：
            <select v-model="phoneFilter" data-testid="ho-phone-filter">
              <option value="">全部手机</option>
              <option :value="state?.scenario.old.phone">{{ state?.scenario.old.name }}（旧班）</option>
              <option :value="state?.scenario.pm.phone">{{ state?.scenario.pm.name }}（下午班）</option>
              <option :value="state?.scenario.night.phone">{{ state?.scenario.night.name }}（晚班）</option>
            </select>
          </label>
        </div>
        <ul class="message-list">
          <li v-for="message in filteredMessages" :key="message.id" :data-testid="`ho-message-${message.id}`">
            <div class="message-meta">
              <span class="badge badge-wait">{{ message.消息类型 }}</span>
              <code>{{ message.手续编号 }}</code>
              <span>→ {{ message.接收人 }}（{{ message.接收手机 }}）</span>
              <span class="muted">#{{ message.送达顺序 }} {{ message.创建时间 }}</span>
            </div>
            <p class="message-content">{{ message.内容 }}</p>
          </li>
          <li v-if="!filteredMessages.length" class="empty-state">暂无消息</li>
        </ul>
      </section>
    </div>

    <footer class="page-foot">
      <span>接口前缀：/api/handover · 通用清单：/api/handover_receipt、/api/patrol_checkin、/api/patrol_segment、/api/handover_message</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  loadScenario,
  runDemo,
  setupScenario,
  type HandoverStep,
  type ScenarioState,
} from '@/api/handover'

const state = ref<ScenarioState | null>(null)
const steps = ref<HandoverStep[]>([])
const loading = ref(false)
const busy = ref(false)
const errorMessage = ref('')
const phoneFilter = ref('')

const checkinCount = computed(() =>
  (state.value?.stations ?? []).reduce((sum, station) => sum + station.签到记录.length, 0),
)

const filteredMessages = computed(() => {
  const messages = state.value?.messages ?? []
  if (!phoneFilter.value) return messages
  return messages.filter((message) => message.接收手机 === phoneFilter.value)
})

function formatList(values?: string[]): string {
  return values && values.length ? values.join('、') : '—'
}

async function refresh() {
  loading.value = true
  errorMessage.value = ''
  try {
    state.value = await loadScenario()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '场景状态读取失败'
  } finally {
    loading.value = false
  }
}

async function onSetup() {
  busy.value = true
  errorMessage.value = ''
  try {
    const result = await setupScenario()
    state.value = result.entry
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '场景引导失败'
  } finally {
    busy.value = false
  }
}

async function onDemo() {
  busy.value = true
  errorMessage.value = ''
  try {
    const result = await runDemo()
    steps.value = result.entry.steps ?? []
    state.value = result.entry.state ?? null
    if (!result.entry.ok) {
      errorMessage.value = result.entry.message || '演练存在未通过步骤'
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '演练执行失败'
  } finally {
    busy.value = false
  }
}

onMounted(refresh)
</script>

<style scoped>
.ho-error { margin: 8px 0 12px; }
.trace-card { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; margin-bottom: 16px; }
.trace-card h3 { margin: 0 0 10px; font-size: 15px; }
.trace-list { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 8px; }
.trace-list li { display: flex; gap: 10px; align-items: flex-start; border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; background: #f8faf8; }
.trace-list li.failed { border-color: #f0a79e; background: #fdf3f2; }
.trace-mark { flex: 0 0 22px; height: 22px; border-radius: 50%; display: grid; place-items: center; background: #1f7a4d; color: #fff; font-weight: 700; font-size: 13px; }
.trace-list li.failed .trace-mark { background: #b42318; }
.trace-name { font-weight: 700; font-size: 13px; }
.trace-msg { color: var(--muted); font-size: 12px; line-height: 1.5; }
.ho-grid { display: grid; grid-template-columns: 1.2fr 1fr; gap: 14px; align-items: start; }
.panel { background: transparent; }
.panel-wide { grid-column: 1 / -1; }
.panel h3 { font-size: 15px; margin: 0 0 10px; }
.person-chip { display: inline-block; margin: 2px 4px 2px 0; padding: 2px 8px; border-radius: 999px; background: #e6ede7; color: #344e40; font-size: 12px; }
.person-chip.last { background: #dce9cc; font-weight: 700; }
.person-chip em { font-style: normal; color: var(--muted); margin-left: 2px; }
.muted { color: var(--muted); font-size: 12px; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; white-space: nowrap; }
.badge-ok { background: #dcf3e4; color: #176b3a; }
.badge-wait { background: #fdf0d9; color: #9a6206; }
.badge-shift { background: #dce9cc; color: #163e32; font-weight: 700; }
.shift-box { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 12px; }
.shift-line { font-size: 13px; line-height: 1.8; margin: 0 0 8px; }
.shift-log { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.shift-log li { font-size: 12px; line-height: 1.6; border-left: 3px solid #708c70; padding-left: 8px; }
.log-time { color: var(--muted); font-family: monospace; margin-right: 8px; }
.log-action { font-weight: 700; margin-right: 8px; }
.cell-list { font-size: 12px; line-height: 1.7; min-width: 12em; }
.phone-filter { margin-bottom: 8px; font-size: 13px; }
.phone-filter select { font: inherit; padding: 6px 8px; border: 1px solid #9eafa4; border-radius: 6px; background: #fff; }
.message-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; max-height: 420px; overflow-y: auto; }
.message-list li { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; }
.message-meta { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; font-size: 12px; }
.message-content { margin: 6px 0 0; font-size: 12.5px; line-height: 1.7; color: #334155; }
@media (max-width: 1100px) { .ho-grid { grid-template-columns: 1fr; } .panel-wide { grid-column: auto; } }
</style>
