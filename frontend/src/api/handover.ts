/** 巡护交接回执专用接口封装：场景引导、一键演练与状态回看。 */
import { request } from './client'

export interface HandoverStep {
  step: string
  ok: boolean
  message: string
  [key: string]: unknown
}

export interface StationWalk {
  桩号: string
  marker_id?: number
  界桩编号?: string
  已签到: boolean
  签到记录: Array<{
    签到人?: string
    班次?: string
    签到时间?: string
    签到类型?: string
    签到编号?: string
  }>
  实际巡护人: string[]
  首位巡护人?: string | null
}

export interface HandoverReceiptSummary {
  id: number
  status: string
  登记编号?: string
  回执编号?: string
  手续编号?: string
  交班班次?: string
  交班人?: string
  接班班次?: string
  接班人?: string
  签收人?: string | null
  签收时间?: string | null
  已巡桩号?: string[]
  待巡桩号?: string[]
  已巡河湾?: string[]
  待巡河湾?: string[]
  创建时间?: string
}

export interface HandoverMessageRow {
  id: number
  消息类型: string
  手续编号: string
  河段?: string
  接收人?: string
  接收手机?: string
  发送人?: string
  内容?: string
  送达顺序: number
  创建时间?: string
}

export interface SegmentRow {
  id: number
  status: string
  河湾名称?: string
  段类型?: string
  桩号区间?: string
  登记人?: string
  登记人班次?: string
  手续编号?: string
  登记时间?: string
  巡护说明?: string
}

export interface CurrentShift {
  当前班次?: string
  现行接班人?: string
  指派人员?: string
  河长?: string
  任务单编号?: string
  接班回执编号?: string | null
  班次流转?: Array<Record<string, unknown>>
}

export interface ScenarioState {
  scenario: {
    route_no: string
    dispatch_no: string
    section: string
    stations: string[]
    old: { name: string; shift: string; phone: string }
    pm: { name: string; shift: string; phone: string }
    night: { name: string; shift: string; phone: string }
    doc_am: string
    doc_night: string
  }
  current_shift?: CurrentShift | null
  stations: StationWalk[]
  station_walkers: Record<string, string[]>
  receipts: HandoverReceiptSummary[]
  segments: SegmentRow[]
  messages: HandoverMessageRow[]
  next_post?: string | null
  next_bend?: string | null
}

export interface DemoResult {
  ok: boolean
  message: string
  steps: HandoverStep[]
  state: ScenarioState
  already_completed?: boolean
}

async function postJson<T>(path: string, body: Record<string, unknown> = {}): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  const data = await response.json()
  if (!response.ok || data.ok === false) {
    throw new Error(data.message ?? `接口返回 ${response.status}`)
  }
  return data as T
}

async function getJson<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

export function setupScenario(): Promise<{ ok: boolean; message: string; entry: ScenarioState }> {
  return postJson('/api/handover/setup-scenario')
}

export function runDemo(): Promise<{ ok: boolean; message: string; entry: DemoResult }> {
  return postJson('/api/handover/demo/run')
}

export function loadScenario(): Promise<ScenarioState> {
  return getJson('/api/handover/scenario')
}

export function loadMessages(phone?: string): Promise<{ items: HandoverMessageRow[]; total: number }> {
  const query = phone ? `?phone=${encodeURIComponent(phone)}` : ''
  return getJson(`/api/handover/messages${query}`)
}
