import { useEffect, useMemo, useState,useRef } from 'react'
import { useNavigate,useSearchParams } from 'react-router-dom'
import { motion } from 'framer-motion'
import {
  Send, KeyRound, Smartphone, Trash2, Loader2, Download, ShieldAlert, UserCheck, Radar,
  Paperclip, QrCode, CheckCircle2, FolderOpen, Play, Square, FileJson, FileText, Search,
  ChevronDown, ChevronRight, Database, Filter, Calendar, Hash, ShieldCheck, Radio
} from 'lucide-react'
import { api } from '@/lib/api'
import { Card, CardContent } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

type Acquisition = {
  acquisition_id: string
  status: string
  created_at?: string
  finished_at?: string
  dialogs?: number
  messages?: number
  media?: number
  root?: string
  request?: string
  result?: string
  manifest?: string
  view_md?: string
  view_html?: string
}

type Account = {
  name: string
  display_name?: string
  account_id?: string
  case_id?: string
  source: string
  dc_id?: number
  phone?: string
  verified?: boolean
  status?: string
  meta?: any
  latest_acquisition?: Acquisition | null
  acquisitions?: Acquisition[]
}

type TgCase = {
  case_id: string
  title?: string
  root?: string
  save_path?: string
  custom_save_path?: boolean
  account_count?: number
  acquisition_count?: number
  accounts?: Account[]
}

type Job = {
  job_id: string
  name: string
  display_name?: string
  status: string
  phase?: string
  progress?: { done?: number; total?: number; percent?: number; label?: string }
  selection?: any
  error?: string
  result?: any
  acquisition_id?: string
  created_at?: string
  started_at?: string
  finished_at?: string
  updated_at?: string
  elapsed_seconds?: number
  throttle?: { events?: number; last?: { seconds?: number; stage?: string; detail?: string } }
}

type DialogPreview = {
  id: number
  name: string
  dialog_type?: string
  dialog_type_label?: string
  dialog_type_tags?: string[]
  dialog_type_tag_labels?: string[]
  latest_date?: string
  latest_text?: string
  unread?: number
  has_messages_in_range?: boolean
}

type Selection = {
  include_profile: boolean
  include_entity_details: boolean
  include_profile_photos: boolean
  include_contacts: boolean
  include_dialogs: boolean
  include_messages: boolean
  include_group_members: boolean
  include_forum_topics: boolean
  include_referenced_messages: boolean
  include_album_groups: boolean
  include_media_details: boolean
  include_admin_log: boolean
  include_join_requests: boolean
  include_invite_history: boolean
  include_group_member_management: boolean
  include_group_calls: boolean
  include_scheduled_messages: boolean
  include_drafts: boolean
  include_dialog_folders: boolean
  dialog_types: string[]
  media_types: string[]
  dialog_limit: number
  msg_limit: number
  media_cap: number
  profile_photo_limit: number
  forum_topic_limit: number
  forum_reply_limit: number
  reference_limit: number
  admin_log_limit: number
  join_request_limit: number
  invite_limit: number
  invite_importer_limit: number
  group_call_participant_limit: number
  dialog_ids: string
  date_from: string
  date_to: string
  dialog_workers: number
  media_workers: number
  resume_from_cursor: boolean
  update_cursors: boolean
  max_flood_wait_seconds: number
}

type SelectionGroup = { readonly title: string; readonly items: ReadonlyArray<readonly [string, string]> }
const DIALOG_TYPE_GROUPS: readonly SelectionGroup[] = [
  {
    title: '私聊',
    items: [
      ['private_contact', '联系人'],
      ['private_non_contact', '非联系人'],
      ['bot', 'Bot'],
      ['private_flagged', '已注销/受限/可疑'],
    ],
  },
  {
    title: '群组',
    items: [
      ['group_basic', '普通群'],
      ['group_super', '超级群'],
      ['group_forum', '论坛群 / Topic'],
    ],
  },
  {
    title: '频道',
    items: [
      ['channel_public', '公开频道'],
      ['channel_private', '私有频道'],
      ['linked_discussion', '关联讨论区'],
    ],
  },
  {
    title: '专项',
    items: [
      ['saved_messages', '收藏夹'],
      ['service_notifications', '服务通知'],
      ['secret_chat', '秘密聊天线索'],
    ],
  },
] as const
const DIALOG_TYPES = DIALOG_TYPE_GROUPS.flatMap(g => g.items.map(([id]) => id))
const MEDIA_TYPE_GROUPS: readonly SelectionGroup[] = [
  {
    title: '图片视频',
    items: [
      ['photo', '图片'],
      ['video', '视频'],
    ],
  },
  {
    title: '语音音频',
    items: [
      ['voice', '语音消息'],
      ['audio', '音频文件'],
    ],
  },
  {
    title: '文件资料',
    items: [
      ['document', '文档文件'],
    ],
  },
  {
    title: '表情贴纸',
    items: [
      ['sticker', '贴纸'],
    ],
  },
] as const
const MEDIA_TYPES = MEDIA_TYPE_GROUPS.flatMap(g => g.items.map(([id]) => id))
const MEDIA_LABELS: Record<string, string> = {
  photo: '图片',
  video: '视频',
  voice: '语音消息',
  audio: '音频文件',
  document: '文档文件',
  sticker: '贴纸',
}

const defaultSelection = (): Selection => ({
  include_profile: true,
  include_entity_details: true,
  include_profile_photos: true,
  include_contacts: true,
  include_dialogs: true,
  include_messages: true,
  include_group_members: true,
  include_forum_topics: true,
  include_referenced_messages: true,
  include_album_groups: true,
  include_media_details: true,
  include_admin_log: false,
  include_join_requests: false,
  include_invite_history: false,
  include_group_member_management: false,
  include_group_calls: false,
  include_scheduled_messages: false,
  include_drafts: false,
  include_dialog_folders: false,
  dialog_types: DIALOG_TYPES,
  media_types: MEDIA_TYPES,
  dialog_limit: 0,
  msg_limit: 0,
  media_cap: 0,
  profile_photo_limit: 0,
  forum_topic_limit: 0,
  forum_reply_limit: 0,
  reference_limit: 0,
  admin_log_limit: 0,
  join_request_limit: 0,
  invite_limit: 0,
  invite_importer_limit: 0,
  group_call_participant_limit: 0,
  dialog_ids: '',
  date_from: '',
  date_to: '',
  dialog_workers: 2,
  media_workers: 4,
  resume_from_cursor: false,
  update_cursors: true,
  max_flood_wait_seconds: 30,
})

function normalizeTgPhone(raw: string) {
  return String(raw || '').replace(/[\s\-()]/g, '')
}

function validateTgPhone(raw: string) {
  const phone = normalizeTgPhone(raw)
  if (!phone) return '请输入手机号，格式示例：+8618666336842'
  if (!phone.startsWith('+')) return '手机号必须使用国际格式并以 + 开头，例如 +8618666336842'
  if (/^00/.test(phone)) return '不要使用 0086 写法，请改为 +86，例如 +8618666336842'
  if (!/^\+[1-9]\d{6,14}$/.test(phone)) return '手机号格式不符合 E.164：+ 后接 7-15 位数字，国家码不能为 0'
  return ''
}

function fmtTgCodeTime(value: any) {
  if (!value) return '—'
  const d = new Date(String(value).replace(/([+-]\d{2})(\d{2})$/, '$1:$2'))
  if (Number.isNaN(d.getTime())) return String(value)
  return d.toLocaleString('zh-CN', { hour12: false })
}

function fmtDuration(seconds: any) {
  const n = Math.max(0, Math.floor(Number(seconds) || 0))
  const h = Math.floor(n / 3600)
  const m = Math.floor((n % 3600) / 60)
  const s = n % 60
  if (h > 0) return `${h}小时${String(m).padStart(2, '0')}分${String(s).padStart(2, '0')}秒`
  if (m > 0) return `${m}分${String(s).padStart(2, '0')}秒`
  return `${s}秒`
}

function jobElapsedSeconds(job?: Job) {
  if (!job) return 0
  if (typeof job.elapsed_seconds === 'number' && job.elapsed_seconds >= 0) return job.elapsed_seconds
  const startRaw = job.started_at || job.created_at
  if (!startRaw) return 0
  const start = new Date(String(startRaw).replace(/([+-]\d{2})(\d{2})$/, '$1:$2')).getTime()
  if (Number.isNaN(start)) return 0
  const endRaw = job.finished_at || (['done', 'error', 'cancelled', 'missing'].includes(job.status) ? job.updated_at : '')
  const end = endRaw ? new Date(String(endRaw).replace(/([+-]\d{2})(\d{2})$/, '$1:$2')).getTime() : Date.now()
  if (Number.isNaN(end)) return 0
  return Math.max(0, (end - start) / 1000)
}

function tgInitial(value: any, fallback = 'TG') {
  const s = String(value || fallback).trim() || fallback
  const latin = s.match(/[A-Za-z0-9]/)
  return (latin?.[0] || s[0] || 'T').toUpperCase()
}

function accountSourceLabel(source?: string) {
  if (source === 'authkey') return 'auth_key'
  if (source === 'qr') return 'QR 登录'
  if (source === 'phone') return '手机号'
  return source || '未记录'
}

function accountDisplayName(a: Account) {
  return a.display_name || a.meta?.name || a.name
}

function latestAcqLabel(a: Account) {
  const latest = a.latest_acquisition || a.acquisitions?.[0]
  if (!latest) return '尚无封存批次'
  return latest.acquisition_id
}

function tgCodeDeliveryAdvice(r: any) {
  if (r?.sent === false) {
    const reasonMap: Record<string, string> = {
      send_code_unavailable: '发码方式已用尽',
      phone_number_flood: '手机号触发频率限制',
      flood_wait: 'Telegram 要求等待',
      phone_number_invalid: '手机号无效',
      phone_number_banned: '手机号被封禁',
      environment_rate_limit: '登录环境节流',
      environment_cooldown: '登录环境冷却',
      account_cooldown: '账号冷却中',
    }
    const code = String(r.error_code || '')
    return {
      title: '验证码未发送：Telegram 拒绝了本次请求',
      channel: reasonMap[code] || code || '发送失败',
      place: '本次不会产生新的 Telegram 服务通知或短信验证码。',
      risk: r.message || '请等待 Telegram 风控冷却后再试，或改用 QR 登录、tgnet.dat/auth_key 导入。',
      severity: 'blocked',
    }
  }
  const codeType = String(r?.code_type || '')
  const nextType = String(r?.next_type || '')
  if (codeType.includes('Telegram应用内') || codeType.toLowerCase().includes('app')) {
    const blocked = !nextType
    return {
      title: blocked ? '不会收到短信：Telegram 只返回了应用内验证码' : '验证码已发送到 Telegram 应用内',
      channel: 'Telegram 应用内通知',
      place: '请在该手机号当前已登录的 Telegram 里查看官方 Telegram / 777000 服务通知；只认本次请求时间之后的新通知。',
      risk: nextType ? `如果 App 内没有新通知，可等待 Telegram 允许后尝试备用方式：${nextType}` : 'Telegram 本次只开放应用内通道，且未返回短信/电话备用方式。如果你已在该账号 App 内查看但没有新服务通知，说明本次没有可见验证码投递，继续重发通常只会触发限制；请改用 QR 登录、tgnet.dat/auth_key 导入，或等待风控冷却。',
      severity: blocked ? 'blocked' : 'warn',
    }
  }
  if (codeType.includes('短信') || codeType.toLowerCase().includes('sms')) {
    return {
      title: '验证码已通过短信发送',
      channel: '短信 SMS',
      place: '请查看该手机号短信收件箱。',
      risk: nextType ? `备用方式：${nextType}` : '若长时间未收到，检查号码、运营商拦截和 Telegram 风控限制。',
      severity: 'ok',
    }
  }
  if (codeType.includes('语音') || codeType.includes('来电') || codeType.toLowerCase().includes('call')) {
    return {
      title: '验证码将通过语音/来电方式发送',
      channel: '语音来电',
      place: '请保持手机号可接听状态，留意 Telegram 语音来电或未接来电提示。',
      risk: nextType ? `备用方式：${nextType}` : '若未收到来电，通常需要等待 Telegram 冷却后重新请求。',
      severity: 'ok',
    }
  }
  if (codeType.includes('邮箱') || codeType.toLowerCase().includes('email')) {
    return {
      title: '验证码已发送到账号绑定邮箱',
      channel: '邮箱验证码',
      place: '请查看该 Telegram 账号绑定邮箱。',
      risk: nextType ? `备用方式：${nextType}` : '若无法访问邮箱，需要使用已登录设备或其他授权方式。',
      severity: 'ok',
    }
  }
  return {
    title: codeType ? '验证码发送请求已提交' : '等待验证码发送结果',
    channel: codeType || '未知渠道',
    place: '请按 Telegram 返回的验证码渠道接收验证码。',
    risk: nextType ? `备用方式：${nextType}` : '未返回备用渠道。',
    severity: 'warn',
  }
}

function Field({ label, value, onChange, ph = '', type = 'text', readOnly = false }: any) {
  return (
    <label className="flex flex-col gap-1 text-xs">
      <span className="text-muted-foreground">{label}</span>
      <input
        type={type}
        value={value}
        readOnly={readOnly}
        onChange={e => onChange(e.target.value)}
        placeholder={ph}
        className="rounded-md border border-border bg-background px-2.5 py-1.5 text-sm outline-none focus:border-accent/50"
      />
    </label>
  )
}

function DateTimeField({ label, value, onChange, placeholder }: { label: string; value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <label className="flex flex-col gap-1 text-xs">
      <span className="text-muted-foreground">{label}</span>
      <div className="flex gap-2">
        <input
          type="datetime-local"
          value={value || ''}
          onChange={e => onChange(e.target.value)}
          placeholder={placeholder}
          className="min-w-0 flex-1 rounded-md border border-border bg-background px-2.5 py-1.5 text-sm outline-none focus:border-accent/50"
        />
        <Button
          type="button"
          variant="outline"
          className="shrink-0 text-xs"
          disabled={!value}
          onClick={() => onChange('')}
        >
          清空
        </Button>
      </div>
      <div className="text-[10px] text-muted-foreground">可直接输入，也可点击日历/时间选择；留空表示不限制。</div>
    </label>
  )
}

function StepMetric({ icon: Icon, label, value, hint }: { icon: any; label: string; value: any; hint?: string }) {
  return (
    <div className="rounded-2xl border border-border/80 bg-background/85 p-4 shadow-sm">
      <div className="flex items-start gap-3">
        <div className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-accent/12 text-accent ring-1 ring-accent/15">
          <Icon size={18} />
        </div>
        <div className="min-w-0">
          <div className="text-[11px] text-muted-foreground">{label}</div>
          <div className="mt-1 break-all text-lg font-semibold leading-tight">{value}</div>
          {hint ? <div className="mt-1 text-[11px] leading-relaxed text-muted-foreground">{hint}</div> : null}
        </div>
      </div>
    </div>
  )
}

function Toggle({ label, checked, onChange }: any) {
  return (
    <label className="flex items-center gap-2 text-xs cursor-pointer select-none">
      <input type="checkbox" checked={checked} onChange={e => onChange(e.target.checked)} />
      <span>{label}</span>
    </label>
  )
}

function ProgressBar({ job }: { job?: Job }) {
  const pct = Math.max(0, Math.min(100, job?.progress?.percent ?? 0))
  const label = job?.progress?.label || job?.phase || '等待中'
  const elapsed = jobElapsedSeconds(job)
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-[11px] text-muted-foreground">
        <span>{label}</span>
        <span>{job?.progress?.done ?? 0}/{job?.progress?.total ?? 0} · {pct.toFixed(0)}% · 已耗时 {fmtDuration(elapsed)}</span>
      </div>
      <div className="h-2 rounded-full bg-muted overflow-hidden">
        <div className="h-full bg-accent transition-all" style={{ width: `${pct}%` }} />
      </div>
      {!!job?.throttle?.events && (
        <div className="text-[11px] text-warn">
          Telegram 限流事件 {job.throttle.events} 次
          {job.throttle.last ? ` · 最近 ${job.throttle.last.stage || ''} 等待 ${job.throttle.last.seconds || 0}s` : ''}
        </div>
      )}
    </div>
  )
}

function jobPhaseDetail(job?: Job) {
  const phase = String(job?.phase || job?.status || 'queued')
  const progressLabel = job?.progress?.label || ''
  const map: Record<string, { title: string; doing: string; output: string; risk: string }> = {
    queued: {
      title: '排队等待',
      doing: '等待后台 worker 接管任务。',
      output: '尚未产生 acquisition 目录。',
      risk: '如果长时间停留在这里，通常是前一个任务仍在运行或服务进程未调度。',
    },
    connecting: {
      title: '连接 Telegram',
      doing: '加载账号 session/auth_key，建立 MTProto 连接并确认授权状态。',
      output: '确认账号可用后进入资料、联系人和会话枚举。',
      risk: '常见问题：session 失效、账号未授权、网络代理异常、DC 迁移或 Telegram 临时服务端错误。',
    },
    contacts: {
      title: '固定账号关系',
      doing: '读取账号资料、联系人、同步手机联系人、常用联系人和登录 Sessions。',
      output: '写入 result.json 的 profile / contacts / sessions 等对象。',
      risk: '常见问题：隐私限制导致手机号/联系人缺失；接口不可用时会记录缺口，不应补造。',
    },
    dialogs: {
      title: '枚举会话清单',
      doing: '按已选会话类型、时间范围和会话清单筛选私聊、群组、频道、收藏夹、服务通知。',
      output: '生成本次采集的目标会话列表。',
      risk: '常见问题：频道/群权限不足、会话过多导致枚举慢、过滤条件过窄导致没有命中。',
    },
    messages: {
      title: '提取消息与附件',
      doing: progressLabel || '并发读取会话消息，下载已选媒体并计算 SHA256。',
      output: '持续更新 progress.json、media/、result.json，完成后生成 manifest 和 signature。',
      risk: '常见问题：FloodWait 限流、媒体 CDN 下载慢、文件已失效、群成员权限不足、网络抖动。',
    },
    sealed: {
      title: '封存完成',
      doing: '汇总 request/result/progress/media，生成可复核封存清单。',
      output: 'acquisition 批次已写入账号独立空间，可进入数据分析。',
      risk: '如存在 errors/throttle，说明有透明缺口，需要在证据说明中保留。',
    },
    cancelled: {
      title: '任务已取消',
      doing: '后台已收到取消信号，保留已写入的阶段性结果。',
      output: '可能存在不完整 acquisition，需要重新采集或在报告中标注缺口。',
      risk: '不要把取消任务当作完整封存批次使用。',
    },
    stale: {
      title: '任务失效',
      doing: '任务记录仍在，但运行进程不存在。',
      output: '需要重新发起采集。',
      risk: '通常由服务重启、旧版本崩溃或进程被杀导致。',
    },
    error: {
      title: '任务异常',
      doing: '采集流程已中断。',
      output: '保留错误信息和已写入的阶段性文件。',
      risk: '先看错误分类，再决定重试、降低并发、改登录方式或缩小范围。',
    },
  }
  return map[phase] || {
    title: phase || '未知阶段',
    doing: progressLabel || '后台正在处理任务。',
    output: '按当前阶段持续写入封存文件。',
    risk: '如长时间无变化，查看任务日志和 Telegram 限流提示。',
  }
}

function jobIssueHints(job?: Job) {
  const hints: { title: string; text: string; tone?: 'warn' | 'danger' | 'ok' }[] = []
  const phase = String(job?.phase || '')
  const err = String(job?.error || '')
  const throttleEvents = Number(job?.throttle?.events || 0)
  const lastThrottle = job?.throttle?.last
  const elapsed = jobElapsedSeconds(job)
  const pct = Number(job?.progress?.percent || 0)

  if (throttleEvents > 0) {
    hints.push({
      title: 'Telegram 限流 / FloodWait',
      text: `已记录 ${throttleEvents} 次限流${lastThrottle ? `，最近阶段 ${lastThrottle.stage || '未知'}，建议等待 ${lastThrottle.seconds || 0} 秒` : ''}。建议降低会话/媒体 worker，或分批按时间、会话类型采集。`,
      tone: 'warn',
    })
  }
  if (/FloodWait|FLOOD|flood/i.test(err)) {
    hints.push({ title: '触发频率限制', text: '不要连续重试同一批次；按 Telegram 返回等待时间冷却，必要时降低并发并缩小采集范围。', tone: 'warn' })
  }
  if (/SessionPasswordNeeded|password|2FA/i.test(err)) {
    hints.push({ title: '需要二次验证', text: '该账号启用了 2FA。请补充二次验证密码，或改用已经授权的 tgnet.dat/auth_key/QR 会话。', tone: 'danger' })
  }
  if (/Unauthorized|AUTH_KEY|not authorized|session/i.test(err)) {
    hints.push({ title: '授权会话失效', text: '当前凭据不可用。建议重新登录、重新导入 auth_key/tgnet.dat，或检查账号是否在 Telegram 客户端中被踢下线。', tone: 'danger' })
  }
  if (/ChatAdminRequired|USER_PRIVACY|privacy|Forbidden/i.test(err)) {
    hints.push({ title: '权限或隐私限制', text: '部分群/频道/成员或手机号字段可能无法读取。应保留缺口记录，不要用其它会话数据补齐。', tone: 'warn' })
  }
  if (/TimedOut|timeout|Network|Connection|ServerError|RpcCallFail/i.test(err)) {
    hints.push({ title: '网络或 Telegram 服务端异常', text: '建议检查代理/网络连通性；任务未完成时可重新采集同一范围，封存批次会独立记录。', tone: 'warn' })
  }
  if (phase === 'messages' && elapsed > 300 && pct > 0 && pct < 100) {
    hints.push({ title: '采集耗时较长', text: '通常与会话数量、历史消息量、媒体下载和限流有关。可先只采消息正文，或按时间范围/重点会话分批固定证据。', tone: 'warn' })
  }
  if (!hints.length) {
    hints.push({ title: '当前无异常信号', text: '任务正在按阶段推进；如进度长期不变，再查看日志或降低并发重试。', tone: 'ok' })
  }
  return hints
}

function JobDetailPanel({ job }: { job: Job }) {
  const detail = jobPhaseDetail(job)
  const hints = jobIssueHints(job)
  const selectedDialogs = String(job.selection?.dialog_ids || '').split(',').map(x => x.trim()).filter(Boolean).length
  const dialogTypes = Array.isArray(job.selection?.dialog_types) ? job.selection.dialog_types.length : 0
  const mediaTypes = Array.isArray(job.selection?.media_types) ? job.selection.media_types.length : 0
  return (
    <div className="grid gap-2 lg:grid-cols-[minmax(0,1.1fr)_minmax(280px,0.9fr)]">
      <div className="rounded-xl border border-border/80 bg-background/75 p-3 shadow-sm">
        <div className="flex items-center gap-2 text-xs font-semibold"><Radar size={13} className="text-accent" />当前任务细节</div>
        <div className="mt-2 grid gap-2 text-xs md:grid-cols-3">
          <div className="rounded-lg bg-muted/30 p-2">
            <div className="text-[11px] text-muted-foreground">当前阶段</div>
            <div className="mt-1 font-semibold">{detail.title}</div>
          </div>
          <div className="rounded-lg bg-muted/30 p-2">
            <div className="text-[11px] text-muted-foreground">会话范围</div>
            <div className="mt-1 font-semibold">{selectedDialogs ? `${selectedDialogs} 个指定会话` : `${dialogTypes || '全部'} 类会话`}</div>
          </div>
          <div className="rounded-lg bg-muted/30 p-2">
            <div className="text-[11px] text-muted-foreground">媒体范围</div>
            <div className="mt-1 font-semibold">{mediaTypes ? `${mediaTypes} 类媒体` : '不采媒体或未指定'}</div>
          </div>
        </div>
        <div className="mt-3 space-y-2 text-[11px] leading-relaxed text-muted-foreground">
          <div><span className="font-medium text-foreground">正在做：</span>{detail.doing}</div>
          <div><span className="font-medium text-foreground">阶段产物：</span>{detail.output}</div>
          <div><span className="font-medium text-foreground">注意事项：</span>{detail.risk}</div>
          {job.acquisition_id && <div className="break-all"><span className="font-medium text-foreground">封存批次：</span>{job.acquisition_id}</div>}
        </div>
      </div>
      <div className="rounded-xl border border-border/80 bg-background/75 p-3 shadow-sm">
        <div className="flex items-center gap-2 text-xs font-semibold"><ShieldAlert size={13} className="text-warn" />异常处理建议</div>
        <div className="mt-2 space-y-2">
          {hints.map((h, i) => (
            <div
              key={`${h.title}-${i}`}
              className={cn(
                'rounded-lg border px-2.5 py-2 text-[11px] leading-relaxed',
                h.tone === 'danger' && 'border-danger/30 bg-danger/5 text-danger',
                h.tone === 'warn' && 'border-warn/30 bg-warn/5 text-warn',
                h.tone === 'ok' && 'border-ok/25 bg-ok/5 text-muted-foreground',
                !h.tone && 'border-border bg-muted/20 text-muted-foreground',
              )}
            >
              <div className={cn('font-semibold', h.tone === 'ok' && 'text-ok')}>{h.title}</div>
              <div className="mt-0.5">{h.text}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

function AcquisitionLinks({ acc, acq }: { acc: string; acq: Acquisition }) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-[11px]">
      {acq.view_md && <a className="text-accent hover:underline" href={api.tgDumpFileUrl(acc, acq.acquisition_id, 'md')} target="_blank" rel="noreferrer"><FileText size={12} className="inline" /> md</a>}
      {acq.result && <a className="text-accent hover:underline" href={api.tgDumpFileUrl(acc, acq.acquisition_id, 'json')} target="_blank" rel="noreferrer"><FileJson size={12} className="inline" /> json</a>}
      {acq.view_html && <a className="text-accent hover:underline" href={api.tgDumpFileUrl(acc, acq.acquisition_id, 'html')} target="_blank" rel="noreferrer"><Radar size={12} className="inline" /> 视图</a>}
      {acq.acquisition_id && <a className="text-accent hover:underline" href={api.tgAcquisitionExportUrl(acc, acq.acquisition_id)} target="_blank" rel="noreferrer"><Download size={12} className="inline" /> zip</a>}
    </div>
  )
}

export default function TelegramManager() {
  const navigate = useNavigate()
  const [routeParams] = useSearchParams()
  const routedAccount = routeParams.get('account') || ''
  const [accs, setAccs] = useState<Account[]>([])
  const [cases, setCases] = useState<TgCase[]>([])
  const [jobs, setJobs] = useState<Record<string, Job>>({})
  const [busy, setBusy] = useState('')
  const [msg, setMsg] = useState('')
  const [forms, setForms] = useState<Record<string, Selection>>({})
  const [showAdvanced, setShowAdvanced] = useState<Record<string, boolean>>({})
  const [showHistory, setShowHistory] = useState<Record<string, boolean>>({})
  const [dialogPreviews, setDialogPreviews] = useState<Record<string, { dialogs: DialogPreview[]; scanned?: number; matched?: number; errors?: any[] }>>({})
  const [previewBusy, setPreviewBusy] = useState<Record<string, boolean>>({})
  const [previewModalAccount, setPreviewModalAccount] = useState('')
  const [previewSearch, setPreviewSearch] = useState<Record<string, string>>({})
  const [previewScope, setPreviewScope] = useState<Record<string, string>>({})
  const [activeAccount, setActiveAccount] = useState('')
  const [activeCaseId, setActiveCaseId] = useState(routeParams.get('case') || 'unassigned')
  const [activeFlowStep, setActiveFlowStep] = useState<'case' | 'login' | 'accounts' | 'tasks'>(routedAccount?'login':'case')
  const [caseMode, setCaseMode] = useState<'existing' | 'new'>('existing')
  const [accountMode, setAccountMode] = useState<'existing' | 'new'>('new')
  const [caseTitleInput, setCaseTitleInput] = useState('')
  const [caseSavePath, setCaseSavePath] = useState('')
  const [pathPickerOpen, setPathPickerOpen] = useState(false)
  const [pathPicker, setPathPicker] = useState<any>(null)
  const [pathPickerBusy, setPathPickerBusy] = useState(false)
  const [newDirName, setNewDirName] = useState('')

  const [name, setName] = useState('')
  const [authAccount,setAuthAccount] = useState(routedAccount)
  const [qrAccount,setQrAccount] = useState(routedAccount)
  const draftAccounts = useRef<Record<string,string>>({})
  const [dc, setDc] = useState(2)
  const [imcase, setImcase] = useState('')
  const [authkey, setAuthkey] = useState('')
  const [phone, setPhone] = useState('')
  const [code, setCode] = useState('')
  const [pwd, setPwd] = useState('')
  const [needPwd, setNeedPwd] = useState(false)
  const [phoneSendInfo, setPhoneSendInfo] = useState<any>(null)
  const [phoneError, setPhoneError] = useState('')
  const [qrName, setQrName] = useState('')
  const [qr, setQr] = useState<any>(null)
  const [qrPwd, setQrPwd] = useState('')
  const [qrTick, setQrTick] = useState(0)

  const activeCase = useMemo(
    () => cases.find(c => c.case_id === activeCaseId) || cases[0],
    [cases, activeCaseId],
  )
  const currentCaseId = activeCase?.case_id || activeCaseId || 'unassigned'
  const currentSavePath = caseSavePath.trim()
  const isActiveJob = (j?: Job | null) => !!j && !['done', 'error', 'cancelled', 'missing'].includes(j.status)
  const mergeJobRows = (rows: Job[] | null | undefined) => {
    if (!Array.isArray(rows)) return
    setJobs(prev => {
      const next = { ...prev }
      for (const row of rows) {
        if (row?.job_id) next[row.job_id] = row
      }
      return next
    })
  }

  const load = async () => {
    const [rows, caseRows, jobRows] = await Promise.all([
      api.tgAccounts(),
      api.tgCases(),
      api.tgJobs().catch(() => []),
    ])
    setAccs(rows || [])
    const selected = rows?.find((a:Account)=>a.account_id===routedAccount)
    if(selected){setName(selected.display_name||selected.name);setQrName(selected.display_name||selected.name);setActiveCaseId(selected.case_id||'unassigned');setActiveAccount(selected.name)}
    setCases(caseRows || [])
    mergeJobRows(jobRows)
    setActiveCaseId(prev => prev || caseRows?.[0]?.case_id || 'unassigned')
    if (!caseSavePath && caseRows?.[0]?.save_path) setCaseSavePath(caseRows[0].save_path)
    setActiveAccount(prev => prev || rows?.[0]?.name || '')
    setForms(prev => {
      const next = { ...prev }
      for (const row of rows || []) {
        if (!next[row.name]) next[row.name] = defaultSelection()
      }
      return next
    })
    setShowAdvanced(prev => {
      const next = { ...prev }
      for (const row of rows || []) {
        if (typeof next[row.name] !== 'boolean') next[row.name] = false
      }
      return next
    })
    setShowHistory(prev => {
      const next = { ...prev }
      for (const row of rows || []) {
        if (typeof next[row.name] !== 'boolean') next[row.name] = false
      }
      return next
    })
  }

  const refreshJob = async (jobId: string) => {
    const cur = await api.tgJobStatus(jobId,jobs[jobId]?.name||'')
    setJobs(prev => ({ ...prev, [jobId]: cur }))
    return cur
  }

  const reserve = async (label:string) => {
    if(routedAccount){const selected=accs.find(a=>a.account_id===routedAccount);if(!selected||selected.case_id!==currentCaseId)throw new Error('请回到账号中心选择当前案件的账号');return routedAccount}
    const key=JSON.stringify([currentCaseId,label.trim()])
    if(!draftAccounts.current[key]){const row=await api.tgCreateAccount(currentCaseId,label);draftAccounts.current[key]=row.account_id}
    return draftAccounts.current[key]
  }
  const startQr = () => {
    if (!qrName.trim()) return
    setQrPwd('')
    setQr({state:'starting'})
    reserve(qrName).then(ref=>{setQrAccount(ref);return api.tgQrStart(ref, currentCaseId, '')}).then(setQr).catch((e: any) => {setQr(null);setMsg(`二维码启动失败: ${e}`)})
  }

  useEffect(() => {
    load().catch(() => {})
  }, [])

  useEffect(() => {
    if (!qr || ['done', 'error', 'expired', 'none'].includes(qr.state)) return
    const t = setInterval(() => {
      if(!qrAccount)return
      api.tgQrStatus(qrAccount).then((s: any) => {
        setQr(s)
        setQrTick(x => x + 1)
        if (s.state === 'done') load().catch(() => {})
      }).catch(() => {})
    }, qr.url ? 2500 : 900)
    return () => clearInterval(t)
  }, [qr?.state, qrAccount])

  useEffect(() => {
    const t = setInterval(() => {
      const active = Object.values(jobs).filter(j => isActiveJob(j))
      if (!active.length) return
      active.forEach(j => refreshJob(j.job_id).catch(() => {}))
    }, 1200)
    return () => clearInterval(t)
  }, [jobs])

  useEffect(() => {
    const refreshAllJobs = () => api.tgJobs().then(mergeJobRows).catch(() => {})
    refreshAllJobs()
    const t = setInterval(refreshAllJobs, 2500)
    return () => clearInterval(t)
  }, [])

  const run = (p: Promise<any>, tag: string) => {
    setBusy(tag)
    setMsg('')
    p.then((r: any) => {
      setMsg(JSON.stringify(r).slice(0, 240))
      load().catch(() => {})
      return r
    }).catch((e: any) => setMsg(`错误: ${e}`)).finally(() => setBusy(''))
  }

  const makeCaseId = () => {
    const d = new Date()
    const pad = (n: number) => String(n).padStart(2, '0')
    return `imcase_${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}_${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`
  }

  const createCase = () => {
    const cid = makeCaseId()
    setBusy('case')
    setMsg('')
    api.tgCreateCase(cid, caseTitleInput.trim(), caseSavePath.trim())
      .then((c: TgCase) => {
        setActiveCaseId(c.case_id)
        setMsg(`案件已登记: ${c.title || c.case_id}`)
        setCaseMode('existing')
        setAccountMode('new')
        setActiveFlowStep('login')
        load().catch(() => {})
      })
      .catch((e: any) => setMsg(`错误: ${e}`))
      .finally(() => setBusy(''))
  }

  const loadPathPicker = (path = '') => {
    setPathPickerBusy(true)
    api.pathPicker(path)
      .then((r: any) => setPathPicker(r))
      .catch((e: any) => setMsg(`目录读取失败: ${e}`))
      .finally(() => setPathPickerBusy(false))
  }

  const openPathPicker = () => {
    setPathPickerOpen(true)
    loadPathPicker(caseSavePath.trim())
  }

  const createPickerDir = () => {
    if (!pathPicker?.current || !newDirName.trim()) return
    setPathPickerBusy(true)
    api.pathPickerMkdir(pathPicker.current, newDirName.trim())
      .then((r: any) => {
        setPathPicker(r)
        setNewDirName('')
      })
      .catch((e: any) => setMsg(`目录创建失败: ${e}`))
      .finally(() => setPathPickerBusy(false))
  }

  const verify = () => {
    if (!code.trim()) {
      setMsg('错误: 请输入 Telegram 返回的验证码')
      return
    }
    setBusy('verify')
    setMsg('')
    api.tgPhoneVerify(authAccount, code, needPwd ? pwd : '')
      .then((r: any) => {
        if (r.need_password) {
          setNeedPwd(true)
          setMsg('该账号开启了二次验证，请输入 2FA 密码后继续')
        } else {
          setNeedPwd(false)
          setPwd('')
          setMsg(JSON.stringify(r).slice(0, 240))
          load().catch(() => {})
        }
      })
      .catch((e: any) => setMsg(`错误: ${e}`))
      .finally(() => setBusy(''))
  }

  const sendPhoneCode = () => {
    const normalizedPhone = normalizeTgPhone(phone)
    const err = validateTgPhone(phone)
    if (err) {
      setPhoneError(err)
      setPhoneSendInfo(null)
      setMsg('')
      return
    }
    setPhone(normalizedPhone)
    setPhoneError('')
    setBusy('send')
    setMsg('')
    setPhoneSendInfo(null)
    reserve(name).then(ref=>{setAuthAccount(ref);return api.tgPhoneSend(ref, normalizedPhone, currentCaseId, '')})
      .then((r: any) => {
        setPhoneSendInfo(r)
        setMsg('')
      })
      .catch((e: any) => setMsg(`错误: ${e}`))
      .finally(() => setBusy(''))
  }

  const saveSelection = (account: string, patch: Partial<Selection>) => {
    setForms(prev => ({ ...prev, [account]: { ...(prev[account] || defaultSelection()), ...patch } }))
  }

  const setSelectionGroup = (account: string, field: 'dialog_types' | 'media_types', ids: readonly string[], enabled: boolean) => {
    const defaults = field === 'dialog_types' ? DIALOG_TYPES : MEDIA_TYPES
    const cur = new Set<string>((forms[account]?.[field] as string[] | undefined) ?? defaults)
    ids.forEach(id => enabled ? cur.add(id) : cur.delete(id))
    saveSelection(account, { [field]: [...cur] } as Partial<Selection>)
  }

  const buildSelectionPayload = (account: string) => {
    const sel = forms[account] || defaultSelection()
    return {
      include_profile: sel.include_profile,
      include_entity_details: sel.include_entity_details,
      include_profile_photos: sel.include_profile_photos,
      include_contacts: sel.include_contacts,
      include_dialogs: sel.include_dialogs,
      include_messages: sel.include_messages,
      include_group_members: sel.include_group_members,
      include_forum_topics: sel.include_forum_topics,
      include_referenced_messages: sel.include_referenced_messages,
      include_album_groups: sel.include_album_groups,
      include_media_details: sel.include_media_details,
      include_admin_log: sel.include_admin_log,
      include_join_requests: sel.include_join_requests,
      include_invite_history: sel.include_invite_history,
      include_group_member_management: sel.include_group_member_management,
      include_group_calls: sel.include_group_calls,
      include_scheduled_messages: sel.include_scheduled_messages,
      include_drafts: sel.include_drafts,
      include_dialog_folders: sel.include_dialog_folders,
      dialog_types: sel.dialog_types,
      media_types: sel.media_types,
      dialog_limit: sel.dialog_limit,
      msg_limit: sel.msg_limit,
      media_cap: sel.media_cap,
      profile_photo_limit: sel.profile_photo_limit,
      forum_topic_limit: sel.forum_topic_limit,
      forum_reply_limit: sel.forum_reply_limit,
      reference_limit: sel.reference_limit,
      admin_log_limit: sel.admin_log_limit,
      join_request_limit: sel.join_request_limit,
      invite_limit: sel.invite_limit,
      invite_importer_limit: sel.invite_importer_limit,
      group_call_participant_limit: sel.group_call_participant_limit,
      dialog_ids: sel.dialog_ids.split(',').map(s => Number(s.trim())).filter(n => Number.isSafeInteger(n) && n !== 0),
      date_from: sel.date_from,
      date_to: sel.date_to,
      dialog_workers: sel.dialog_workers,
      media_workers: sel.media_workers,
      resume_from_cursor: sel.resume_from_cursor,
      update_cursors: sel.update_cursors,
      max_flood_wait_seconds: sel.max_flood_wait_seconds,
    }
  }

  const previewDialogs = (account: string) => {
    setPreviewModalAccount(account)
    setPreviewBusy(prev => ({ ...prev, [account]: true }))
    setMsg('')
    api.tgDialogPreview(account, { ...buildSelectionPayload(account), preview_msg_limit: 1 })
      .then((r: any) => {
        setDialogPreviews(prev => ({ ...prev, [account]: r }))
        setMsg(`预览完成: ${r.matched || 0}/${r.scanned || 0} 个会话匹配当前范围`)
      })
      .catch((e: any) => setMsg(`预览失败: ${e}`))
      .finally(() => setPreviewBusy(prev => ({ ...prev, [account]: false })))
  }

  const togglePreviewDialog = (account: string, id: number) => {
    const sel = forms[account] || defaultSelection()
    const cur = new Set(sel.dialog_ids.split(',').map(s => Number(s.trim())).filter(n => Number.isSafeInteger(n) && n !== 0))
    if (cur.has(id)) cur.delete(id)
    else cur.add(id)
    saveSelection(account, { dialog_ids: Array.from(cur).join(',') })
  }

  const selectedDialogIds = (account: string) => {
    const sel = forms[account] || defaultSelection()
    return sel.dialog_ids.split(',').map(s => Number(s.trim())).filter(n => Number.isSafeInteger(n) && n !== 0)
  }

  const setPreviewDialogSelection = (account: string, rows: DialogPreview[], enabled: boolean) => {
    const cur = new Set(selectedDialogIds(account))
    rows.forEach(r => enabled ? cur.add(r.id) : cur.delete(r.id))
    saveSelection(account, { dialog_ids: Array.from(cur).join(',') })
  }

  const applyAllPreviewDialogs = (account: string) => {
    const rows = dialogPreviews[account]?.dialogs || []
    setPreviewDialogSelection(account, rows, true)
  }

  const clearPreviewDialogs = (account: string) => saveSelection(account, { dialog_ids: '' })

  const rowMatchesDialogGroup = (row: DialogPreview, group: typeof DIALOG_TYPE_GROUPS[number]) => {
    const ids = new Set(group.items.map(([id]) => id))
    const tags = new Set([row.dialog_type, ...(row.dialog_type_tags || [])].filter(Boolean) as string[])
    return [...tags].some(tag => ids.has(tag))
  }

  const previewOtherRows = (rows: DialogPreview[]) => {
    return rows.filter(row => !DIALOG_TYPE_GROUPS.some(group => rowMatchesDialogGroup(row, group)))
  }

  const filteredPreviewRows = (account: string) => {
    const allRows = dialogPreviews[account]?.dialogs || []
    const selected = new Set(selectedDialogIds(account))
    const scope = previewScope[account] || 'all'
    let rows = allRows
    if (scope === 'selected') {
      rows = rows.filter(row => selected.has(row.id))
    } else if (scope === 'other') {
      rows = previewOtherRows(rows)
    } else if (scope.startsWith('group:')) {
      const title = scope.slice('group:'.length)
      const group = DIALOG_TYPE_GROUPS.find(g => g.title === title)
      if (group) rows = rows.filter(row => rowMatchesDialogGroup(row, group))
    }
    const q = (previewSearch[account] || '').trim().toLowerCase()
    if (q) {
      rows = rows.filter(row => [
        row.name,
        String(row.id),
        row.dialog_type_label,
        ...(row.dialog_type_tag_labels || []),
        row.latest_date,
        row.latest_text,
      ].filter(Boolean).join(' ').toLowerCase().includes(q))
    }
    return rows
  }

  const previewGroups = (account: string, sourceRows?: DialogPreview[]) => {
    const rows = sourceRows || dialogPreviews[account]?.dialogs || []
    const used = new Set<number>()
    const groups = DIALOG_TYPE_GROUPS.map(group => {
      const groupRows = rows.filter(row => rowMatchesDialogGroup(row, group))
      groupRows.forEach(row => used.add(row.id))
      return { title: group.title, rows: groupRows }
    }).filter(group => group.rows.length)
    const otherRows = rows.filter(row => !used.has(row.id))
    if (otherRows.length) groups.push({ title: '其他', rows: otherRows })
    return groups
  }

  const startAcquisition = (account: string) => {
    const payload = buildSelectionPayload(account)
    setBusy(`acq-${account}`)
    setMsg('')
    api.tgStartAcquisition(account, payload).then((job: Job) => {
      setJobs(prev => ({ ...prev, [job.job_id]: job }))
      setActiveFlowStep('tasks')
      setMsg((job as any).duplicate_of ? `该账号已有采集任务进行中，已定位到任务: ${job.job_id}` : `任务已启动: ${job.job_id}`)
      load().catch(() => {})
    }).catch((e: any) => setMsg(`错误: ${e}`)).finally(() => setBusy(''))
  }

  const mediaBadge = (m: string) => (
    <button
      key={m}
      type="button"
      onClick={() => {
        const cur = new Set(forms[activeAccount]?.media_types || MEDIA_TYPES)
        if (cur.has(m)) cur.delete(m)
        else cur.add(m)
        saveSelection(activeAccount, { media_types: [...cur] })
      }}
      className={cn(
        'rounded-full border px-2 py-1 text-[11px] transition',
        (forms[activeAccount]?.media_types || MEDIA_TYPES).includes(m)
          ? 'border-accent/40 bg-accent/10 text-accent'
          : 'border-border bg-background text-muted-foreground'
      )}
    >
      {MEDIA_LABELS[m] || m}
    </button>
  )

  const dialogTypeBadge = (id: string, label: string) => {
    const selected = forms[activeAccount]?.dialog_types || DIALOG_TYPES
    const checked = selected.includes(id)
    return (
      <button
        key={id}
        type="button"
        onClick={() => {
          const cur = new Set(forms[activeAccount]?.dialog_types || DIALOG_TYPES)
          if (cur.has(id)) cur.delete(id)
          else cur.add(id)
          saveSelection(activeAccount, { dialog_types: [...cur] })
        }}
        className={cn(
          'rounded-full border px-2 py-1 text-[11px] transition',
          checked
            ? 'border-accent/40 bg-accent/10 text-accent'
            : 'border-border bg-background text-muted-foreground'
        )}
      >
        {label}
      </button>
    )
  }

  const activeJobs = useMemo(
    () => Object.values(jobs).filter(j => isActiveJob(j)),
    [jobs],
  )
  const directoryCases = useMemo<TgCase[]>(
    () => cases.length ? cases : [{
      case_id: 'unassigned',
      title: '未归档案件',
      root: '',
      accounts: accs,
      account_count: accs.length,
      acquisition_count: accs.reduce((n, a) => n + (a.acquisitions?.length || 0), 0),
    }],
    [cases, accs],
  )
  const currentCaseAccounts = useMemo(() => {
    const fromCase = cases.find(c => c.case_id === currentCaseId)?.accounts
    if (fromCase?.length) return fromCase
    return accs.filter(a => (a.case_id || 'unassigned') === currentCaseId || (!a.case_id && currentCaseId === 'unassigned'))
  }, [cases, accs, currentCaseId])
  const activeDirectoryCase = useMemo<TgCase>(() => {
    const found = cases.find(c => c.case_id === currentCaseId)
    if (found) return found
    return {
      case_id: currentCaseId,
      title: currentCaseId === 'unassigned' ? '未归档案件' : currentCaseId,
      root: '',
      accounts: currentCaseAccounts,
      account_count: currentCaseAccounts.length,
      acquisition_count: currentCaseAccounts.reduce((n, a) => n + (a.acquisitions?.length || 0), 0),
    }
  }, [cases, currentCaseId, currentCaseAccounts])

  return (
    <div className="max-w-none">
      <div className="grid grid-cols-[200px_minmax(0,1fr)] gap-4 items-start xl:grid-cols-[220px_minmax(0,1fr)]">
        <aside className="sticky top-20 space-y-3">
          <div className="rounded-[1.35rem] border border-border/80 bg-card/85 p-2.5 shadow-md shadow-sky-950/5 backdrop-blur">
            <div className="mb-2 px-2 pt-1 text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground">TG 工作台</div>
            <button className="group relative w-full overflow-hidden rounded-2xl border border-accent/35 bg-gradient-to-br from-sky-50 via-accent/10 to-background px-3 py-3.5 text-left shadow-sm dark:from-sky-950/25 dark:via-accent/10">
              <span className="absolute inset-y-3 left-0 w-1 rounded-r-full bg-accent" />
              <div className="flex items-start gap-3">
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-accent text-white shadow-sm">
                  <KeyRound size={16} />
                </span>
                <span className="min-w-0">
                  <span className="block text-sm font-semibold text-accent">账号采集封存</span>
                  <span className="mt-1 block text-[11px] leading-relaxed text-muted-foreground">联网验真、选择字段、生成封存批次</span>
                </span>
              </div>
            </button>
            <button onClick={() => navigate('/telegram/data')} className="group mt-2 w-full overflow-hidden rounded-2xl border border-transparent px-3 py-3.5 text-left transition hover:border-accent/25 hover:bg-gradient-to-br hover:from-muted/70 hover:to-background hover:shadow-sm">
              <div className="flex items-start gap-3">
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-muted text-muted-foreground transition group-hover:bg-accent/12 group-hover:text-accent">
                  <Database size={16} />
                </span>
                <span className="min-w-0">
                  <span className="block text-sm font-semibold">已下载数据</span>
                  <span className="mt-1 block text-[11px] leading-relaxed text-muted-foreground">离线查看、增量更新、批次与分析</span>
                </span>
              </div>
            </button>
          </div>

          <div className="rounded-[1.35rem] border border-border/80 bg-card/90 p-3 shadow-md shadow-sky-950/5 backdrop-blur">
            <div className="mb-3 rounded-2xl bg-gradient-to-br from-muted/70 to-background px-3 py-3">
              <div className="flex items-center gap-2 text-xs font-semibold">
                <Radar size={14} className="text-accent" />
                采集流程
              </div>
              <div className="mt-1 text-[10px] leading-relaxed text-muted-foreground">按司法取证链路逐步固定案件、账号、范围与封存任务。</div>
            </div>
            <div className="space-y-1.5">
              {[
                ['case', '1', '案件目录', `当前 ${activeDirectoryCase.title || currentCaseId}`],
                ['login', '2', '账号选择', '新增入案 / 历史再采'],
                ['accounts', '3', '范围采集', `${currentCaseAccounts.length} 个账号可配置`],
                ['tasks', '4', '进度封存', `${activeJobs.length} 个任务进行中`],
              ].map(([id, no, title, desc], idx, arr) => (
                <button
                  key={id}
                  onClick={() => setActiveFlowStep(id as typeof activeFlowStep)}
                  className={cn(
                    'relative w-full rounded-2xl border px-3 py-3 text-left transition',
                    activeFlowStep === id
                      ? 'border-accent/45 bg-gradient-to-r from-accent/15 via-sky-50 to-background text-accent shadow-sm dark:from-accent/15 dark:via-sky-950/20'
                      : 'border-transparent text-muted-foreground hover:border-accent/25 hover:bg-muted/45 hover:text-foreground'
                  )}
                >
                  <div className="flex items-start gap-3">
                    {idx < arr.length - 1 && <span className="absolute left-[25px] top-11 h-5 w-px bg-border/80" />}
                    <span className={cn(
                      'mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-full border text-[11px] font-bold shadow-sm transition',
                      activeFlowStep === id ? 'border-accent bg-accent text-white' : 'border-border bg-background text-muted-foreground'
                    )}>{no}</span>
                    <span className="min-w-0">
                      <span className={cn('block text-sm font-semibold', activeFlowStep === id ? 'text-accent' : 'text-foreground')}>{title}</span>
                      <span className="mt-1 block truncate text-[11px] text-muted-foreground">{desc}</span>
                    </span>
                  </div>
                </button>
              ))}
            </div>
          </div>
        </aside>

        <div className="space-y-5 min-w-0">
          <div className="flex items-center gap-3">
          <div className="grid place-items-center w-9 h-9 rounded-lg bg-accent/15 text-accent"><Send size={18} /></div>
          <div>
          <h1 className="text-lg font-semibold">Telegram 账号采集封存</h1>
          <p className="text-xs text-muted-foreground">每个账号独立空间 · 每次提取独立封存 · 支持字段选择与进度回传</p>
          </div>
        </div>

      <div className="rounded-lg border border-warn/30 bg-warn/5 p-3 text-xs text-muted-foreground flex gap-2">
        <ShieldAlert size={15} className="text-warn shrink-0 mt-0.5" />
        <span>仅限授权取证。连接 Telegram 服务器会更新在线状态并可能触发登录通知，且采集结果按账号空间和 acquisition 独立封存。</span>
      </div>

	      {activeFlowStep === 'case' && <Card className="overflow-hidden border-border/80 shadow-md shadow-sky-950/5">
	        <CardContent className="pt-0 px-0">
	          <div className="border-b border-border/70 bg-gradient-to-r from-sky-50 via-background to-background p-5 dark:from-sky-950/20">
	            <div className="flex flex-wrap items-start justify-between gap-3">
	              <div className="flex items-start gap-3">
	                <div className="grid h-11 w-11 shrink-0 place-items-center rounded-2xl bg-accent text-white shadow-sm">
	                  <FolderOpen size={20} />
	                </div>
	                <div>
	                  <div className="text-base font-semibold">案件目录</div>
	                  <div className="mt-1 text-xs text-muted-foreground">先固定案件容器；一个案件可登记多个 Telegram 账号，也可对历史账号重复生成新的封存批次。</div>
	                </div>
	              </div>
	              <Badge variant="outline" className="bg-background/80">当前：{activeDirectoryCase.title || currentCaseId}</Badge>
	            </div>
	          </div>
	          <div className="space-y-3 p-4">
	          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
	            <StepMetric icon={UserCheck} label="案件账号" value={currentCaseAccounts.length} hint="当前案件下已登记的 TG 账号数" />
	            <StepMetric icon={FileJson} label="封存批次" value={currentCaseAccounts.reduce((n, a) => n + (a.acquisitions?.length || 0), 0)} hint="历史 acquisition 批次数" />
	            <StepMetric icon={KeyRound} label="当前模式" value={caseMode === 'existing' ? '使用已有案件' : '新建案件'} hint="案件与账号采集范围先隔离" />
	          </div>
		          <div className="space-y-2">
		            <div className="flex items-center gap-2 text-xs font-semibold">
		              <FolderOpen size={14} className="text-accent" />
		              案件入口方式
		            </div>
		            <div className="grid gap-2 rounded-[1.2rem] border border-border/80 bg-gradient-to-br from-muted/35 to-background p-2 md:max-w-2xl md:grid-cols-2">
		            <button
		              type="button"
		              onClick={() => setCaseMode('existing')}
		              className={cn(
		                'group rounded-2xl border px-4 py-3 text-left transition',
		                caseMode === 'existing'
		                  ? 'border-accent/45 bg-accent text-white shadow-sm'
		                  : 'border-transparent bg-background/70 text-muted-foreground hover:border-accent/25 hover:bg-background'
		              )}
		            >
		              <div className="flex items-start gap-3">
		                <span className={cn(
		                  'grid h-8 w-8 shrink-0 place-items-center rounded-xl border',
		                  caseMode === 'existing' ? 'border-white/25 bg-white/18' : 'border-border bg-muted/50 text-accent'
		                )}>
		                  <Database size={15} />
		                </span>
		                <span className="min-w-0">
		                  <span className="block text-sm font-semibold">使用已有案件</span>
		                  <span className={cn('mt-1 block text-[11px] leading-relaxed', caseMode === 'existing' ? 'text-white/80' : 'text-muted-foreground')}>继续为已有案件添加账号，或对历史账号再次采集。</span>
		                </span>
		              </div>
		            </button>
		            <button
		              type="button"
              onClick={() => {
                setCaseMode('new')
                setCaseTitleInput('')
                setCaseSavePath('')
		              }}
		              className={cn(
		                'group rounded-2xl border px-4 py-3 text-left transition',
		                caseMode === 'new'
		                  ? 'border-accent/45 bg-accent text-white shadow-sm'
		                  : 'border-transparent bg-background/70 text-muted-foreground hover:border-accent/25 hover:bg-background'
		              )}
		            >
		              <div className="flex items-start gap-3">
		                <span className={cn(
		                  'grid h-8 w-8 shrink-0 place-items-center rounded-xl border',
		                  caseMode === 'new' ? 'border-white/25 bg-white/18' : 'border-border bg-muted/50 text-accent'
		                )}>
		                  <FolderOpen size={15} />
		                </span>
		                <span className="min-w-0">
		                  <span className="block text-sm font-semibold">新建案件</span>
		                  <span className={cn('mt-1 block text-[11px] leading-relaxed', caseMode === 'new' ? 'text-white/80' : 'text-muted-foreground')}>建立新的案件空间，并绑定默认或自定义保存目录。</span>
		                </span>
		              </div>
		            </button>
		            </div>
		          </div>

	          {caseMode === 'existing' ? (
	            <div className="rounded-2xl border border-border/80 bg-background/75 p-4 shadow-sm space-y-3">
	              <label className="flex flex-col gap-1 text-xs">
	                <span className="font-medium text-foreground">选择已有案件</span>
	                <select
	                  value={currentCaseId}
                  onChange={e => {
                    const cid = e.target.value
                    setActiveCaseId(cid)
                    const c = cases.find(x => x.case_id === cid)
                    setCaseTitleInput(c?.title || '')
                    setCaseSavePath(c?.save_path || '')
                  }}
	                  className="rounded-xl border border-border bg-background px-3 py-2 text-sm outline-none focus:border-accent/50"
	                >
                  {cases.length === 0 && <option value="unassigned">unassigned</option>}
                  {cases.map(c => <option key={c.case_id} value={c.case_id}>{c.title || c.case_id}</option>)}
                </select>
              </label>
	              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-muted/20 px-3 py-3 text-[11px] text-muted-foreground">
	                <div className="min-w-0">
	                  <div className="font-medium text-foreground">{activeDirectoryCase.title || currentCaseId}</div>
	                  <div className="mt-1 truncate">保存路径：{activeCase?.root || '默认案件目录'}</div>
	                </div>
	                <Button className="text-xs" onClick={() => { setAccountMode('new'); setActiveFlowStep('login') }}>
	                  进入账号选择（新增/再采）
	                </Button>
	              </div>
	            </div>
	          ) : (
	            <div className="rounded-2xl border border-border/80 bg-background/75 p-4 shadow-sm space-y-3">
	              <div className="grid grid-cols-1 gap-2 xl:grid-cols-[minmax(0,1fr)_180px]">
	                <Field label="案件名称" value={caseTitleInput} onChange={setCaseTitleInput} ph="某案 Telegram 取证" />
                <div className="flex items-end">
                  <Button className="w-full text-xs" disabled={!!busy} onClick={createCase}>
                    {busy === 'case' ? <Loader2 size={14} className="animate-spin" /> : <FolderOpen size={14} />}
                    新建案件
                  </Button>
                </div>
              </div>
              <div className="space-y-2">
                <label className="flex flex-col gap-1 text-xs">
                  <span className="text-muted-foreground">保存路径（留空=默认案件目录）</span>
                  <div className="flex gap-2">
                    <input
                      value={caseSavePath}
                      onChange={e => setCaseSavePath(e.target.value)}
                      placeholder="默认 work/tg_accounts/cases/<案件名称>"
                      className="min-w-0 flex-1 rounded-md border border-border bg-background px-2.5 py-1.5 text-sm outline-none focus:border-accent/50"
                    />
                    <Button type="button" variant="outline" className="shrink-0 text-xs" onClick={openPathPicker}>
                      <FolderOpen size={13} />选择目录
                    </Button>
                  </div>
                </label>
                {pathPickerOpen && (
                  <div className="rounded-xl border border-border bg-background/80 p-3 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="min-w-0">
                        <div className="text-xs font-medium">服务器目录选择</div>
                        <div className="truncate text-[11px] text-muted-foreground">{pathPicker?.current || '正在读取目录...'}</div>
                      </div>
                      <div className="flex gap-1.5">
                        <Button type="button" variant="outline" className="text-xs" disabled={!pathPicker?.current} onClick={() => setCaseSavePath(pathPicker.current)}>
                          使用当前目录
                        </Button>
                        <Button type="button" variant="outline" className="text-xs" onClick={() => setPathPickerOpen(false)}>
                          关闭
                        </Button>
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {(pathPicker?.roots || []).map((r: any) => (
                        <button key={r.path} type="button" className="rounded-full border border-border px-2 py-1 text-[11px] hover:border-accent/40 hover:text-accent" onClick={() => loadPathPicker(r.path)}>
                          {r.label}
                        </button>
                      ))}
                      {pathPicker?.parent && (
                        <button type="button" className="rounded-full border border-border px-2 py-1 text-[11px] hover:border-accent/40 hover:text-accent" onClick={() => loadPathPicker(pathPicker.parent)}>
                          上一级
                        </button>
                      )}
                    </div>
                    <div className="grid max-h-56 grid-cols-1 gap-1 overflow-auto rounded-lg border border-border bg-muted/20 p-2 md:grid-cols-2 xl:grid-cols-3">
                      {pathPickerBusy && <div className="col-span-full py-3 text-center text-xs text-muted-foreground"><Loader2 size={14} className="inline animate-spin" /> 读取中...</div>}
                      {!pathPickerBusy && (pathPicker?.dirs || []).map((d: any) => (
                        <button key={d.path} type="button" className="truncate rounded-md px-2 py-1.5 text-left text-xs hover:bg-accent/10 hover:text-accent" onClick={() => loadPathPicker(d.path)}>
                          📁 {d.name}
                        </button>
                      ))}
                      {!pathPickerBusy && !(pathPicker?.dirs || []).length && <div className="col-span-full py-3 text-center text-xs text-muted-foreground">当前目录没有可选子目录</div>}
                    </div>
                    <div className="flex gap-2">
                      <input
                        value={newDirName}
                        onChange={e => setNewDirName(e.target.value)}
                        placeholder="新建子目录名称"
                        className="min-w-0 flex-1 rounded-md border border-border bg-background px-2.5 py-1.5 text-sm outline-none focus:border-accent/50"
                      />
                      <Button type="button" variant="outline" className="shrink-0 text-xs" disabled={pathPickerBusy || !newDirName.trim()} onClick={createPickerDir}>
                        新建目录
                      </Button>
                    </div>
                    <div className="text-[11px] text-muted-foreground">选择的是后端服务器目录；浏览范围受限于项目允许目录，特殊路径仍可手动填写。</div>
                  </div>
                )}
              </div>
            </div>
          )}
	          <div className="rounded-2xl border border-dashed border-accent/25 bg-accent/5 px-4 py-3 text-[11px] text-muted-foreground">
	            <div className="mb-1 flex items-center gap-1.5 font-medium text-foreground"><FolderOpen size={13} className="text-accent" />证据目录层级</div>
	            案件 <span className="text-foreground">{currentCaseId}</span> / TG账号 / 授权凭据与 intake / acquisition 封存批次 / result、manifest、signature、media。
	          </div>
          </div>
        </CardContent>
      </Card>}

      {activeFlowStep === 'tasks' && (
        <Card className="overflow-hidden border-border/80 shadow-sm">
          <CardContent className="pt-0 px-0">
            <div className="border-b border-border/70 bg-gradient-to-r from-sky-50 via-background to-background p-4 dark:from-sky-950/20">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2 text-sm font-semibold"><Database size={16} className="text-accent" />进行中的取证任务</div>
                  <div className="mt-1 text-xs text-muted-foreground">展示当前 acquisition 的会话处理进度、状态与已耗时。</div>
                </div>
                <Badge variant="outline" className="bg-background/80">{activeJobs.length} 任务</Badge>
              </div>
            </div>
            <div className="space-y-2 p-4">
            {activeJobs.length > 0 ? <div className="space-y-2">
              {activeJobs.map(job => (
                <div key={job.job_id} className="rounded-xl border border-border/80 bg-gradient-to-br from-white via-background to-sky-50/40 p-3.5 shadow-sm dark:from-background dark:via-background dark:to-sky-950/10 space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-start gap-3">
                      <div className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-accent/12 text-accent ring-1 ring-accent/15">
                        <Database size={18} />
                      </div>
                      <div className="min-w-0">
                        <div className="text-sm font-semibold truncate">{job.display_name||job.name}</div>
                        <div className="mt-0.5 text-[11px] text-muted-foreground break-all">{job.job_id} · {job.phase || 'queued'}</div>
                        <div className="mt-1 text-[11px] text-muted-foreground">已耗时 {fmtDuration(jobElapsedSeconds(job))}</div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge variant="outline" className="bg-background/80">{job.status}</Badge>
                      <Button variant="outline" className="text-xs" onClick={() => api.tgJobCancel(job.job_id,job.name).then((j: any) => setJobs(prev => ({ ...prev, [job.job_id]: j })))}><Square size={12} />取消</Button>
                    </div>
                  </div>
                  <ProgressBar job={job} />
                  <JobDetailPanel job={job} />
                </div>
              ))}
            </div> : <div className="rounded-lg border border-border bg-muted/20 p-4 text-sm text-muted-foreground">当前没有进行中的采集任务。完成账号选择后，在“范围采集”步骤中配置并启动封存。</div>}
            </div>
          </CardContent>
        </Card>
      )}

      {activeFlowStep === 'login' && (
      <div className="space-y-2">
        <div className="rounded-xl border border-border/80 bg-gradient-to-r from-sky-50 via-background to-background p-4 shadow-sm dark:from-sky-950/20">
          <div className="text-sm font-semibold flex items-center gap-2"><KeyRound size={16} className="text-accent" />账号选择 / 添加或再次采集</div>
          <div className="mt-1 text-xs text-muted-foreground">同一案件可登记多个 TG 账号；历史账号可直接进入范围配置再次生成封存批次。</div>
        </div>
        <div className="grid max-w-lg grid-cols-2 gap-2 rounded-xl border border-border bg-muted/20 p-1">
          <button
            type="button"
            onClick={() => setAccountMode('new')}
            className={cn(
              'rounded-lg px-3 py-2 text-left text-xs transition',
              accountMode === 'new' ? 'bg-accent text-white shadow-sm' : 'text-muted-foreground hover:bg-background'
            )}
          >
            新增账号入案
          </button>
          <button
            type="button"
            onClick={() => setAccountMode('existing')}
            className={cn(
              'rounded-lg px-3 py-2 text-left text-xs transition',
              accountMode === 'existing' ? 'bg-accent text-white shadow-sm' : 'text-muted-foreground hover:bg-background'
            )}
          >
            历史账号再次采集
          </button>
        </div>

        {accountMode === 'existing' ? (
          <Card className="overflow-hidden border-border/80 shadow-sm">
            <CardContent className="pt-0 px-0">
              <div className="border-b border-border/70 bg-gradient-to-r from-sky-50 via-background to-background p-4 dark:from-sky-950/20">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="text-sm font-semibold flex items-center gap-2"><UserCheck size={16} className="text-accent" />历史已登记账号</div>
                  <div className="mt-1 text-xs text-muted-foreground">从当前案件选择已登记 TG 账号，不重新登录，直接进入范围配置并生成新的 acquisition 封存批次。</div>
                </div>
                <Badge variant="outline" className="bg-background/80">{currentCaseAccounts.length} 账号</Badge>
              </div>
              </div>
              {currentCaseAccounts.length ? (
                <div className="grid grid-cols-1 gap-3 p-4 xl:grid-cols-2">
                  {currentCaseAccounts.map(a => (
                    <div key={a.name} className="rounded-xl border border-border/80 bg-gradient-to-br from-white via-background to-sky-50/40 p-3.5 shadow-sm transition hover:border-accent/30 hover:shadow-md dark:from-background dark:via-background dark:to-sky-950/10">
                      <div className="flex items-start justify-between gap-3">
                        <div className="flex min-w-0 items-start gap-3">
                          <div className="grid h-11 w-11 shrink-0 place-items-center rounded-2xl bg-accent/12 text-sm font-semibold text-accent ring-1 ring-accent/15">
                            {tgInitial(accountDisplayName(a))}
                          </div>
                          <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-semibold">{accountDisplayName(a)}</span>
                            <Badge variant={a.verified ? 'default' : 'warn'}>{a.verified ? '已验证' : '待连接'}</Badge>
                            <Badge>{accountSourceLabel(a.source)}</Badge>
                          </div>
                          <div className="mt-1 text-[11px] text-muted-foreground break-all">
                            账号空间：{a.account_id || '未记录'}
                          </div>
                          <div className="mt-0.5 text-[11px] text-muted-foreground">
                            最新封存：{latestAcqLabel(a)}
                          </div>
                          </div>
                        </div>
                        <Button
                          className="shrink-0 text-xs"
                          onClick={() => {
                            setActiveAccount(a.name)
                            setShowAdvanced(prev => ({ ...prev, [a.name]: true }))
                            setActiveFlowStep('accounts')
                          }}
                        >
                          再次采集
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="m-4 rounded-lg border border-border bg-muted/20 p-4 text-sm text-muted-foreground">
                  当前案件还没有历史账号。请选择“新增账号入案”先登记一个 TG 账号。
	                      </div>
		                    )}
		                  </CardContent>
          </Card>
        ) : (
        <>
	      <div className="grid grid-cols-1 gap-3 xl:grid-cols-2 2xl:grid-cols-3">
	        <Card className="overflow-hidden border-border/80 shadow-sm"><CardContent className="p-0">
	          <div className="border-b border-border/70 bg-gradient-to-r from-sky-50 to-background p-3 dark:from-sky-950/20">
	            <div className="flex items-center gap-2 text-sm font-semibold"><KeyRound size={15} className="text-accent" />从缴获数据 (tgnet.dat)</div>
	            <div className="mt-1 text-[11px] text-muted-foreground">适合从设备取证文件恢复授权凭据并直接封存。</div>
	          </div>
	          <div className="space-y-2.5 p-4">
	          <Field label="账号备注" readOnly={!!routedAccount} value={name} onChange={setName} ph="suspect1" />
	          <div className="grid grid-cols-2 gap-2">
	            <Field label="缴获数据目录 / imcase" value={imcase} onChange={setImcase} ph="imcase_xxx" />
            <Field label="DC" value={dc} onChange={(v: string) => setDc(+v || 2)} type="number" />
          </div>
          <Button className="w-full" disabled={!!busy} onClick={() => run(reserve(name).then(ref=>api.tgImportTgnet(ref, dc, imcase, currentCaseId, '')), 'tgnet')}>
            {busy === 'tgnet' ? <Loader2 size={14} className="animate-spin" /> : <KeyRound size={14} />}导入并封存
          </Button>
          <label className="text-[11px] text-muted-foreground flex items-center gap-1.5 cursor-pointer hover:text-foreground border-t border-border pt-2">
	            <input type="file" accept=".ab,.dat" className="hidden" disabled={!!busy}
              onChange={e => { const fl = e.target.files?.[0]; if (fl) run(reserve(name).then(ref=>api.tgImportBackup(ref, dc, fl, currentCaseId, '')), 'backup') }} />
	            📎 或上传 adb backup(.ab) / tgnet.dat
	          </label>
	          </div>
	        </CardContent></Card>
	
	        <Card className="overflow-hidden border-border/80 shadow-sm"><CardContent className="p-0">
	          <div className="border-b border-border/70 bg-gradient-to-r from-violet-50 to-background p-3 dark:from-violet-950/20">
	            <div className="flex items-center gap-2 text-sm font-semibold"><KeyRound size={15} className="text-accent" />直接导入 auth_key</div>
	            <div className="mt-1 text-[11px] text-muted-foreground">适合 Frida dump 或其它授权密钥提取结果。</div>
	          </div>
	          <div className="space-y-2.5 p-4">
	          <Field label="账号备注" readOnly={!!routedAccount} value={name} onChange={setName} ph="suspect1" />
	          <Field label="auth_key (hex, 512字符)" value={authkey} onChange={setAuthkey} ph="来自 Frida dump" />
          <Button className="w-full" disabled={!!busy} onClick={() => run(reserve(name).then(ref=>api.tgImportKey(ref, dc, authkey, currentCaseId, '')), 'key')}>
	            {busy === 'key' ? <Loader2 size={14} className="animate-spin" /> : <KeyRound size={14} />}导入并登记
	          </Button>
	          </div>
	        </CardContent></Card>
	
	        <Card className="overflow-hidden border-border/80 shadow-sm"><CardContent className="p-0">
	          <div className="border-b border-border/70 bg-gradient-to-r from-emerald-50 to-background p-3 dark:from-emerald-950/20">
	            <div className="flex items-center gap-2 text-sm font-semibold"><Smartphone size={15} className="text-accent" />手机号 + 验证码</div>
	            <div className="mt-1 text-[11px] text-muted-foreground">在线登录方式，可能触发 Telegram 应用内通知或风控。</div>
	          </div>
	          <div className="space-y-2.5 p-4">
	          <Field label="账号备注" readOnly={!!routedAccount} value={name} onChange={setName} ph="suspect1" />
          <div className="grid grid-cols-2 gap-2">
            <Field
              label="手机号（国际格式 / E.164）"
              value={phone}
              onChange={(v: string) => {
                setPhone(v)
                if (phoneError) setPhoneError(validateTgPhone(v))
              }}
              ph="+8618666336842"
            />
            <Field label="验证码" value={code} onChange={setCode} />
          </div>
          <div
            className={cn(
              'rounded-md border px-2.5 py-2 text-[11px] leading-relaxed',
              phoneError
                ? 'border-red-300 bg-red-50 text-red-700 dark:border-red-900/70 dark:bg-red-950/30 dark:text-red-200'
                : 'border-border bg-muted/20 text-muted-foreground',
            )}
          >
            {phoneError || '格式要求：必须使用国际 E.164 格式，以 +国家码 开头，例如 +8618666336842；不要填 186... 或 0086...。'}
          </div>
          {needPwd && <Field label="二次验证密码(2FA)" value={pwd} onChange={setPwd} ph="账号开了两步验证" />}
          <div className="flex gap-2">
            <Button variant="outline" className="flex-1 text-xs" disabled={!!busy} onClick={sendPhoneCode}>
              {busy === 'send' ? <Loader2 size={13} className="animate-spin" /> : null}
              {phoneSendInfo ? '重发 / 尝试备用渠道' : '发码'}
            </Button>
            <Button className="flex-1 text-xs" disabled={!!busy} onClick={verify}>{needPwd ? '过二次验证' : '登录'}</Button>
          </div>
          {phoneSendInfo && (() => {
            const advice = tgCodeDeliveryAdvice(phoneSendInfo)
            const blocked = advice.severity === 'blocked'
            return (
              <div
                className={cn(
                  'rounded-lg border p-3 text-xs',
                  blocked
                    ? 'border-red-300 bg-red-50 text-red-800 dark:border-red-900/70 dark:bg-red-950/30 dark:text-red-100'
                    : 'border-amber-300/70 bg-amber-50 text-amber-950 dark:bg-amber-950/20 dark:text-amber-100',
                )}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 font-medium"><ShieldAlert size={13} />{advice.title}</div>
                  <Badge variant="outline" className="bg-background/60">{advice.channel}</Badge>
                </div>
                <div className="mt-2 space-y-1 text-[11px] leading-relaxed">
                  <div>手机号：<span className="font-mono">{phoneSendInfo.phone || phone || '—'}</span></div>
                  <div>本次请求时间：<span className="font-mono">{fmtTgCodeTime(phoneSendInfo.code_sent_at)}</span></div>
                  {phoneSendInfo.login_environment?.environment_id ? (
                    <div>
                      登录环境：<span className="font-mono">{phoneSendInfo.login_environment.environment_id}</span>
                      {phoneSendInfo.login_environment.device_model ? ` / ${phoneSendInfo.login_environment.device_model}` : ''}
                    </div>
                  ) : null}
                  {phoneSendInfo.code_timeout_seconds ? (
                    <div>Telegram 返回有效期：约 {phoneSendInfo.code_timeout_seconds} 秒</div>
                  ) : null}
                  {phoneSendInfo.retry_after ? (
                    <div>建议等待：至少 {phoneSendInfo.retry_after} 秒后再试</div>
                  ) : null}
                  <div>请求方式：{phoneSendInfo.sent === false ? '未发码（Telegram 拒绝）' : phoneSendInfo.resent ? '重发 / 尝试备用渠道' : '首次发码'}</div>
                  <div>接收位置：{advice.place}</div>
                  <div>备用渠道：{phoneSendInfo.next_type || '无'}</div>
                  <div className={blocked ? 'font-medium' : ''}>校验规则：只使用“本次请求时间之后”的最新 Telegram 服务通知验证码；昨天/历史通知中的 code 一律无效。</div>
                  <div>处理建议：{advice.risk}</div>
                </div>
	              </div>
	            )
	          })()}
	          </div>
	        </CardContent></Card>
      </div>

	      <Card className="overflow-hidden border-border/80 shadow-sm">
	        <CardContent className="p-0">
	          <div className="border-b border-border/70 bg-gradient-to-r from-amber-50 to-background p-3 dark:from-amber-950/20">
	            <div className="flex items-center gap-2 text-sm font-semibold">
	              <QrCode size={15} className="text-accent" />
	              QR 关联登录
	            </div>
	            <div className="mt-1 text-[11px] text-muted-foreground">非 root 手机首选，扫码后完成授权登录；适合手机号发码不可用时使用。</div>
	          </div>
	              <div className="flex flex-col gap-4 items-start p-4 xl:flex-row">
            <div className="w-full space-y-2.5 max-w-xs">
              <Field label="账号备注" readOnly={!!routedAccount} value={qrName} onChange={setQrName} ph="suspect_qr" />
              <Button className="w-full text-xs" disabled={qr && ['starting', 'pending', 'need_password'].includes(qr.state)} onClick={startQr}><QrCode size={14} />生成二维码</Button>
              {qr?.state === 'need_password' && <>
                <Field label="二次验证密码(2FA)" value={qrPwd} onChange={setQrPwd} ph="扫码后账号有2FA" />
                <Button className="w-full text-xs" onClick={() => api.tgQrPassword(qrAccount, qrPwd).then(()=>setQrPwd(''))}>提交 2FA 密码</Button>
              </>}
            </div>
            <div className="w-[220px] shrink-0">
              {qr && ['pending', 'starting'].includes(qr.state) && !qr.url && (
                <div className="flex flex-col items-center justify-center h-[220px] text-xs text-muted-foreground gap-2"><Loader2 size={22} className="animate-spin" />正在连接 Telegram 生成二维码…</div>
              )}
              {qr && ['pending', 'starting'].includes(qr.state) && qr.url && (
                <div className="text-center">
                  <img src={`${api.tgQrImageUrl(qrAccount)}&t=${qrTick}`} className="w-[200px] h-[200px] border border-border rounded-lg bg-white p-1" />
                  <div className="text-[11px] text-muted-foreground mt-1 flex items-center justify-center gap-1"><Loader2 size={11} className="animate-spin" />等待扫描…</div>
                </div>
              )}
              {qr?.state === 'need_password' && <div className="text-xs text-warn py-8 text-center">✅ 已扫描，请输入 2FA 密码</div>}
              {qr?.state === 'done' && <div className="text-sm text-ok py-8 text-center flex flex-col items-center gap-1"><CheckCircle2 size={28} />授权登录成功<br /><span className="text-xs text-muted-foreground">{qr.me?.name} @{qr.me?.username}</span></div>}
              {qr?.state === 'expired' && <div className="text-xs text-muted-foreground py-8 text-center">二维码超时，请重新生成</div>}
              {qr?.state === 'error' && <div className="text-xs text-danger py-8 text-center break-all">错误: {qr.error}</div>}
            </div>
          </div>
        </CardContent>
      </Card>
        </>
        )}
      </div>
      )}

      {msg && <div className="text-xs font-mono text-muted-foreground bg-muted/50 rounded-md p-2 break-all">{msg}</div>}

      {activeFlowStep === 'accounts' && (
      <div>
        <div className="mb-2 rounded-xl border border-border/80 bg-gradient-to-r from-sky-50 via-background to-background p-4 shadow-sm dark:from-sky-950/20">
          <div className="text-sm font-semibold flex items-center gap-2"><UserCheck size={16} className="text-accent" />当前案件账号</div>
          <div className="mt-1 text-xs text-muted-foreground">按账号对象配置采集范围；每个账号独立空间，每次启动生成独立 acquisition 封存批次。</div>
        </div>
        <div className="space-y-3">
            <div className="rounded-2xl border border-border/80 bg-card/70 p-3.5 shadow-sm space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 text-sm font-semibold"><FolderOpen size={14} className="text-accent" />{activeDirectoryCase.title || activeDirectoryCase.case_id}</div>
                  <div className="text-[11px] text-muted-foreground truncate">案件名称: {activeDirectoryCase.title || activeDirectoryCase.case_id} · 保存路径: {activeDirectoryCase.root || '默认案件目录'}</div>
                </div>
                <div className="flex gap-1.5">
                  <Badge variant="outline">{currentCaseAccounts.length} 账号</Badge>
                  <Badge variant="outline">{currentCaseAccounts.reduce((n, a) => n + (a.acquisitions?.length || 0), 0)} 批次</Badge>
                </div>
              </div>
              <div className="space-y-2">
          {currentCaseAccounts.length ? currentCaseAccounts.map(a => {
            const job = Object.values(jobs).find(j => j.name === a.name && isActiveJob(j))
            const expanded = activeAccount === a.name
            const form = forms[a.name] || defaultSelection()
            const acqCount = a.acquisitions?.length || 0
            const latestAcq = a.latest_acquisition || a.acquisitions?.[0]
            return (
              <motion.div key={a.name} layout initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
	                <Card className={cn(
	                  'overflow-hidden border-border/80 shadow-sm transition',
	                  expanded ? 'ring-1 ring-accent/25' : 'hover:border-accent/30 hover:shadow-md'
	                )}>
	                  <CardContent className="p-0">
	                    <div className="space-y-3 bg-gradient-to-br from-white via-background to-sky-50/40 p-3.5 dark:from-background dark:via-background dark:to-sky-950/10">
	                    <div className="flex flex-wrap items-start justify-between gap-3">
	                      <div className="flex items-start gap-3 min-w-[280px] flex-1">
	                        <div className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-accent/12 text-base font-semibold text-accent ring-1 ring-accent/15">
	                          {tgInitial(accountDisplayName(a))}
	                        </div>
	                        <div className="min-w-0 flex-1">
	                          <div className="flex items-center gap-2 flex-wrap">
	                            <span className="font-semibold">{accountDisplayName(a)}</span>
	                            <Badge variant={a.verified ? 'default' : 'warn'}>{a.verified ? '已验证' : '待连接'}</Badge>
	                            <Badge>{accountSourceLabel(a.source)}</Badge>
	                            {a.dc_id && <span className="text-xs text-muted-foreground">DC{a.dc_id}</span>}
	                          </div>
	                          {a.meta?.username && <div className="text-xs text-muted-foreground">@{a.meta.username} · {a.meta.name}</div>}
	                          <div className="text-[11px] text-muted-foreground mt-1 break-all">账号空间: {a.account_id || '未记录'}</div>
	                        </div>
	                      </div>

                      <div className="grid grid-cols-3 gap-2 text-xs min-w-[420px] max-w-full">
	                        <div className="rounded-xl border border-border bg-background/75 px-3 py-2 shadow-sm">
                          <div className="text-[11px] text-muted-foreground">封存批次</div>
                          <div className="font-medium">{acqCount}</div>
                        </div>
	                        <div className="rounded-xl border border-border bg-background/75 px-3 py-2 shadow-sm">
                          <div className="text-[11px] text-muted-foreground">最新封存</div>
                          <div className="font-medium truncate">{latestAcq?.acquisition_id || '尚无'}</div>
                        </div>
	                        <div className="rounded-xl border border-border bg-background/75 px-3 py-2 shadow-sm">
                          <div className="text-[11px] text-muted-foreground">最新数据量</div>
                          <div className="font-medium">{latestAcq ? `${latestAcq.dialogs || 0} 会话 / ${latestAcq.messages || 0} 消息` : '待采集'}</div>
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <div className="flex items-center gap-2 flex-wrap">
                        <Button variant="outline" className="text-xs" onClick={() => { setActiveAccount(a.name); setShowAdvanced(prev => ({ ...prev, [a.name]: !prev[a.name] })) }}>
                          {showAdvanced[a.name] ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                          {showAdvanced[a.name] ? '收起采集配置' : '配置采集范围'}
                        </Button>
                        <Button variant="outline" className="text-xs" onClick={() => navigate(`/telegram/data?name=${encodeURIComponent(a.name)}`)}>
                          <Radar size={13} />进入数据分析
                        </Button>
                        {acqCount > 0 && (
                          <Button variant="outline" className="text-xs" onClick={() => setShowHistory(prev => ({ ...prev, [a.name]: !prev[a.name] }))}>
                            {showHistory[a.name] ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                            {showHistory[a.name] ? '收起封存记录' : `封存记录 ${acqCount}`}
                          </Button>
                        )}
                        <a href={api.tgExportUrl(a.name)} target="_blank" rel="noreferrer">
                          <Button variant="outline" className="text-xs"><Download size={13} />导出账号 ZIP</Button>
                        </a>
                      </div>
                      <Button variant="outline" className="text-xs" onClick={() => navigate('/telegram/accounts')}><UserCheck size={13} />管理备注与凭据</Button>
                    </div>

	                    {job && (
	                      <div className="space-y-2">
	                        <ProgressBar job={job} />
	                        <JobDetailPanel job={job} />
	                      </div>
	                    )}

                    {showHistory[a.name] && acqCount > 0 && (
                      <div className="rounded-xl border border-border bg-muted/15 p-3 space-y-2">
                        <div className="text-xs font-medium flex items-center gap-1.5"><FileJson size={13} className="text-accent" />封存批次记录</div>
                        <div className="space-y-1">
                          {(a.acquisitions || []).slice(0, 8).map(acq => (
                            <div key={acq.acquisition_id} className="rounded-md border border-border bg-background/80 px-2 py-1.5">
                              <div className="flex items-center justify-between gap-2 text-xs">
                                <div className="min-w-0">
                                  <div className="font-medium truncate">{acq.acquisition_id}</div>
                                  <div className="text-[11px] text-muted-foreground">
                                    {acq.created_at?.slice(0, 19).replace('T', ' ')} · {acq.dialogs || 0} 会话 · {acq.messages || 0} 消息 · {acq.media || 0} 媒体
                                  </div>
                                </div>
                                <Badge variant="outline">{acq.status}</Badge>
                              </div>
                              <AcquisitionLinks acc={a.name} acq={acq} />
                            </div>
                          ))}
                        </div>
                        {acqCount > 8 && <div className="text-[11px] text-muted-foreground">仅显示最近 8 次；完整记录在数据分析页按账号查看。</div>}
                      </div>
                    )}

                    {showAdvanced[a.name] && (
                      <div className="rounded-xl border border-border bg-muted/20 p-3 space-y-4">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div>
                            <div className="text-sm font-medium flex items-center gap-2"><Filter size={14} className="text-accent" />Telegram 采集范围</div>
                            <div className="text-[11px] text-muted-foreground">按 TG 账号、联系人、群/频道/私聊、消息与附件分层封存。</div>
                          </div>
                          <div className="flex flex-wrap gap-1.5">
                            <Button variant="outline" className="text-xs" onClick={() => saveSelection(a.name, {
                              include_profile: true, include_contacts: true, include_dialogs: true, include_messages: true,
                              include_entity_details: true, include_profile_photos: true, profile_photo_limit: 0, include_group_members: true,
                              include_forum_topics: true, include_referenced_messages: true, include_album_groups: true, include_media_details: true,
                              include_admin_log: false, include_join_requests: false, include_invite_history: false,
                              include_group_member_management: false, include_group_calls: false, include_scheduled_messages: false,
                              include_drafts: false, include_dialog_folders: false,
                              dialog_types: [...DIALOG_TYPES], media_types: MEDIA_TYPES, dialog_limit: 0, msg_limit: 0, media_cap: 0,
                            })}>标准全量</Button>
                            <Button variant="outline" className="text-xs border-violet-300 text-violet-700 dark:border-violet-800 dark:text-violet-300" onClick={() => saveSelection(a.name, {
                              include_profile: true, include_contacts: true, include_dialogs: true, include_messages: true,
                              include_entity_details: true, include_profile_photos: true, include_group_members: true,
                              include_forum_topics: true, include_referenced_messages: true, include_album_groups: true, include_media_details: true,
                              include_admin_log: true, include_join_requests: true, include_invite_history: true,
                              include_group_member_management: true, include_group_calls: true, include_scheduled_messages: true,
                              include_drafts: true, include_dialog_folders: true,
                              dialog_types: [...DIALOG_TYPES], media_types: [...MEDIA_TYPES],
                            })}>司法扩展全量</Button>
                            <Button variant="outline" className="text-xs" onClick={() => saveSelection(a.name, {
                              include_profile: true, include_contacts: true, include_dialogs: true, include_messages: false,
                              include_entity_details: true, include_profile_photos: true, profile_photo_limit: 0, include_group_members: true,
                              include_forum_topics: false, include_referenced_messages: false, include_album_groups: false,
                              include_admin_log: false, include_join_requests: false, include_invite_history: false,
                              include_group_member_management: true, include_group_calls: false, include_scheduled_messages: false,
                              include_drafts: true, include_dialog_folders: true,
                              dialog_types: ['private_contact', 'private_non_contact', 'bot', 'private_flagged', 'saved_messages', 'service_notifications'],
                              media_types: [], media_cap: 0,
                            })}>身份关系</Button>
                            <Button variant="outline" className="text-xs" onClick={() => saveSelection(a.name, {
                              include_profile: true, include_contacts: false, include_dialogs: true, include_messages: true,
                              include_entity_details: true, include_profile_photos: true, profile_photo_limit: 0, include_group_members: true,
                              include_forum_topics: true, include_referenced_messages: true, include_album_groups: true, include_media_details: true,
                              dialog_types: ['private_contact', 'private_non_contact', 'bot', 'group_basic', 'group_super', 'group_forum', 'channel_public', 'channel_private', 'linked_discussion', 'saved_messages'],
                              media_types: ['photo', 'video', 'voice', 'document'],
                            })}>会话重点</Button>
                          </div>
                        </div>

                        <div className="grid grid-cols-1 gap-3 xl:grid-cols-3">
                          <div className="rounded-lg border border-border bg-background/70 p-3 space-y-2">
                            <div className="text-xs font-medium flex items-center gap-1.5"><UserCheck size={13} className="text-accent" />账号身份</div>
                            <Toggle label="固定账号资料卡（UID / username / 手机号 / 昵称）" checked={form.include_profile} onChange={(v: boolean) => saveSelection(a.name, { include_profile: v })} />
                            <Toggle label="固定完整资料（FullUser / FullChat / FullChannel）" checked={form.include_entity_details} onChange={(v: boolean) => saveSelection(a.name, { include_entity_details: v })} />
                            <Toggle label="下载账号与所选会话头像历史" checked={form.include_profile_photos} onChange={(v: boolean) => saveSelection(a.name, { include_profile_photos: v })} />
                            {form.include_profile_photos && (
                              <Field label="每个实体头像上限（0=全部历史）" value={form.profile_photo_limit} onChange={(v: string) => saveSelection(a.name, { profile_photo_limit: Math.max(0, +v || 0) })} type="number" />
                            )}
                            <div className="text-[11px] text-muted-foreground">完整资料仅覆盖当前账号和本次选中的会话实体，不会逐个请求全部群成员；头像文件独立计算完整 SHA256。</div>
                          </div>
                          <div className="rounded-lg border border-border bg-background/70 p-3 space-y-2">
                            <div className="text-xs font-medium flex items-center gap-1.5"><Database size={13} className="text-accent" />社交关系</div>
                            <Toggle label="提取通讯录联系人" checked={form.include_contacts} onChange={(v: boolean) => saveSelection(a.name, { include_contacts: v })} />
                            <Toggle label="枚举私聊 / 群组 / 频道列表" checked={form.include_dialogs} onChange={(v: boolean) => saveSelection(a.name, { include_dialogs: v })} />
                            <Toggle label="提取群成员列表（普通群 / 超级群 / 论坛群）" checked={form.include_group_members} onChange={(v: boolean) => saveSelection(a.name, { include_group_members: v })} />
                            <div className="text-[11px] text-muted-foreground">用于固定联系人、群组、频道、私聊入口和群成员证据表。</div>
                          </div>
                          <div className="rounded-lg border border-border bg-background/70 p-3 space-y-2">
                            <div className="text-xs font-medium flex items-center gap-1.5"><Search size={13} className="text-accent" />消息内容</div>
                            <Toggle label="提取消息正文、方向、发送者、回复/转发/编辑标记" checked={form.include_messages} onChange={(v: boolean) => saveSelection(a.name, { include_messages: v })} />
                            <Toggle label="补取引用目标消息" checked={form.include_referenced_messages} onChange={(v: boolean) => saveSelection(a.name, { include_referenced_messages: v })} />
                            <Toggle label="固定论坛 Topic 与楼层回复" checked={form.include_forum_topics} onChange={(v: boolean) => saveSelection(a.name, { include_forum_topics: v })} />
                            <Toggle label="按 grouped_id 重建相册组" checked={form.include_album_groups} onChange={(v: boolean) => saveSelection(a.name, { include_album_groups: v })} />
                            <Toggle label="解析语音 / 视频 / 贴纸属性" checked={form.include_media_details} onChange={(v: boolean) => saveSelection(a.name, { include_media_details: v })} />
                            <div className="text-[11px] text-muted-foreground">引用与论坛补取不会把选择边界外的数据伪装成本次主时间线；相册完整边界保持“未知”。</div>
                          </div>
                        </div>

                        <div className="grid grid-cols-1 gap-3 xl:grid-cols-3">
                          <div className="rounded-lg border border-violet-200 bg-violet-50/40 p-3 space-y-2 dark:border-violet-900/60 dark:bg-violet-950/15">
                            <div className="text-xs font-medium flex items-center gap-1.5 text-violet-800 dark:text-violet-300"><ShieldCheck size={13} />群管理证据（独立授权）</div>
                            <Toggle label="群管理日志" checked={form.include_admin_log} onChange={(v: boolean) => saveSelection(a.name, { include_admin_log: v })} />
                            <Toggle label="待处理入群申请" checked={form.include_join_requests} onChange={(v: boolean) => saveSelection(a.name, { include_join_requests: v })} />
                            <Toggle label="邀请链接及使用人员" checked={form.include_invite_history} onChange={(v: boolean) => saveSelection(a.name, { include_invite_history: v })} />
                            <Toggle label="管理员 / 封禁 / 移除状态" checked={form.include_group_member_management} onChange={(v: boolean) => saveSelection(a.name, { include_group_member_management: v })} />
                            <div className="text-[10px] leading-4 text-muted-foreground">关闭时不会请求管理权限 RPC；开启后仍可能因目标账号权限不足记录为“无权限”。</div>
                          </div>
                          <div className="rounded-lg border border-sky-200 bg-sky-50/40 p-3 space-y-2 dark:border-sky-900/60 dark:bg-sky-950/15">
                            <div className="text-xs font-medium flex items-center gap-1.5 text-sky-800 dark:text-sky-300"><Radio size={13} />会话运行状态</div>
                            <Toggle label="群语音 / 视频通话及参与者" checked={form.include_group_calls} onChange={(v: boolean) => saveSelection(a.name, { include_group_calls: v })} />
                            <Toggle label="各会话定时消息" checked={form.include_scheduled_messages} onChange={(v: boolean) => saveSelection(a.name, { include_scheduled_messages: v })} />
                            <div className="text-[10px] leading-4 text-muted-foreground">通话只读取采集时点快照，不加入、不发言、不改变群状态；定时消息媒体只固定元数据。</div>
                          </div>
                          <div className="rounded-lg border border-amber-200 bg-amber-50/40 p-3 space-y-2 dark:border-amber-900/60 dark:bg-amber-950/15">
                            <div className="text-xs font-medium flex items-center gap-1.5 text-amber-800 dark:text-amber-300"><FolderOpen size={13} />账号私有组织数据</div>
                            <Toggle label="草稿箱" checked={form.include_drafts} onChange={(v: boolean) => saveSelection(a.name, { include_drafts: v })} />
                            <Toggle label="会话文件夹、归档与置顶关系" checked={form.include_dialog_folders} onChange={(v: boolean) => saveSelection(a.name, { include_dialog_folders: v })} />
                            <div className="text-[10px] leading-4 text-muted-foreground">草稿可能包含尚未发送的敏感内容，因此默认关闭并与普通消息采集分离。</div>
                          </div>
                        </div>

                        {(form.include_forum_topics || form.include_referenced_messages || form.include_admin_log || form.include_join_requests || form.include_invite_history || form.include_group_calls) && (
                          <div className="rounded-lg border border-border bg-background/70 p-3 space-y-3">
                            <div>
                              <div className="text-xs font-medium">扩展数据数量边界</div>
                              <div className="text-[10px] text-muted-foreground">0 表示不人为设上限；实际返回仍受 Telegram 权限、服务端可见范围与 FloodWait 约束。</div>
                            </div>
                            <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
                              {form.include_forum_topics && <><Field label="Topic 上限" value={form.forum_topic_limit} onChange={(v: string) => saveSelection(a.name, { forum_topic_limit: Math.max(0, +v || 0) })} type="number" /><Field label="每 Topic 回复上限" value={form.forum_reply_limit} onChange={(v: string) => saveSelection(a.name, { forum_reply_limit: Math.max(0, +v || 0) })} type="number" /></>}
                              {form.include_referenced_messages && <Field label="引用补取上限" value={form.reference_limit} onChange={(v: string) => saveSelection(a.name, { reference_limit: Math.max(0, +v || 0) })} type="number" />}
                              {form.include_admin_log && <Field label="管理日志上限" value={form.admin_log_limit} onChange={(v: string) => saveSelection(a.name, { admin_log_limit: Math.max(0, +v || 0) })} type="number" />}
                              {form.include_join_requests && <Field label="入群申请上限" value={form.join_request_limit} onChange={(v: string) => saveSelection(a.name, { join_request_limit: Math.max(0, +v || 0) })} type="number" />}
                              {form.include_invite_history && <><Field label="邀请链接总上限" value={form.invite_limit} onChange={(v: string) => saveSelection(a.name, { invite_limit: Math.max(0, +v || 0) })} type="number" /><Field label="每链接使用人上限" value={form.invite_importer_limit} onChange={(v: string) => saveSelection(a.name, { invite_importer_limit: Math.max(0, +v || 0) })} type="number" /></>}
                              {form.include_group_calls && <Field label="通话参与者上限" value={form.group_call_participant_limit} onChange={(v: string) => saveSelection(a.name, { group_call_participant_limit: Math.max(0, +v || 0) })} type="number" />}
                            </div>
                          </div>
                        )}

                        <div className="rounded-lg border border-border bg-background/70 p-3 space-y-3">
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <div>
                              <div className="text-xs font-medium flex items-center gap-1.5"><FolderOpen size={13} className="text-accent" />数据范围 · 会话数据</div>
                              <div className="text-[11px] text-muted-foreground">默认全选。可先按私聊、群组、频道、专项分组，再细选具体 TG 会话类型；未勾选的会话不会进入本次 acquisition。</div>
                            </div>
                            <div className="flex gap-1.5">
                              <Button variant="outline" className="text-xs" onClick={() => saveSelection(a.name, { dialog_types: [...DIALOG_TYPES] })}>全选</Button>
                              <Button variant="outline" className="text-xs" onClick={() => saveSelection(a.name, { dialog_types: [] })}>清空</Button>
                            </div>
                          </div>
                          <div className="grid grid-cols-1 gap-2 lg:grid-cols-4">
                            {DIALOG_TYPE_GROUPS.map(group => (
                              <div key={group.title} className="rounded-md border border-border/70 bg-muted/20 p-2">
                                <div className="mb-1.5 flex items-center justify-between gap-2">
                                  <div className="text-[11px] font-medium text-muted-foreground">
                                    {group.title}
                                    <span className="ml-1 text-[10px]">
                                      {(form.dialog_types || []).filter(id => group.items.some(([gid]) => gid === id)).length}/{group.items.length}
                                    </span>
                                  </div>
                                  <div className="flex gap-1">
                                    <button type="button" className="text-[10px] text-accent hover:underline" onClick={() => setSelectionGroup(a.name, 'dialog_types', group.items.map(([id]) => id), true)}>全选</button>
                                    <button type="button" className="text-[10px] text-muted-foreground hover:text-foreground" onClick={() => setSelectionGroup(a.name, 'dialog_types', group.items.map(([id]) => id), false)}>清空</button>
                                  </div>
                                </div>
                                <div className="flex flex-wrap gap-1.5">
                                  {group.items.map(([id, label]) => dialogTypeBadge(id, label))}
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>

                        <div className="rounded-lg border border-border bg-background/70 p-3 space-y-3">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div>
                              <div className="text-xs font-medium flex items-center gap-1.5"><Paperclip size={13} className="text-accent" />数据范围 · 媒体附件</div>
                              <div className="text-[11px] text-muted-foreground">默认全选。按图片视频、语音音频、文件资料、表情贴纸分组细选；下载后计算 SHA256 并入封存包。</div>
                            </div>
                            <div className="flex flex-wrap items-center gap-2">
                              <div className="flex gap-1.5">
                                <Button variant="outline" className="text-xs" onClick={() => saveSelection(a.name, { media_types: [...MEDIA_TYPES], media_cap: 0 })}>全选</Button>
                                <Button variant="outline" className="text-xs" onClick={() => saveSelection(a.name, { media_types: [], media_cap: 0 })}>清空</Button>
                              </div>
                              <div className="text-[11px] text-muted-foreground">媒体数量默认不限，只按媒体类型与时间范围采集。</div>
                            </div>
                          </div>
                          <div className="grid grid-cols-1 gap-2 lg:grid-cols-4">
                            {MEDIA_TYPE_GROUPS.map(group => (
                              <div key={group.title} className="rounded-md border border-border/70 bg-muted/20 p-2">
                                <div className="mb-1.5 flex items-center justify-between gap-2">
                                  <div className="text-[11px] font-medium text-muted-foreground">
                                    {group.title}
                                    <span className="ml-1 text-[10px]">
                                      {(form.media_types || []).filter(id => group.items.some(([gid]) => gid === id)).length}/{group.items.length}
                                    </span>
                                  </div>
                                  <div className="flex gap-1">
                                    <button type="button" className="text-[10px] text-accent hover:underline" onClick={() => setSelectionGroup(a.name, 'media_types', group.items.map(([id]) => id), true)}>全选</button>
                                    <button type="button" className="text-[10px] text-muted-foreground hover:text-foreground" onClick={() => setSelectionGroup(a.name, 'media_types', group.items.map(([id]) => id), false)}>清空</button>
                                  </div>
                                </div>
                                <div className="flex flex-wrap gap-1.5">
                                  {group.items.map(([id]) => mediaBadge(id))}
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>

                        <div className="rounded-lg border border-border bg-background/70 p-3 space-y-3">
                          <div>
                            <div className="text-xs font-medium flex items-center gap-1.5"><Calendar size={13} className="text-accent" />时间与范围边界</div>
                            <div className="text-[11px] text-muted-foreground">时间范围默认留空，表示采集所有时间；先按上面的会话类型和这里的时间范围生成会话清单，再在弹窗中勾选具体会话。</div>
                          </div>
	                          <div className="grid grid-cols-1 gap-2 lg:grid-cols-2">
	                            <DateTimeField label="起始时间（留空=最早）" value={form.date_from} onChange={(v: string) => saveSelection(a.name, { date_from: v })} placeholder="默认所有时间" />
	                            <DateTimeField label="截止时间（留空=最新）" value={form.date_to} onChange={(v: string) => saveSelection(a.name, { date_to: v })} placeholder="默认所有时间" />
	                          </div>
                          <div className="rounded-md border border-border/70 bg-muted/20 p-2 space-y-2">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div>
                                <div className="text-[11px] font-medium">会话清单选择</div>
                                <div className="text-[10px] text-muted-foreground">
                                  当前已选 {selectedDialogIds(a.name).length} 个会话；未选择任何会话时，按已选会话类型采集全部匹配会话。
                                </div>
                              </div>
                              <div className="flex flex-wrap gap-1.5">
                                <Button variant="outline" className="text-xs" disabled={!!previewBusy[a.name]} onClick={() => previewDialogs(a.name)}>
                                  {previewBusy[a.name] ? <Loader2 size={13} className="animate-spin" /> : <Search size={13} />}
                                  生成/刷新会话清单
                                </Button>
                                <Button variant="outline" className="text-xs" disabled={!dialogPreviews[a.name]} onClick={() => setPreviewModalAccount(a.name)}>打开会话选择</Button>
                                <Button variant="outline" className="text-xs" onClick={() => clearPreviewDialogs(a.name)}>清空会话选择</Button>
                              </div>
                            </div>
                            {dialogPreviews[a.name] && (
                              <div className="flex flex-wrap items-center gap-2 text-[10px] text-muted-foreground">
                                <span>匹配 {dialogPreviews[a.name]?.matched || 0} / 扫描 {dialogPreviews[a.name]?.scanned || 0}</span>
                                {!!dialogPreviews[a.name]?.errors?.length && <span>异常 {dialogPreviews[a.name]?.errors?.length}</span>}
                                <span>已选 {selectedDialogIds(a.name).length}</span>
                              </div>
                            )}
                          </div>
                        </div>

                        <div className="rounded-lg border border-border bg-background/70 p-3 space-y-3">
                          <div>
                            <div className="text-xs font-medium flex items-center gap-1.5"><Hash size={13} className="text-accent" />性能与限流</div>
                            <div className="text-[11px] text-muted-foreground">单账号单 session 异步并发。会话 worker 负责并行读取不同会话，媒体 worker 负责并行下载附件；过高会增加 FloodWait/风控概率。</div>
                          </div>
                          <div className="grid grid-cols-1 gap-2 lg:grid-cols-2">
                            <Field label="会话并发 worker（1-8）" value={form.dialog_workers} onChange={(v: string) => saveSelection(a.name, { dialog_workers: +v || 1 })} type="number" />
                            <Field label="媒体下载 worker（1-16）" value={form.media_workers} onChange={(v: string) => saveSelection(a.name, { media_workers: +v || 1 })} type="number" />
                          </div>
                          <div className="grid grid-cols-1 gap-2 lg:grid-cols-3">
                            <Toggle label="从断点续采（按 cursor 跳过已采消息）" checked={form.resume_from_cursor} onChange={(v: boolean) => saveSelection(a.name, { resume_from_cursor: v })} />
                            <Toggle label="采集后更新断点 cursor" checked={form.update_cursors} onChange={(v: boolean) => saveSelection(a.name, { update_cursors: v })} />
                            <Field label="FloodWait 最大等待秒数" value={form.max_flood_wait_seconds} onChange={(v: string) => saveSelection(a.name, { max_flood_wait_seconds: +v || 0 })} type="number" />
                          </div>
                        </div>

                        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
                          <div className="text-[11px] text-muted-foreground flex items-center gap-2">
                            <Hash size={12} />结果自动生成 acquisition，并保留 request / result / manifest / signature 供批次追溯。
                          </div>
	                          <Button className="min-w-40" disabled={!!busy || !!job} onClick={() => startAcquisition(a.name)}>
	                            {busy === `acq-${a.name}` ? <Loader2 size={14} className="animate-spin" /> : <Play size={14} />}
	                            {job ? '采集中，禁止重复启动' : '开始采集封存'}
		                          </Button>
	                        </div>
	                      </div>
	                    )}
	                    </div>
	                  </CardContent>
                </Card>
              </motion.div>
            )
          }) : (
            <div className="rounded-xl border border-dashed border-border bg-muted/20 p-6 text-sm text-muted-foreground">
              该案件暂无 TG 账号。返回“账号选择”步骤，可新增授权账号，或选择历史账号再次采集到当前案件。
            </div>
          )}
              </div>
            </div>
        </div>
      </div>
      )}
        </div>
      </div>
      {previewModalAccount && (() => {
        const account = previewModalAccount
        const preview = dialogPreviews[account]
        const selected = new Set(selectedDialogIds(account))
        const allRows = preview?.dialogs || []
        const filteredRows = filteredPreviewRows(account)
        const groups = previewGroups(account, filteredRows)
        const scope = previewScope[account] || 'all'
        const otherCount = previewOtherRows(allRows).length
        const scopeButton = (key: string, label: string, count: number) => (
          <button
            key={key}
            type="button"
            onClick={() => setPreviewScope(prev => ({ ...prev, [account]: key }))}
            className={cn(
              'flex w-full items-center justify-between rounded-lg border px-2.5 py-2 text-left text-xs transition',
              scope === key ? 'border-accent/40 bg-accent/10 text-accent' : 'border-transparent hover:border-border hover:bg-muted/40'
            )}
          >
            <span>{label}</span>
            <span className="text-[10px] text-muted-foreground">{count}</span>
          </button>
        )
        return (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
            <div className="flex max-h-[88vh] w-full max-w-6xl flex-col rounded-2xl border border-border bg-card shadow-2xl">
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border p-4">
                <div>
                  <div className="text-sm font-medium flex items-center gap-2"><Search size={15} className="text-accent" />选择本次采集会话</div>
                  <div className="mt-1 text-[11px] text-muted-foreground">
                    账号 {account} · 匹配 {preview?.matched || 0} / 扫描 {preview?.scanned || 0} · 当前显示 {filteredRows.length} · 已选 {selected.size}
                    {!!preview?.errors?.length && ` · 异常 ${preview.errors.length}`}
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button variant="outline" className="text-xs" disabled={!!previewBusy[account]} onClick={() => previewDialogs(account)}>
                    {previewBusy[account] ? <Loader2 size={13} className="animate-spin" /> : <Search size={13} />}
                    刷新清单
                  </Button>
                  <Button variant="outline" className="text-xs" disabled={!preview?.dialogs?.length} onClick={() => applyAllPreviewDialogs(account)}>全选匹配会话</Button>
                  <Button variant="outline" className="text-xs" onClick={() => clearPreviewDialogs(account)}>清空选择</Button>
                  <Button variant="outline" className="text-xs" onClick={() => setPreviewModalAccount('')}>关闭</Button>
                </div>
              </div>

              <div className="border-b border-border p-3">
                <div className="relative">
                  <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
                  <input
                    className="w-full rounded-xl border border-border bg-background py-2 pl-9 pr-3 text-sm outline-none focus:border-accent"
                    placeholder="搜索会话名、ID、类型、最新消息摘要"
                    value={previewSearch[account] || ''}
                    onChange={e => setPreviewSearch(prev => ({ ...prev, [account]: e.target.value }))}
                  />
                </div>
              </div>

              <div className="grid min-h-0 flex-1 grid-cols-[190px_minmax(0,1fr)]">
                <aside className="space-y-1 border-r border-border p-3">
                  {scopeButton('all', '全部匹配', allRows.length)}
                  {scopeButton('selected', '仅看已选', selected.size)}
                  <div className="my-2 border-t border-border" />
                  {DIALOG_TYPE_GROUPS.map(group => {
                    const count = allRows.filter(row => rowMatchesDialogGroup(row, group)).length
                    return scopeButton(`group:${group.title}`, group.title, count)
                  })}
                  {otherCount > 0 && scopeButton('other', '其他', otherCount)}
                </aside>

              <div className="overflow-auto p-4">
                {previewBusy[account] && !preview && (
                  <div className="flex items-center justify-center gap-2 p-10 text-sm text-muted-foreground">
                    <Loader2 size={18} className="animate-spin" />正在按当前时间范围和会话类型生成清单…
                  </div>
                )}

                {preview && !allRows.length && (
                  <div className="rounded-xl border border-dashed border-border bg-muted/20 p-6 text-sm text-muted-foreground">
                    当前时间范围和会话类型下没有匹配会话。
                  </div>
                )}

                {preview && !!allRows.length && !filteredRows.length && (
                  <div className="rounded-xl border border-dashed border-border bg-muted/20 p-6 text-sm text-muted-foreground">
                    当前筛选条件下没有会话。请调整左侧分类或搜索关键词。
                  </div>
                )}

                {!!groups.length && (
                  <div className="space-y-3">
                    {groups.map(group => {
                      const groupSelected = group.rows.filter(row => selected.has(row.id)).length
                      return (
                        <div key={group.title} className="rounded-xl border border-border bg-background/70">
                          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-3 py-2">
                            <div className="text-xs font-medium">
                              {group.title}
                              <span className="ml-2 text-[11px] text-muted-foreground">{groupSelected}/{group.rows.length} 已选</span>
                            </div>
                            <div className="flex gap-1.5">
                              <Button variant="outline" className="h-7 text-[11px]" onClick={() => setPreviewDialogSelection(account, group.rows, true)}>本类全选</Button>
                              <Button variant="outline" className="h-7 text-[11px]" onClick={() => setPreviewDialogSelection(account, group.rows, false)}>本类清空</Button>
                            </div>
                          </div>
                          <div className="divide-y divide-border/60">
                            {group.rows.map(row => {
                              const checked = selected.has(row.id)
                              return (
                                <button
                                  key={row.id}
                                  type="button"
                                  onClick={() => togglePreviewDialog(account, row.id)}
                                  className={cn('w-full px-3 py-2 text-left hover:bg-muted/50', checked && 'bg-accent/10')}
                                >
                                  <div className="flex items-start gap-3">
                                    <input type="checkbox" className="mt-1" checked={checked} readOnly />
                                    <div className="min-w-0 flex-1">
                                      <div className="flex items-start justify-between gap-3">
                                        <div className="min-w-0">
                                          <div className="truncate text-sm font-medium">{row.name}</div>
                                          <div className="mt-0.5 flex flex-wrap gap-2 text-[10px] text-muted-foreground">
                                            <span>ID {row.id}</span>
                                            <span>{row.dialog_type_label || '未分类'}</span>
                                            {row.latest_date && <span>{row.latest_date.slice(0, 19).replace('T', ' ')}</span>}
                                          </div>
                                        </div>
                                        <Badge variant={checked ? 'default' : 'outline'}>{checked ? '已选' : '未选'}</Badge>
                                      </div>
                                      {row.latest_text && <div className="mt-1 line-clamp-1 text-[11px] text-muted-foreground">{row.latest_text}</div>}
                                    </div>
                                  </div>
                                </button>
                              )
                            })}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border p-4">
                <div className="text-[11px] text-muted-foreground">
                  已选 {selected.size} 个会话。若为 0，则不限定具体会话，采集当前勾选类型下的全部匹配会话。
                </div>
                <Button onClick={() => setPreviewModalAccount('')}>确认选择</Button>
              </div>
            </div>
          </div>
        )
      })()}
    </div>
  )
}
