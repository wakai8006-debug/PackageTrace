import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { motion } from 'framer-motion'
import {
  Send, Loader2, Users, MessagesSquare, Image as ImageIcon, Search, Hash, Phone, User,
  Paperclip, FileArchive, ChevronLeft, ShieldCheck, Clock3, Database, Bookmark, Flame, PanelRightClose, PanelRightOpen,
  ChevronDown, ChevronRight, ChevronsDown, ChevronsUp, Folder, Bot, Radio, Archive, FileText, Maximize2, Minimize2, Target,
  CreditCard, Download, ScanText
} from 'lucide-react'
import { api } from '@/lib/api'
import SyncPanel from '../SyncPanel'
import OfficialExportImport from '../OfficialExportImport'
import { Card, CardContent } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import telegramPatternUrl from '@/assets/telegram-tgme-pattern.svg?url'
import { workbenchTitle } from '@/workbench/brand'

type Msg = {
  id: number
  date: string
  out: boolean
  sender_id: number
  sender_name?: string
  direction_unknown?: boolean
  official_source?: {file?: string; record?: number; anchor?: string; format?: string}
  text: string
  media?: string
  media_file?: string
  media_sha256?: string
  media_size?: number
  media_ocr_text?: string
  ocr_text?: string
  image_text?: string
  reply_to_msg_id?: number
  edit_date?: string
  forwarded?: boolean
  forward_info?: any
  reply_header?: any
  views?: number
  forwards?: number
  reply_count?: number
  grouped_id?: number | string
  post_author?: string
  via_bot_id?: number | string
  via_business_bot_id?: number | string
  ttl_period?: number
  flags?: Record<string, boolean>
  reaction_summary?: { type?: string; value?: string; count?: number; chosen?: boolean }[]
  reactions?: any
  entities?: any[]
  reply_markup?: any
  replies?: any
  service_action_type?: string
  service_action?: any
  media_type?: string
  media_metadata?: any
  media_detail?: any
  media_error?: string
  reply_resolution?: { message_id?: number; status?: string }
  restriction_reason?: any
  factcheck?: any
  raw_ref?: { file?: string; record?: number; kind?: string; tl_type?: string; constructor_id?: string; payload_sha256?: string; payload_origin?: string; error?: string }
  sources?: { acquisition_id?: string; finished_at?: string; selection?: any }[]
}

type CollectionState = {
  requested?: boolean
  applicable?: boolean
  status?: 'pending' | 'collected' | 'partial' | 'permission_denied' | 'error' | 'not_requested' | 'not_applicable' | string
  rpc?: string
  count?: number
  reported_count?: number
  items?: any[]
  errors?: any[]
  [key: string]: any
}

type ProfilePhotoEvidence = {
  position?: number
  entity_type?: string
  entity_id?: number | string
  photo_id?: number | string
  date?: string
  dc_id?: number
  has_video?: boolean
  media_file?: string
  media_sha256?: string
  media_size?: number
  media_error?: string
  metadata?: any
  raw_ref?: any
}

type EntityDetail = {
  status?: string
  rpc?: string
  entity_type?: string
  full_type?: string
  entity?: any
  summary?: any
  full?: any
  related_user_ids?: number[]
  related_chat_ids?: number[]
  profile_photos?: ProfilePhotoEvidence[]
  errors?: any[]
  raw_ref?: any
}

type Dialog = {
  id: number
  name: string
  is_group?: boolean
  is_channel?: boolean
  dialog_type?: string
  dialog_type_label?: string
  dialog_type_tags?: string[]
  dialog_type_tag_labels?: string[]
  count: number
  media: number
  unread?: number
  messages: Msg[]
  sources?: any[]
  latest_date?: string
  username?: string
  about?: string
  description?: string
  intro?: string
  notice?: string
  announcement?: string
  pinned_message_text?: string
  owner_id?: number | string
  creator_id?: number | string
  admin_id?: number | string
  owner_name?: string
  creator_name?: string
  admin_name?: string
  joined_date?: string
  join_date?: string
  date?: string
  participants_count?: number
  admins_count?: number
  banned_count?: number
  kicked_count?: number
  online_count?: number
  linked_chat_id?: number | string
  pinned_msg_id?: number
  ttl_period?: number
  slowmode_seconds?: number
  requests_pending?: number
  common_chats_count?: number
  profile_photo_count?: number
  profile_photo?: ProfilePhotoEvidence
  context_window?: {
    target_message_id?: number
    returned?: number
    total_in_scope?: number
    start_index?: number
    end_index?: number
    before?: number
    after?: number
  }
  entity_detail?: EntityDetail
  folder_id?: number
  archived?: boolean
  pinned?: boolean
  unread_mark?: boolean
  view_forum_as_messages?: boolean
  dialog_metadata?: any
  referenced_messages?: CollectionState
  forum_topics?: CollectionState
  album_groups?: any[]
  album_group_count?: number
  extended_evidence_compacted?: boolean
  admin_log?: CollectionState
  join_requests?: CollectionState
  invite_history?: CollectionState
  member_management?: CollectionState
  group_call?: CollectionState
  scheduled_messages?: CollectionState
}

type TreeGroup = {
  key: string
  label: string
  count: number
  icon: any
  dialogs: Dialog[]
}

type GroupMemberTreeGroup = {
  id: string
  name: string
  count: number
}

type MonthTimelineItem = {
  key: string
  label: string
  shortLabel: string
  count: number
  firstMessageId: number
  firstIndex: number
}

const IMG = /\.(jpg|jpeg|png|webp|gif|bmp)$/i
const VIDEO_FILE = /\.(mp4|webm|mov|mkv|m4v)$/i
const AUDIO_FILE = /\.(ogg|oga|mp3|m4a|aac|wav|flac|opus)$/i
const TELEGRAM_CHAT_BG = {
  backgroundColor: '#9bcaa8',
  // Local copy of Telegram's public tgme pattern, cached for offline forensic viewing.
  backgroundImage: `linear-gradient(135deg, rgba(226,226,117,.82) 0%, rgba(111,190,166,.78) 54%, rgba(238,237,177,.86) 100%), url("${telegramPatternUrl}")`,
  backgroundSize: 'cover, 720px auto',
  backgroundRepeat: 'no-repeat, repeat',
  backgroundBlendMode: 'normal, soft-light',
  backgroundAttachment: 'local',
}
const TELEGRAM_PANEL_STYLE = {
  height: 'min(860px, max(520px, calc(100dvh - 168px)))',
  maxHeight: 'calc(100dvh - 112px)',
}
const TELEGRAM_FULLSCREEN_STYLE = {
  height: 'calc(100dvh - 24px)',
  maxHeight: 'calc(100dvh - 24px)',
}

function dialogHasTag(d: Dialog, tag: string) {
  return (d.dialog_type_tags || []).includes(tag) || d.dialog_type === tag
}

function dialogGroupKey(d: Dialog) {
  if (dialogHasTag(d, 'saved_messages')) return 'saved'
  if (dialogHasTag(d, 'service_notifications')) return 'service'
  if (dialogHasTag(d, 'bot')) return 'bots'
  if (d.is_group || dialogHasTag(d, 'group_basic') || dialogHasTag(d, 'group_super') || dialogHasTag(d, 'group_forum')) return 'groups'
  if (d.is_channel || dialogHasTag(d, 'channel_public') || dialogHasTag(d, 'channel_private')) return 'channels'
  return 'private'
}

function isGroupDialog(d: Dialog) {
  return d.is_group || dialogHasTag(d, 'group_basic') || dialogHasTag(d, 'group_super') || dialogHasTag(d, 'group_forum') || dialogGroupKey(d) === 'groups'
}

function firstText(...values: any[]) {
  for (const v of values) {
    const s = String(v ?? '').trim()
    if (s) return s
  }
  return ''
}

function dialogLatestDate(d: Dialog) {
  const msgs = d.messages || []
  return d.latest_date || msgs[msgs.length - 1]?.date || ''
}

function groupRowSearchBlob(row: any) {
  return [
    row.id,
    row.name,
    row.type,
    row.username,
    row.ownerId,
    row.ownerName,
    row.notice,
    row.intro,
    row.joinedAt,
    row.latestAt,
  ].filter(Boolean).join('\n').toLowerCase()
}

function buildTreeGroups(dialogs: Dialog[]): TreeGroup[] {
  const defs = [
    { key: 'private', label: '私聊', icon: User },
    { key: 'bots', label: 'Bot / 机器人', icon: Bot },
    { key: 'groups', label: '群组 / Topic', icon: Users },
    { key: 'channels', label: '频道 / 讨论区', icon: Radio },
    { key: 'saved', label: '收藏夹', icon: Archive },
    { key: 'service', label: '服务通知', icon: ShieldCheck },
  ]
  return defs.map(def => ({
    ...def,
    count: dialogs.filter(d => dialogGroupKey(d) === def.key).reduce((n, d) => n + (d.count || d.messages?.length || 0), 0),
    dialogs: dialogs.filter(d => dialogGroupKey(d) === def.key),
  })).filter(g => g.dialogs.length > 0)
}

function highlight(text: string, q: string) {
  if (!q) return text.length > 220 ? text.slice(0, 220) + '…' : text
  const i = text.toLowerCase().indexOf(q.toLowerCase())
  if (i < 0) return text.length > 220 ? text.slice(0, 220) + '…' : text
  const start = Math.max(0, i - 40)
  return (
    <>
      {start > 0 && '…'}
      {text.slice(start, i)}
      <mark className="bg-accent/30 text-foreground rounded px-0.5">{text.slice(i, i + q.length)}</mark>
      {text.slice(i + q.length, i + q.length + 120)}
      {text.length > i + q.length + 120 && '…'}
    </>
  )
}

function messageOcrText(m?: Msg | null) {
  return (m?.media_ocr_text || m?.ocr_text || m?.image_text || '').trim()
}

function messageSearchBlob(m: Msg) {
  return [
    m.text,
    m.media_file,
    m.media_sha256,
    m.media,
    m.media_type,
    m.service_action_type,
    m.post_author,
    m.forward_info,
    m.reply_header,
    m.service_action,
    m.media_metadata,
    m.reaction_summary,
    m.entities,
    m.restriction_reason,
    m.factcheck,
    messageOcrText(m),
  ].filter(Boolean).map(value => typeof value === 'string' ? value : JSON.stringify(value)).join('\n').toLowerCase()
}

function victimAnchorsToText(anchors: any[] = []) {
  return anchors.map(a => `${a.victim_id || 'V001'}/${a.type || 'auto'}: ${a.value || ''}`).join('\n')
}

function matchLevelLabel(level: string) {
  if (level === 'strong') return '强命中'
  if (level === 'medium') return '中命中'
  if (level === 'weak') return '弱命中'
  return level || '未分级'
}

function matchLevelClass(level: string) {
  if (level === 'strong') return 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900/50 dark:bg-emerald-950/30 dark:text-emerald-300'
  if (level === 'medium') return 'border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-300'
  return 'border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-800 dark:bg-slate-900/40 dark:text-slate-300'
}

type VictimTab = 'identity' | 'communication' | 'money' | 'group' | 'content'

const VICTIM_TABS: { key: VictimTab; label: string; icon: any }[] = [
  { key: 'identity', label: '身份', icon: User },
  { key: 'communication', label: '通信', icon: Phone },
  { key: 'money', label: '资金', icon: Bookmark },
  { key: 'group', label: '群组/机器人', icon: Users },
  { key: 'content', label: '话术/文件', icon: FileText },
]

const VICTIM_FIELDS: Record<VictimTab, { key: string; label: string; type: string; placeholder: string }[]> = {
  identity: [
    { key: 'name', label: '姓名/昵称', type: '昵称', placeholder: '被害人姓名、昵称、备注名' },
    { key: 'id_card', label: '身份证号', type: '身份证号', placeholder: '完整/脱敏/前缀均可；前缀至少 6 位，例如 330482' },
    { key: 'tg_uid', label: 'TG 用户 ID', type: 'UID', placeholder: '例如 123456789' },
    { key: 'username', label: 'TG 用户名', type: '用户名', placeholder: '例如 @victim_user' },
  ],
  communication: [
    { key: 'phone', label: '手机号', type: '手机号', placeholder: '例如 +86138xxxx8888' },
    { key: 'contact_name', label: '通讯录名称', type: '昵称', placeholder: '手机通讯录或 TG 联系人显示名' },
    { key: 'service_account', label: '客服/对方账号', type: '用户名', placeholder: '对方客服 username / UID / 昵称' },
  ],
  money: [
    { key: 'amount', label: '转账金额', type: '金额', placeholder: '例如 1888.00' },
    { key: 'order', label: '订单/流水号', type: '订单号', placeholder: '支付订单号、交易流水号' },
    { key: 'wallet', label: '钱包/银行卡', type: '钱包', placeholder: 'USDT/TRON 地址、银行卡号、收款码识别值' },
  ],
  group: [
    { key: 'tg_link', label: '群/频道链接', type: '群链接', placeholder: '例如 https://t.me/xxxx' },
    { key: 'group_name', label: '群/频道名称', type: '话术', placeholder: '群名、频道名、讨论组名' },
    { key: 'bot', label: '机器人', type: '机器人', placeholder: '例如 @xxx_bot' },
  ],
  content: [
    { key: 'phrase', label: '关键话术', type: '话术', placeholder: '被害人截图中的原话、诱导语、客服回复' },
    { key: 'file_sha256', label: '文件 SHA256', type: 'SHA256', placeholder: '图片、APK、文档等文件哈希' },
    { key: 'link', label: '下载/业务链接', type: '链接', placeholder: 'APK 下载链接、H5 链接、短链' },
  ],
}

function victimLinesToForm(text: string) {
  const form: Record<string, string> = { victim_id: 'V001' }
  for (const line of String(text || '').split('\n')) {
    const raw = line.trim()
    if (!raw) continue
    const m = raw.match(/^([^/：:]+)\/?([^：:]*)[:：]\s*(.+)$/)
    if (!m) continue
    form.victim_id = m[1]?.trim() || form.victim_id
    const type = (m[2] || '').trim()
    const value = (m[3] || '').trim()
    for (const fields of Object.values(VICTIM_FIELDS)) {
      for (const f of fields) {
        if (type === f.type) {
          form[f.key] = [form[f.key], value].filter(Boolean).join('\n')
        }
      }
    }
  }
  return form
}

function splitVictimValues(value: string) {
  return String(value || '')
    .split(/\n+/)
    .map(v => v.trim())
    .filter(Boolean)
}

function victimFormToText(form: Record<string, string>) {
  const victim = (form.victim_id || 'V001').trim() || 'V001'
  const lines: string[] = []
  for (const fields of Object.values(VICTIM_FIELDS)) {
    for (const f of fields) {
      for (const value of splitVictimValues(form[f.key] || '')) {
        lines.push(`${victim}/${f.type}: ${value}`)
      }
    }
  }
  return lines.join('\n')
}

function Stat({ icon: Icon, label, value }: any) {
  return (
    <Card className="overflow-hidden border-border/80 bg-gradient-to-br from-white via-background to-sky-50/50 shadow-sm dark:from-background dark:via-background dark:to-sky-950/20">
      <CardContent className="relative py-3 flex items-center gap-3">
        <div className="grid place-items-center w-10 h-10 rounded-xl bg-accent/15 text-accent shadow-sm ring-1 ring-accent/10"><Icon size={18} /></div>
        <div>
          <div className="text-lg font-semibold leading-none">{value}</div>
          <div className="text-xs text-muted-foreground mt-0.5">{label}</div>
        </div>
      </CardContent>
    </Card>
  )
}

function InfoTile({ icon: Icon, label, value, hint, tone = 'sky', className = '' }: any) {
  const tones: Record<string, string> = {
    sky: 'bg-sky-50 text-sky-700 ring-sky-100 dark:bg-sky-950/30 dark:text-sky-300 dark:ring-sky-900/40',
    emerald: 'bg-emerald-50 text-emerald-700 ring-emerald-100 dark:bg-emerald-950/30 dark:text-emerald-300 dark:ring-emerald-900/40',
    amber: 'bg-amber-50 text-amber-700 ring-amber-100 dark:bg-amber-950/30 dark:text-amber-300 dark:ring-amber-900/40',
    violet: 'bg-violet-50 text-violet-700 ring-violet-100 dark:bg-violet-950/30 dark:text-violet-300 dark:ring-violet-900/40',
    slate: 'bg-slate-50 text-slate-700 ring-slate-100 dark:bg-slate-900/40 dark:text-slate-300 dark:ring-slate-800',
  }
  return (
    <div className={cn(
      'group rounded-xl border border-border/80 bg-gradient-to-br from-white via-background to-muted/25 p-3.5 shadow-sm transition hover:-translate-y-0.5 hover:shadow-md dark:from-background dark:via-background dark:to-muted/10',
      className,
    )}>
      <div className="flex items-start gap-3">
        <div className={cn('grid h-10 w-10 shrink-0 place-items-center rounded-xl ring-1', tones[tone] || tones.sky)}>
          <Icon size={18} />
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-xs text-muted-foreground">{label}</div>
          <div className="mt-1 break-all text-sm font-semibold leading-relaxed">{String(value ?? '—')}</div>
          {hint ? <div className="mt-1 text-[11px] leading-relaxed text-muted-foreground">{hint}</div> : null}
        </div>
      </div>
    </div>
  )
}

function initialsOf(value: any, fallback = 'TG') {
  const s = String(value || fallback).trim() || fallback
  return s.split(/\s+/).map(x => x[0]).join('').slice(0, 2).toUpperCase()
}

function avatarText(value: any, self?: boolean) {
  const s = String(value || '').trim()
  if (!s) return self ? 'ME' : 'TG'
  if (self) return initialsOf(s, 'ME')
  const latin = s.match(/[A-Za-z0-9]/)
  return (latin?.[0] || s[0] || 'T').toUpperCase()
}

function tgDisplayName(me?: any) {
  const parts = [me?.first_name, me?.last_name].filter(Boolean).join(' ').trim()
  return me?.name || parts || '—'
}

function tgNickname(me?: any) {
  const parts = [me?.first_name, me?.last_name].filter(Boolean).join(' ').trim()
  return parts || me?.name || '—'
}

function tgUsernameLabel(username?: string | null) {
  return username ? `@${username}` : '未设置 @username'
}

function localDate(value?: string) {
  if (!value) return ''
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value.slice(0, 10)
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(d).replace(/\//g, '-')
}

function localMonthKey(value?: string) {
  const day = localDate(value)
  if (!day || day.length < 7) return 'unknown'
  return day.slice(0, 7)
}

function monthLabel(key: string) {
  const m = /^(\d{4})-(\d{2})$/.exec(key)
  if (!m) return '未知月份'
  return `${m[1]}年${Number(m[2])}月`
}

function monthShortLabel(key: string) {
  const m = /^(\d{4})-(\d{2})$/.exec(key)
  if (!m) return '未知'
  return `${m[1]}.${Number(m[2])}`
}

function localDateTime(value?: string) {
  if (!value) return ''
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value.slice(0, 19).replace('T', ' ')
  const day = localDate(value)
  const time = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(d)
  return `${day} ${time}`
}

function messageTime(value?: string) {
  if (!value) return ''
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value.includes('T') ? value.split('T')[1]?.slice(0, 5) || '' : value.slice(11, 16)
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(d)
}

function messageAuthor(m: Msg, dialog?: Dialog | null, selfName?: string) {
  if (m.out) return selfName || '本机'
  if (m.sender_name) return m.sender_name
  if (dialog && !dialog.is_group && !dialog.is_channel) return dialog.name || String(m.sender_id || '')
  return String(m.sender_id || dialog?.name || 'peer')
}

function peerRefLabel(value: any): string {
  if (!value || typeof value !== 'object') return value ? String(value) : ''
  const id = value.user_id ?? value.channel_id ?? value.chat_id ?? value.id
  const kind = String(value._ || '').replace(/^Peer/, '')
  return [kind, id].filter(Boolean).join(' ') || ''
}

function forwardLabel(m: Msg): string {
  const info = m.forward_info || {}
  const source = peerRefLabel(info.from_id || info.saved_from_peer)
  const author = info.from_name || info.post_author
  const post = info.channel_post ? `消息 #${info.channel_post}` : ''
  return [source, author, post].filter(Boolean).join(' · ') || '来源未公开'
}

const SERVICE_ACTION_LABELS: Record<string, string> = {
  MessageActionChatCreate: '创建群组',
  MessageActionChannelCreate: '创建频道或超级群',
  MessageActionChatEditTitle: '修改会话名称',
  MessageActionChatEditPhoto: '修改会话头像',
  MessageActionChatDeletePhoto: '删除会话头像',
  MessageActionChatAddUser: '成员加入群组',
  MessageActionChatDeleteUser: '成员离开或被移除',
  MessageActionChatJoinedByLink: '通过邀请链接加入',
  MessageActionChatJoinedByRequest: '通过入群申请加入',
  MessageActionPinMessage: '置顶消息',
  MessageActionHistoryClear: '清空聊天历史',
  MessageActionPhoneCall: 'Telegram 通话',
  MessageActionScreenshotTaken: '截屏通知',
  MessageActionGroupCall: '群组通话状态变化',
  MessageActionInviteToGroupCall: '邀请加入群组通话',
  MessageActionSetMessagesTTL: '修改消息自动删除时间',
  MessageActionTopicCreate: '创建论坛主题',
  MessageActionTopicEdit: '编辑论坛主题',
  MessageActionPaymentSent: '付款事件',
  MessageActionPaymentSentMe: '收款事件',
  MessageActionPaymentRefunded: '退款事件',
  MessageActionBotAllowed: '授权机器人',
  MessageActionContactSignUp: '联系人注册 Telegram',
  MessageActionGiftPremium: '赠送 Telegram Premium',
  MessageActionGiftStars: '赠送 Telegram Stars',
  MessageActionGiveawayLaunch: '发起抽奖',
  MessageActionGiveawayResults: '抽奖结果',
}

function serviceActionLabel(m: Msg): string {
  const kind = m.service_action_type || String(m.service_action?._ || '')
  const action = m.service_action || {}
  const base = SERVICE_ACTION_LABELS[kind] || kind.replace(/^MessageAction/, '') || '服务事件'
  const ids = Array.isArray(action.users) ? action.users.join('、') : action.user_id || action.inviter_id || ''
  const title = action.title || action.message || ''
  const duration = action.duration ? `${action.duration} 秒` : ''
  return [base, ids ? `对象 ${ids}` : '', title, duration].filter(Boolean).join(' · ')
}

function mediaMetadataLabel(m: Msg): string {
  const meta = m.media_metadata || {}
  const kind = String(m.media_type || meta._ || m.media || '').replace(/^MessageMedia/, '')
  if (/Geo/i.test(kind)) {
    const geo = meta.geo || {}
    const lat = geo.lat ?? geo.latitude
    const lon = geo.long ?? geo.longitude
    return [kind, lat != null && lon != null ? `${lat}, ${lon}` : ''].filter(Boolean).join(' · ')
  }
  if (/Contact/i.test(kind)) return [kind, meta.first_name, meta.last_name, meta.phone_number].filter(Boolean).join(' · ')
  if (/Venue/i.test(kind)) return [kind, meta.title, meta.address].filter(Boolean).join(' · ')
  if (/Poll/i.test(kind)) return [kind, meta.poll?.question?.text || meta.poll?.question].filter(Boolean).join(' · ')
  if (/WebPage/i.test(kind)) return [kind, meta.webpage?.url, meta.webpage?.title].filter(Boolean).join(' · ')
  return kind
}

function hasMeaningfulValue(value: any): boolean {
  if (value == null || value === '') return false
  if (Array.isArray(value)) return value.some(hasMeaningfulValue)
  if (typeof value === 'object') return Object.values(value).some(hasMeaningfulValue)
  return true
}

function JsonDetails({ label, value }: { label: string; value: any }) {
  if (!hasMeaningfulValue(value)) return null
  return (
    <details className="group rounded-lg border border-border/80 bg-muted/20">
      <summary className="cursor-pointer select-none px-3 py-2 text-xs font-medium text-foreground marker:text-muted-foreground">
        {label}
      </summary>
      <pre className="max-h-72 overflow-auto border-t border-border/70 px-3 py-2 text-[11px] leading-5 text-muted-foreground whitespace-pre-wrap break-all">
        {JSON.stringify(value, null, 2)}
      </pre>
    </details>
  )
}

function EvidenceAvatar({ name, photo, className = 'h-12 w-12', textClassName = 'text-sm' }: { name: string; photo?: ProfilePhotoEvidence; className?: string; textClassName?: string }) {
  const [failed, setFailed] = useState(false)
  if (photo?.media_file && !failed) {
    return (
      <img
        src={api.tgMediaUrl(photo.media_file)}
        alt={`${name} 头像`}
        className={cn('shrink-0 rounded-full border border-white/70 object-cover shadow-sm', className)}
        onError={() => setFailed(true)}
      />
    )
  }
  return (
    <div className={cn('grid shrink-0 place-items-center rounded-full bg-sky-500 font-semibold text-white shadow-sm', className, textClassName)}>
      {avatarText(name)}
    </div>
  )
}

function EntityEvidenceCard({ detail, title = '实体完整资料' }: { detail?: EntityDetail | null; title?: string }) {
  if (!detail) {
    return (
      <Card><CardContent className="py-3 text-xs text-muted-foreground">当前历史封存没有 FullUser / FullChat / FullChannel 资料；重新采集后可补充。</CardContent></Card>
    )
  }
  const summary = detail.summary || {}
  const entity = detail.entity || {}
  const photos = detail.profile_photos || []
  const statusLabel: Record<string, string> = {
    collected: '已采集',
    error: '存在缺口',
    unsupported: '类型不支持',
    profile_photos_only: '仅头像历史',
    not_requested: '未请求',
  }
  const facts = [
    summary.participants_count != null ? `成员 ${summary.participants_count}` : '',
    summary.admins_count != null ? `管理员 ${summary.admins_count}` : '',
    summary.online_count != null ? `在线 ${summary.online_count}` : '',
    summary.common_chats_count != null ? `共同群 ${summary.common_chats_count}` : '',
    summary.requests_pending != null ? `待审批 ${summary.requests_pending}` : '',
    summary.slowmode_seconds != null ? `慢速 ${summary.slowmode_seconds}s` : '',
  ].filter(Boolean)
  return (
    <Card className="overflow-hidden border-violet-200/70 shadow-sm dark:border-violet-900/60">
      <div className="border-b border-violet-100 bg-gradient-to-r from-violet-50 via-background to-sky-50/50 px-4 py-3 dark:border-violet-900/50 dark:from-violet-950/30 dark:via-background dark:to-sky-950/20">
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2">
            <EvidenceAvatar name={entity.name || entity.title || String(entity.id || 'TG')} photo={photos.find(p => p.media_file)} className="h-10 w-10" />
            <div className="min-w-0">
              <div className="truncate text-sm font-semibold">{title}</div>
              <div className="mt-0.5 truncate text-[11px] text-muted-foreground">{detail.rpc || '未记录 RPC'} · {detail.full_type || entity.entity_class || detail.entity_type || '未知类型'}</div>
            </div>
          </div>
          <Badge className={cn('shrink-0 text-[10px]', detail.status === 'collected' ? 'bg-emerald-600' : detail.status === 'error' ? 'bg-rose-600' : 'bg-slate-600')}>
            {statusLabel[detail.status || ''] || detail.status || '历史数据'}
          </Badge>
        </div>
      </div>
      <CardContent className="space-y-3 py-3">
        {summary.about && <div className="rounded-lg border border-border/70 bg-muted/20 px-3 py-2 text-xs leading-5 whitespace-pre-wrap break-words">{String(summary.about)}</div>}
        {!!facts.length && <div className="flex flex-wrap gap-1.5">{facts.map(f => <Badge key={f} variant="outline">{f}</Badge>)}</div>}
        <div className="grid grid-cols-2 gap-2 text-xs">
          <div className="rounded-lg border border-border/70 bg-muted/20 px-2.5 py-2"><div className="text-[10px] text-muted-foreground">实体 ID</div><div className="mt-0.5 break-all font-mono font-medium">{entity.id ?? '—'}</div></div>
          <div className="rounded-lg border border-border/70 bg-muted/20 px-2.5 py-2"><div className="text-[10px] text-muted-foreground">头像历史</div><div className="mt-0.5 font-medium">{photos.length} 条 / {photos.filter(p => p.media_file).length} 文件</div></div>
          {summary.linked_chat_id != null && <div className="rounded-lg border border-border/70 bg-muted/20 px-2.5 py-2"><div className="text-[10px] text-muted-foreground">关联讨论区</div><div className="mt-0.5 break-all font-mono font-medium">{String(summary.linked_chat_id)}</div></div>}
          {summary.pinned_msg_id != null && <div className="rounded-lg border border-border/70 bg-muted/20 px-2.5 py-2"><div className="text-[10px] text-muted-foreground">置顶消息 ID</div><div className="mt-0.5 font-mono font-medium">{String(summary.pinned_msg_id)}</div></div>}
        </div>
        {!!photos.length && (
          <div>
            <div className="mb-1.5 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">头像历史</div>
            <div className="grid grid-cols-4 gap-2">
              {photos.slice(0, 12).map((photo, i) => photo.media_file ? (
                <a key={`${photo.photo_id}-${i}`} href={api.tgMediaUrl(photo.media_file)} target="_blank" rel="noreferrer" className="group overflow-hidden rounded-lg border border-border bg-muted/30" title={`${localDateTime(photo.date) || '未知时间'} · SHA256 ${photo.media_sha256 || '未下载'}`}>
                  <img src={api.tgMediaUrl(photo.media_file)} className="aspect-square w-full object-cover transition group-hover:scale-105" />
                </a>
              ) : (
                <div key={`${photo.photo_id}-${i}`} className="grid aspect-square place-items-center rounded-lg border border-dashed border-rose-300 bg-rose-50 p-1 text-center text-[9px] text-rose-700 dark:bg-rose-950/20">文件缺口</div>
              ))}
            </div>
            {photos.length > 12 && <div className="mt-1 text-[10px] text-muted-foreground">仅预览前 12 条；全部元数据见下方结构或封存 JSON。</div>}
          </div>
        )}
        {detail.raw_ref && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 px-3 py-2 text-xs dark:border-emerald-900/60 dark:bg-emerald-950/20">
            <div className="font-semibold text-emerald-800 dark:text-emerald-300">TL 完整资料固定层</div>
            <div className="mt-1 text-muted-foreground">记录 #{detail.raw_ref.record || '—'} · {detail.raw_ref.tl_type || detail.full_type || '未知类型'}</div>
            <div className="mt-1 break-all font-mono text-[11px] text-foreground">Payload SHA256：{detail.raw_ref.payload_sha256 || '—'}</div>
          </div>
        )}
        {!!detail.errors?.length && <div className="rounded-lg border border-rose-200 bg-rose-50/60 px-3 py-2 text-xs text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/20 dark:text-rose-300">存在 {detail.errors.length} 条采集缺口；展开错误结构核对。</div>}
        <div className="space-y-2">
          <JsonDetails label="Full* 关键字段" value={summary} />
          <JsonDetails label="完整规范化 Full* 结构" value={detail.full} />
          <JsonDetails label="关联实体与错误" value={{ related_user_ids: detail.related_user_ids, related_chat_ids: detail.related_chat_ids, errors: detail.errors }} />
          <JsonDetails label="头像历史元数据与完整 SHA256" value={photos} />
        </div>
      </CardContent>
    </Card>
  )
}

function secondsLabel(value: any) {
  const seconds = Math.max(0, Number(value) || 0)
  const minutes = Math.floor(seconds / 60)
  const rest = Math.floor(seconds % 60)
  return minutes ? `${minutes}:${String(rest).padStart(2, '0')}` : `${rest}s`
}

function MediaAttachment({ m, compact = false }: { m: Msg; compact?: boolean }) {
  const file = m.media_file || ''
  const url = file ? api.tgMediaUrl(file) : ''
  const detail = m.media_detail || {}
  const kind = String(detail.kind || m.media || '').toLowerCase()
  const audio = detail.audio || {}
  const video = detail.video || {}
  const sticker = detail.sticker || {}
  const isVoice = kind === 'voice' || audio.voice
  const isAudio = isVoice || kind === 'audio' || AUDIO_FILE.test(file)
  const isVideo = kind === 'video' || VIDEO_FILE.test(file)
  const isSticker = kind === 'sticker' || !!sticker.attribute_type
  const facts = [
    detail.mime_type,
    detail.size ? `${Number(detail.size).toLocaleString()} B` : '',
    audio.duration != null ? `${isVoice ? '语音' : '音频'} ${secondsLabel(audio.duration)}` : '',
    video.duration != null ? `视频 ${secondsLabel(video.duration)}` : '',
    video.width && video.height ? `${video.width}×${video.height}` : '',
    video.round_message ? '圆形视频' : '',
    video.supports_streaming ? '可流式播放' : '',
    sticker.alt ? `贴纸 ${sticker.alt}` : '',
  ].filter(Boolean)
  return (
    <div className="space-y-1.5">
      {file && isVideo && (
        <video controls preload="metadata" className={cn('mt-1 rounded-lg border border-border bg-black', compact ? 'max-h-56 max-w-[260px]' : 'max-h-[420px] max-w-[420px]')}>
          <source src={url} type={detail.mime_type || undefined} />
        </video>
      )}
      {file && isAudio && !isVideo && (
        <div className="rounded-lg border border-sky-200 bg-sky-50/80 p-2 dark:border-sky-900/60 dark:bg-sky-950/25">
          <div className="mb-1 text-[11px] font-medium text-sky-800 dark:text-sky-300">{isVoice ? '语音消息' : detail.file_name || '音频文件'}{audio.duration != null ? ` · ${secondsLabel(audio.duration)}` : ''}</div>
          <audio controls preload="metadata" className={cn('h-8', compact ? 'w-56' : 'w-72 max-w-full')} src={url} />
        </div>
      )}
      {file && !isVideo && !isAudio && (isSticker || IMG.test(file)) && (
        <a href={url} target="_blank" rel="noreferrer" className="block">
          <img src={url} className={cn('mt-1 rounded-md border border-border object-contain bg-background', isSticker ? 'max-h-56 max-w-[240px] border-0 bg-transparent' : compact ? 'max-h-56 max-w-[260px]' : 'max-h-[420px] max-w-[360px]')} />
        </a>
      )}
      {file && !isVideo && !isAudio && !isSticker && !IMG.test(file) && (
        <a href={url} target="_blank" rel="noreferrer" className="mt-2 inline-flex max-w-full items-center gap-1.5 rounded-md border border-border bg-background/70 px-2 py-1 text-xs text-accent hover:underline">
          <Paperclip size={12} /> <span className="truncate">{detail.file_name || file.split('/').pop()}</span>
        </a>
      )}
      {!!facts.length && <div className="flex max-w-md flex-wrap gap-1">{facts.map((fact, i) => <Badge key={`${fact}-${i}`} variant="outline" className="text-[9px]">{String(fact)}</Badge>)}</div>}
    </div>
  )
}

function collectionStatusLabel(state?: CollectionState) {
  const labels: Record<string, string> = {
    collected: '已采集',
    partial: '部分采集',
    permission_denied: '无权限',
    error: '采集失败',
    not_requested: '未选择',
    not_applicable: '不适用',
    pending: '处理中',
  }
  return labels[state?.status || ''] || state?.status || '历史批次未包含'
}

function collectionStatusClass(state?: CollectionState) {
  if (state?.status === 'collected') return 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900/60 dark:bg-emerald-950/25 dark:text-emerald-300'
  if (state?.status === 'partial') return 'border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900/60 dark:bg-amber-950/25 dark:text-amber-300'
  if (state?.status === 'permission_denied' || state?.status === 'error') return 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/25 dark:text-rose-300'
  return 'border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-800 dark:bg-slate-900/40 dark:text-slate-300'
}

function EvidenceFeature({ title, state, children }: { title: string; state?: CollectionState; children?: any }) {
  return (
    <details className="group overflow-hidden rounded-xl border border-border/80 bg-white/90 shadow-sm dark:bg-background/90">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2.5 text-xs font-medium marker:hidden">
        <ChevronRight size={13} className="shrink-0 text-muted-foreground transition group-open:rotate-90" />
        <span className="min-w-0 flex-1 truncate">{title}</span>
        <span className={cn('rounded-full border px-2 py-0.5 text-[10px]', collectionStatusClass(state))}>{collectionStatusLabel(state)}</span>
        <Badge variant="outline" className="text-[10px]">{state?.count || 0}</Badge>
      </summary>
      <div className="space-y-2 border-t border-border/70 bg-muted/10 px-3 py-2.5">
        <div className="text-[10px] text-muted-foreground">RPC：{state?.rpc || '历史批次未记录'}；空结果仅在状态为“已采集”时表示该采集时点未返回记录。</div>
        {children}
        {!!state?.errors?.length && <div className="rounded-lg border border-rose-200 bg-rose-50 px-2 py-1.5 text-[11px] text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/25 dark:text-rose-300">{state.errors.map((error, i) => <div key={i}>{error.error_type ? `${error.error_type}: ` : ''}{error.error || JSON.stringify(error)}</div>)}</div>}
      </div>
    </details>
  )
}

function DialogExtendedEvidence({ dialog }: { dialog: Dialog }) {
  const states = [
    dialog.referenced_messages,
    dialog.forum_topics,
    dialog.admin_log,
    dialog.join_requests,
    dialog.invite_history,
    dialog.member_management,
    dialog.group_call,
    dialog.scheduled_messages,
  ]
  const hasHistoricalShape = states.some(Boolean) || !!dialog.album_groups?.length || dialog.folder_id != null || dialog.archived || dialog.pinned
  if (!hasHistoricalShape) return null
  const references = (dialog.referenced_messages?.items || []) as Msg[]
  const topics = dialog.forum_topics?.items || []
  const adminEvents = dialog.admin_log?.items || []
  const joinRequests = dialog.join_requests?.items || []
  const invites = dialog.invite_history?.items || []
  const managedMembers = dialog.member_management?.items || []
  const callParticipants = dialog.group_call?.items || []
  const scheduled = (dialog.scheduled_messages?.items || []) as Msg[]
  const cards = [
    ['引用补全', dialog.referenced_messages],
    ['论坛主题', dialog.forum_topics],
    ['相册组', { status: dialog.album_groups ? 'collected' : 'not_requested', count: dialog.album_groups?.length || 0 }],
    ['管理日志', dialog.admin_log],
    ['入群申请', dialog.join_requests],
    ['邀请链接', dialog.invite_history],
    ['成员状态', dialog.member_management],
    ['群通话', dialog.group_call],
    ['定时消息', dialog.scheduled_messages],
  ] as Array<[string, CollectionState | undefined]>
  return (
    <div className="mb-4 overflow-hidden rounded-2xl border border-sky-200/80 bg-white/80 shadow-sm backdrop-blur dark:border-sky-900/60 dark:bg-background/80">
      <div className="border-b border-sky-100 bg-gradient-to-r from-sky-50 via-white to-violet-50 px-4 py-3 dark:border-sky-900/50 dark:from-sky-950/25 dark:via-background dark:to-violet-950/20">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="text-sm font-semibold text-slate-900 dark:text-slate-100">会话扩展证据面</div>
            <div className="mt-0.5 text-[10px] text-muted-foreground">所有结果均来自本地封存；权限缺口、不适用与未选择分开显示。</div>
          </div>
          <div className="flex flex-wrap gap-1">
            {dialog.archived && <Badge variant="outline">已归档</Badge>}
            {dialog.pinned && <Badge variant="outline">会话置顶</Badge>}
            {dialog.folder_id != null && <Badge variant="outline">folder {dialog.folder_id}</Badge>}
          </div>
        </div>
        <div className="mt-2 grid grid-cols-3 gap-1.5 md:grid-cols-5 xl:grid-cols-9">
          {cards.map(([label, state]) => <div key={label} className="rounded-lg border border-white/80 bg-white/75 px-2 py-1.5 text-center shadow-sm dark:border-border dark:bg-background/70"><div className="text-[9px] text-muted-foreground">{label}</div><div className="text-sm font-semibold">{state?.count || 0}</div><div className={cn('mt-0.5 text-[8px]', state?.status === 'collected' ? 'text-emerald-600' : state?.status === 'partial' ? 'text-amber-600' : state?.status === 'permission_denied' || state?.status === 'error' ? 'text-rose-600' : 'text-slate-500')}>{collectionStatusLabel(state)}</div></div>)}
        </div>
      </div>
      <div className="grid gap-2 p-3 md:grid-cols-2 xl:grid-cols-3">
        <EvidenceFeature title="引用消息补全" state={dialog.referenced_messages}>
          {references.slice(0, 20).map(message => <div key={message.id} className="rounded-lg border border-border/70 bg-background px-2 py-1.5 text-[11px]"><span className="font-mono text-accent">#{message.id}</span> · {message.text || `[${message.media || '无正文'}]`}<div className="text-[9px] text-muted-foreground">{localDateTime(message.date) || '时间未知'} · TL #{message.raw_ref?.record || '—'}</div></div>)}
          {!references.length && <div className="text-[11px] text-muted-foreground">本批次没有额外补取的引用目标；目标也可能已在主时间线中。</div>}
        </EvidenceFeature>
        <EvidenceFeature title="论坛 Topic 与楼层" state={dialog.forum_topics}>
          {topics.slice(0, 20).map((topic: any) => <div key={topic.topic_id} className="rounded-lg border border-violet-200 bg-violet-50/60 px-2 py-1.5 text-[11px] dark:border-violet-900/60 dark:bg-violet-950/20"><div className="font-medium">#{topic.topic_id} · {topic.title || '无标题 Topic'}</div><div className="mt-0.5 text-muted-foreground">观测楼层 {topic.reply_count_observed || 0} · {topic.closed ? '已关闭' : '开放'}{topic.pinned ? ' · 已置顶' : ''}</div>{(topic.replies || []).slice(-3).map((reply: Msg) => <div key={reply.id} className="mt-1 truncate border-l-2 border-violet-300 pl-1.5">#{reply.id} {reply.text || `[${reply.media || '媒体'}]`}</div>)}</div>)}
        </EvidenceFeature>
        <EvidenceFeature title="群管理日志" state={dialog.admin_log}>
          {adminEvents.slice(0, 30).map((event: any) => <div key={event.event_id} className="rounded-lg border border-border/70 bg-background px-2 py-1.5 text-[11px]"><span className="font-medium">{String(event.action_type || '').replace('ChannelAdminLogEventAction', '') || '未知动作'}</span> · 操作人 {event.user_id || '—'}<div className="text-[9px] text-muted-foreground">事件 #{event.event_id} · {localDateTime(event.date) || '时间未知'}</div></div>)}
        </EvidenceFeature>
        <EvidenceFeature title="待处理入群申请" state={dialog.join_requests}>
          {joinRequests.slice(0, 30).map((item: any, i: number) => <div key={`${item.user_id}-${i}`} className="flex items-center justify-between gap-2 rounded-lg border border-border/70 bg-background px-2 py-1.5 text-[11px]"><div><span className="font-medium">{item.user?.name || item.user?.username || item.user_id}</span>{item.about && <div className="text-muted-foreground">{item.about}</div>}</div><div className="text-right text-[9px] text-muted-foreground">UID {item.user_id}<br />{localDateTime(item.date) || '时间未知'}</div></div>)}
        </EvidenceFeature>
        <EvidenceFeature title="邀请链接与使用情况" state={dialog.invite_history}>
          {invites.slice(0, 30).map((invite: any, i: number) => <div key={`${invite.link}-${i}`} className="rounded-lg border border-border/70 bg-background px-2 py-1.5 text-[11px]"><div className="break-all font-mono text-accent">{invite.link || '链接字段缺失'}</div><div className="mt-1 flex flex-wrap gap-1"><Badge variant="outline">使用 {invite.usage || 0}</Badge><Badge variant="outline">申请 {invite.requested || 0}</Badge>{invite.revoked && <Badge variant="outline">已撤销</Badge>}{invite.permanent && <Badge variant="outline">永久</Badge>}</div><div className="mt-1 text-[9px] text-muted-foreground">管理员 {invite.admin?.name || invite.admin_id || '—'} · 已固定使用人 {invite.usage_details?.count || 0}</div></div>)}
        </EvidenceFeature>
        <EvidenceFeature title="成员管理状态" state={dialog.member_management}>
          {managedMembers.slice(0, 30).map((member: any, i: number) => <div key={`${member.user_id}-${i}`} className="rounded-lg border border-border/70 bg-background px-2 py-1.5 text-[11px]"><div className="font-medium">{member.name || member.username || member.user_id}</div><div className="mt-1 flex flex-wrap gap-1">{(member.categories || []).map((category: string) => <Badge key={category} variant="outline">{category}</Badge>)}</div></div>)}
        </EvidenceFeature>
        <EvidenceFeature title="群语音 / 视频通话" state={dialog.group_call}>
          {dialog.group_call?.call_present === false && <div className="text-[11px] text-muted-foreground">采集时点的 FullChat / FullChannel 未返回活动群通话。</div>}
          {dialog.group_call?.call && <div className="flex flex-wrap gap-1"><Badge variant="outline">报告参与者 {dialog.group_call.reported_participants_count || 0}</Badge>{dialog.group_call.call.title && <Badge variant="outline">{dialog.group_call.call.title}</Badge>}{dialog.group_call.call.schedule_date && <Badge variant="outline">预约 {localDateTime(dialog.group_call.call.schedule_date)}</Badge>}</div>}
          {callParticipants.slice(0, 30).map((participant: any, i: number) => <div key={`${participant.peer_id}-${i}`} className="rounded-lg border border-border/70 bg-background px-2 py-1.5 text-[11px]">Peer {participant.peer_id || '—'} · {participant.video_joined ? '视频' : '语音'} · {participant.muted ? '静音' : '未静音'}<div className="text-[9px] text-muted-foreground">{localDateTime(participant.active_date || participant.date) || '时间未知'}</div></div>)}
        </EvidenceFeature>
        <EvidenceFeature title="定时消息" state={dialog.scheduled_messages}>
          {scheduled.slice(0, 30).map(message => <div key={message.id} className="rounded-lg border border-border/70 bg-background px-2 py-1.5 text-[11px]"><span className="font-mono text-accent">#{message.id}</span> · {message.text || `[${message.media || '媒体'}]`}<div className="text-[9px] text-muted-foreground">计划时间 {localDateTime(message.date) || '未知'}</div></div>)}
        </EvidenceFeature>
        <EvidenceFeature title="相册组与归档关系" state={{ status: dialog.album_groups ? 'collected' : 'not_requested', count: dialog.album_groups?.length || 0, rpc: 'derived from Message.grouped_id' }}>
          {(dialog.album_groups || []).slice(0, 30).map((album: any) => <div key={album.grouped_id} className="rounded-lg border border-border/70 bg-background px-2 py-1.5 text-[11px]"><div className="font-medium">grouped_id {album.grouped_id} · {album.observed_count || 0} 项</div><div className="mt-0.5 text-[9px] text-muted-foreground">消息 {album.message_ids?.join(', ') || '—'} · 下载 {album.downloaded_count || 0} · 边界 {album.boundary_complete === true ? '完整' : '未知'}</div></div>)}
          <JsonDetails label="会话 folder / archive 原始结构" value={{ folder_id: dialog.folder_id, archived: dialog.archived, pinned: dialog.pinned, unread_mark: dialog.unread_mark, dialog_metadata: dialog.dialog_metadata }} />
        </EvidenceFeature>
      </div>
    </div>
  )
}

function AccountPrivateEvidence({ drafts, folders }: { drafts?: CollectionState; folders?: CollectionState }) {
  if (!drafts && !folders) return null
  return (
    <Card className="overflow-hidden border-amber-200/80 shadow-sm dark:border-amber-900/60">
      <div className="border-b border-amber-100 bg-gradient-to-r from-amber-50 via-background to-sky-50/50 px-4 py-3 dark:border-amber-900/50 dark:from-amber-950/25 dark:to-sky-950/20">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="text-sm font-semibold">草稿、会话文件夹与归档关系</div>
            <div className="mt-0.5 text-[10px] text-muted-foreground">账号私有组织数据，独立于普通消息时间线固定。</div>
          </div>
          <div className="flex gap-1"><Badge variant="outline">草稿 {drafts?.count || 0}</Badge><Badge variant="outline">文件夹记录 {folders?.count || 0}</Badge></div>
        </div>
      </div>
      <CardContent className="grid gap-3 py-3 lg:grid-cols-2">
        <EvidenceFeature title="草稿箱" state={drafts}>
          {(drafts?.items || []).map((item: any, i: number) => <div key={`${item.peer_id}-${i}`} className="rounded-lg border border-border/70 bg-background px-2.5 py-2 text-xs"><div className="flex items-center justify-between gap-2"><span className="font-medium">会话 {item.peer_id ?? '未知'}</span><Badge variant="outline">{String(item.draft_type || '').replace('DraftMessage', '') || 'Draft'}</Badge></div><div className="mt-1 whitespace-pre-wrap break-words text-foreground/80">{item.draft?.message || '空草稿 / 清除记录'}</div><div className="mt-1 text-[9px] text-muted-foreground">{localDateTime(item.draft?.date) || '时间未知'} · TL #{item.raw_ref?.record || '—'}</div></div>)}
        </EvidenceFeature>
        <EvidenceFeature title="文件夹、主列表 / 归档置顶" state={folders}>
          {(folders?.items || []).map((item: any, i: number) => item.kind === 'filter' ? <div key={i} className="rounded-lg border border-border/70 bg-background px-2.5 py-2 text-xs"><div className="font-medium">筛选器 {item.filter_id ?? item.position} · {item.filter_type}</div><div className="mt-1 text-[10px] text-muted-foreground">{item.filter?.title?.text || item.filter?.title || '默认文件夹'} · 固定 {item.filter?.pinned_peers?.length || 0} · 包含 {item.filter?.include_peers?.length || 0} · 排除 {item.filter?.exclude_peers?.length || 0}</div></div> : <div key={i} className="rounded-lg border border-border/70 bg-background px-2.5 py-2 text-xs"><div className="font-medium">{item.dialog_name || item.folder_label || `会话 ${item.dialog_id || '—'}`}</div><div className="mt-1 break-all text-[10px] text-muted-foreground">{item.archived ? '归档' : '主列表'} · folder {item.folder_id ?? 0} · {item.pinned ? '已置顶' : '未置顶'}</div></div>)}
          <JsonDetails label="完整文件夹 / 归档结构" value={folders?.items} />
        </EvidenceFeature>
      </CardContent>
    </Card>
  )
}

function Bubble({ m, dialog, selfName, active, query, onSelect }: { m: Msg; dialog?: Dialog | null; selfName?: string; active?: boolean; query?: string; onSelect?: () => void }) {
  const self = m.out
  const author = messageAuthor(m, dialog, selfName)
  const ocrText = messageOcrText(m)
  const ocrHit = !!query?.trim() && ocrText.toLowerCase().includes(query.trim().toLowerCase())
  const meta = `${author}${!self && m.sender_id ? `(${m.sender_id})` : ''}(${localDateTime(m.date) || '未知时间'})`
  const resolvedReply = m.reply_to_msg_id
    ? [...(dialog?.messages || []), ...((dialog?.referenced_messages?.items || []) as Msg[])].find(item => Number(item.id) === Number(m.reply_to_msg_id))
    : undefined
  const isServiceAction = !!(m.service_action_type || m.service_action)
  if (isServiceAction) {
    return (
      <motion.button
        id={`tg-msg-${m.id}`}
        type="button"
        initial={{ opacity: 0, y: 4 }}
        animate={{ opacity: 1, y: 0 }}
        onClick={onSelect}
        className={cn(
          'mx-auto my-2 flex max-w-[82%] items-center gap-3 rounded-2xl border px-4 py-2.5 text-left shadow-sm backdrop-blur transition',
          'border-sky-200/80 bg-sky-50/90 text-sky-950 hover:border-sky-300 dark:border-sky-900/70 dark:bg-sky-950/40 dark:text-sky-100',
          active && 'ring-2 ring-sky-300 ring-offset-2 ring-offset-background',
        )}
      >
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-sky-600 text-white shadow-sm"><Radio size={16} /></span>
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold">{serviceActionLabel(m)}</span>
          <span className="mt-0.5 block text-[11px] text-sky-700/80 dark:text-sky-300/80">
            {localDateTime(m.date) || '未知时间'} · 消息 #{m.id}{m.raw_ref?.record ? ` · TL #${m.raw_ref.record}` : ''}
          </span>
        </span>
      </motion.button>
    )
  }
  const avatar = (
    <div className={cn(
      'mt-5 grid h-10 w-10 place-items-center rounded-full text-sm font-semibold text-white shrink-0 shadow-sm',
      self ? 'bg-[#56a6df]' : 'bg-[#5bbd4a]',
    )}>
      {avatarText(author, self)}
    </div>
  )
  return (
    <motion.div
      id={`tg-msg-${m.id}`}
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      className={cn(
        'flex w-full gap-2 px-2 py-1 cursor-pointer transition',
        self ? 'justify-end' : 'justify-start',
      )}
      onClick={onSelect}
    >
      {!self && avatar}
      <div className={cn('flex min-w-0 max-w-[72%] flex-col', self ? 'items-end' : 'items-start')}>
        <div className={cn('mb-1 max-w-full truncate text-sm font-medium text-[#2385d7]', self && 'text-right text-[#1580c4]')}>
          {meta}
        </div>
        <div
          className={cn(
            'relative w-fit max-w-full rounded-[10px] border px-3 py-1.5 shadow-sm transition',
            self
              ? 'rounded-br-[4px] border-[#d5e9b8] bg-[#effdde] dark:border-emerald-800 dark:bg-emerald-950/40'
              : 'rounded-bl-[4px] border-white bg-white dark:bg-card',
            active ? 'ring-2 ring-sky-300 ring-offset-1 ring-offset-background' : 'hover:border-sky-200',
          )}
        >
          <span
            className={cn(
              'absolute bottom-1 h-3 w-3 rotate-45 border-b shadow-sm',
              self
                ? '-right-1 border-r border-[#d5e9b8] bg-[#effdde] dark:border-emerald-800 dark:bg-emerald-950/40'
                : '-left-1 border-l border-white bg-white dark:bg-card',
            )}
          />
          <div className="relative z-10 space-y-1 text-left">
            {m.forwarded && (
              <div className="rounded-md border-l-2 border-sky-400 bg-sky-50/70 px-2 py-1 text-[11px] text-sky-800 dark:bg-sky-950/20 dark:text-sky-300">
                <div className="font-semibold uppercase tracking-wide">转发消息</div>
                <div className="mt-0.5 break-words opacity-80">{forwardLabel(m)}</div>
              </div>
            )}
            {m.reply_to_msg_id && (
              <div className="max-w-[420px] border-l-2 border-[#65a9d7] bg-sky-50/60 px-2 py-1 text-xs text-muted-foreground dark:bg-sky-950/20">
                <div className="font-medium text-[#2385d7]">引用消息 #{m.reply_to_msg_id} · {resolvedReply ? '已补全' : m.reply_resolution?.status === 'unavailable' ? '目标不可得' : '历史批次未补取'}</div>
                {resolvedReply && <div className="mt-0.5 line-clamp-2 break-words text-foreground/75">{resolvedReply.text || `[${resolvedReply.media || resolvedReply.media_type || '服务消息'}]`} · {localDateTime(resolvedReply.date) || '时间未知'}</div>}
              </div>
            )}
            {m.text && (
              <div className="whitespace-pre-wrap break-words pr-12 text-[14px] leading-6 text-foreground">
                {query?.trim() ? highlight(m.text, query) : m.text}
              </div>
            )}
            {(m.media_file || m.media_detail) && <MediaAttachment m={m} />}
            {(m.media_type || m.media) && (
              <div className="inline-flex max-w-full items-center gap-1 rounded-md bg-slate-100/80 px-1.5 py-0.5 text-[11px] text-slate-600 dark:bg-slate-900/70 dark:text-slate-300">
                <Paperclip size={10} /> <span className="truncate">{mediaMetadataLabel(m) || m.media}</span>
              </div>
            )}
            {m.media_error && <div className="rounded-md border border-rose-200 bg-rose-50 px-2 py-1 text-[11px] text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/30 dark:text-rose-300">媒体下载失败：{m.media_error}</div>}
            {ocrHit && (
              <div className="rounded-md border border-amber-300/70 bg-amber-50/90 px-2 py-1 text-xs text-amber-950">
                OCR 命中：{highlight(ocrText, query || '')}
              </div>
            )}
            {(m.media_sha256 || m.edit_date) && (
              <div className="text-[10px] text-muted-foreground break-all">
                {m.edit_date ? 'edited' : ''}{m.edit_date && m.media_sha256 ? ' · ' : ''}{m.media_sha256 ? `sha256 ${m.media_sha256}` : ''}
              </div>
            )}
            {!!m.reaction_summary?.length && (
              <div className="flex flex-wrap gap-1 pt-0.5">
                {m.reaction_summary.map((r, i) => (
                  <span key={`${r.type}-${r.value}-${i}`} className={cn('rounded-full border px-2 py-0.5 text-[11px]', r.chosen ? 'border-sky-300 bg-sky-50 text-sky-700 dark:bg-sky-950/30 dark:text-sky-300' : 'border-border bg-background/60 text-muted-foreground')}>
                    {r.value || r.type} {r.count || 0}
                  </span>
                ))}
              </div>
            )}
            {(m.views != null || m.forwards != null || m.reply_count != null || m.flags?.pinned || m.flags?.noforwards) && (
              <div className="flex flex-wrap gap-x-2 gap-y-0.5 pr-12 text-[10px] text-muted-foreground">
                {m.views != null && <span>阅读 {m.views}</span>}
                {m.forwards != null && <span>转发 {m.forwards}</span>}
                {m.reply_count != null && <span>回复 {m.reply_count}</span>}
                {m.flags?.pinned && <span className="text-amber-700 dark:text-amber-300">已置顶</span>}
                {m.flags?.noforwards && <span className="text-rose-700 dark:text-rose-300">禁止转发</span>}
                {m.raw_ref?.record && <span>TL #{m.raw_ref.record}</span>}
              </div>
            )}
            <div className="absolute bottom-0 right-0 flex items-center gap-0.5 pl-2 text-[12px] leading-4 text-[#6fa85e] tabular-nums">
              <span>{messageTime(m.date)}</span>
              {self && <span className="text-[#4da3d9]">✓✓</span>}
            </div>
          </div>
        </div>
      </div>
      {self && avatar}
    </motion.div>
  )
}

function AlbumBubble({ messages, dialog, selfName, onSelect }: { messages: Msg[]; dialog?: Dialog | null; selfName?: string; onSelect?: (m: Msg) => void }) {
  const first = messages[0]
  const self = !!first?.out
  const author = messageAuthor(first, dialog, selfName)
  return (
    <motion.div initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} className={cn('flex w-full gap-2 px-2 py-1', self ? 'justify-end' : 'justify-start')}>
      <div className={cn('min-w-0 max-w-[78%]', self && 'text-right')}>
        <div className="mb-1 text-sm font-medium text-[#2385d7]">{author} · 相册组 {first?.grouped_id} · {messages.length} 项</div>
        <div className={cn('grid overflow-hidden rounded-xl border p-1 shadow-sm', messages.length === 2 ? 'grid-cols-2' : 'grid-cols-2 md:grid-cols-3', self ? 'border-[#d5e9b8] bg-[#effdde]' : 'border-white bg-white dark:bg-card')}>
          {messages.map(message => (
            <button key={message.id} type="button" className="min-w-0 rounded-lg p-1 text-left transition hover:bg-sky-50/70 dark:hover:bg-sky-950/20" onClick={() => onSelect?.(message)}>
              <MediaAttachment m={message} compact />
              {message.text && <div className="mt-1 line-clamp-2 text-xs">{message.text}</div>}
              <div className="mt-1 text-[9px] text-muted-foreground break-all">#{message.id} · {messageTime(message.date)}{message.media_sha256 ? ` · SHA256 ${message.media_sha256}` : ''}</div>
            </button>
          ))}
        </div>
        <div className="mt-1 text-[10px] text-muted-foreground">相册边界：未知；仅固定当前采集选择范围内观测到的 grouped_id 成员。</div>
      </div>
    </motion.div>
  )
}

function groupMessageRows(rows: Msg[], albumGroups: any[] = []) {
  const out: Array<{ type: 'day' | 'msg' | 'album'; label?: string; msg?: Msg; messages?: Msg[] }> = []
  let lastDay = ''
  const albumIds = new Set(albumGroups.map(group => String(group.grouped_id)))
  const emittedAlbums = new Set<string>()
  for (const m of rows) {
    const day = localDate(m.date) || '未知日期'
    if (day !== lastDay) {
      out.push({ type: 'day', label: day })
      lastDay = day
    }
    const groupedId = m.grouped_id != null ? String(m.grouped_id) : ''
    if (groupedId && albumIds.has(groupedId)) {
      if (emittedAlbums.has(groupedId)) continue
      emittedAlbums.add(groupedId)
      const messages = rows.filter(item => String(item.grouped_id ?? '') === groupedId)
      out.push({ type: 'album', messages })
      continue
    }
    out.push({ type: 'msg', msg: m })
  }
  return out
}

function DaySeparator({ label }: { label: string }) {
  return (
    <div className="py-5 text-center text-xs text-muted-foreground">
      <span className="rounded-full bg-white/70 px-3 py-1 shadow-sm backdrop-blur-sm dark:bg-background/70">{label}</span>
    </div>
  )
}

function MonthTimelineRail({
  items,
  activeMonth,
  onJump,
}: {
  items: MonthTimelineItem[]
  activeMonth?: string
  onJump: (item: MonthTimelineItem) => void
}) {
  if (items.length < 2) return null
  return (
    <div className="pointer-events-none absolute bottom-4 right-3 top-4 z-20 hidden lg:flex">
      <div className="pointer-events-auto my-auto max-h-full overflow-y-auto rounded-full border border-white/60 bg-white/45 px-1.5 py-2 shadow-sm backdrop-blur-md dark:border-slate-800/70 dark:bg-slate-950/45">
        <div className="flex flex-col items-center gap-1">
          {items.map(item => (
            <button
              key={item.key}
              type="button"
              title={`${item.label} · ${item.count} 条`}
              onClick={() => onJump(item)}
              className={cn(
                'min-w-11 rounded-full px-2 py-1 text-[11px] leading-none transition',
                activeMonth === item.key
                  ? 'bg-[#1ca7ec] text-white shadow-sm'
                  : 'bg-white/70 text-slate-600 hover:bg-sky-50 hover:text-sky-700 dark:bg-slate-900/70 dark:text-slate-300',
              )}
            >
              {item.shortLabel}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}

type TreeTone = 'sky' | 'indigo' | 'emerald' | 'cyan' | 'amber' | 'violet' | 'yellow' | 'rose' | 'fuchsia' | 'slate'

const TREE_TONES: Record<TreeTone, { row: string; icon: string; count: string }> = {
  sky: {
    row: 'text-sky-900 hover:bg-sky-50/90 dark:text-sky-100 dark:hover:bg-sky-950/30',
    icon: 'bg-sky-100 text-sky-700 ring-sky-200 dark:bg-sky-950/50 dark:text-sky-300 dark:ring-sky-900/60',
    count: 'bg-sky-100/80 text-sky-700 dark:bg-sky-950/50 dark:text-sky-300',
  },
  indigo: {
    row: 'text-indigo-900 hover:bg-indigo-50/90 dark:text-indigo-100 dark:hover:bg-indigo-950/30',
    icon: 'bg-indigo-100 text-indigo-700 ring-indigo-200 dark:bg-indigo-950/50 dark:text-indigo-300 dark:ring-indigo-900/60',
    count: 'bg-indigo-100/80 text-indigo-700 dark:bg-indigo-950/50 dark:text-indigo-300',
  },
  emerald: {
    row: 'text-emerald-900 hover:bg-emerald-50/90 dark:text-emerald-100 dark:hover:bg-emerald-950/30',
    icon: 'bg-emerald-100 text-emerald-700 ring-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:ring-emerald-900/60',
    count: 'bg-emerald-100/80 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300',
  },
  cyan: {
    row: 'text-cyan-900 hover:bg-cyan-50/90 dark:text-cyan-100 dark:hover:bg-cyan-950/30',
    icon: 'bg-cyan-100 text-cyan-700 ring-cyan-200 dark:bg-cyan-950/50 dark:text-cyan-300 dark:ring-cyan-900/60',
    count: 'bg-cyan-100/80 text-cyan-700 dark:bg-cyan-950/50 dark:text-cyan-300',
  },
  amber: {
    row: 'text-amber-950 hover:bg-amber-50/90 dark:text-amber-100 dark:hover:bg-amber-950/30',
    icon: 'bg-amber-100 text-amber-700 ring-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:ring-amber-900/60',
    count: 'bg-amber-100/80 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300',
  },
  violet: {
    row: 'text-violet-900 hover:bg-violet-50/90 dark:text-violet-100 dark:hover:bg-violet-950/30',
    icon: 'bg-violet-100 text-violet-700 ring-violet-200 dark:bg-violet-950/50 dark:text-violet-300 dark:ring-violet-900/60',
    count: 'bg-violet-100/80 text-violet-700 dark:bg-violet-950/50 dark:text-violet-300',
  },
  yellow: {
    row: 'text-yellow-950 hover:bg-yellow-50/90 dark:text-yellow-100 dark:hover:bg-yellow-950/30',
    icon: 'bg-yellow-100 text-yellow-700 ring-yellow-200 dark:bg-yellow-950/50 dark:text-yellow-300 dark:ring-yellow-900/60',
    count: 'bg-yellow-100/80 text-yellow-700 dark:bg-yellow-950/50 dark:text-yellow-300',
  },
  rose: {
    row: 'text-rose-900 hover:bg-rose-50/90 dark:text-rose-100 dark:hover:bg-rose-950/30',
    icon: 'bg-rose-100 text-rose-700 ring-rose-200 dark:bg-rose-950/50 dark:text-rose-300 dark:ring-rose-900/60',
    count: 'bg-rose-100/80 text-rose-700 dark:bg-rose-950/50 dark:text-rose-300',
  },
  fuchsia: {
    row: 'text-fuchsia-900 hover:bg-fuchsia-50/90 dark:text-fuchsia-100 dark:hover:bg-fuchsia-950/30',
    icon: 'bg-fuchsia-100 text-fuchsia-700 ring-fuchsia-200 dark:bg-fuchsia-950/50 dark:text-fuchsia-300 dark:ring-fuchsia-900/60',
    count: 'bg-fuchsia-100/80 text-fuchsia-700 dark:bg-fuchsia-950/50 dark:text-fuchsia-300',
  },
  slate: {
    row: 'text-slate-800 hover:bg-slate-100/80 dark:text-slate-100 dark:hover:bg-slate-900/50',
    icon: 'bg-slate-100 text-slate-600 ring-slate-200 dark:bg-slate-900 dark:text-slate-300 dark:ring-slate-800',
    count: 'bg-slate-100 text-slate-600 dark:bg-slate-900 dark:text-slate-300',
  },
}

const TREE_GROUP_TONES: Record<string, TreeTone> = {
  private: 'sky',
  bots: 'amber',
  groups: 'violet',
  channels: 'cyan',
  saved: 'yellow',
  service: 'rose',
}

function EvidenceTree({
  accountLabel,
  dialogs,
  groupMemberGroups,
  selectedMemberGroupId,
  selectedId,
  query,
  onSelect,
  activeSection,
  onOpenProfile,
  onOpenSessions,
  onOpenContacts,
  onOpenGroups,
  onOpenGroupMembers,
  onOpenMedia,
  onOpenSeal,
  stats,
}: {
  accountLabel: string
  dialogs: Dialog[]
  groupMemberGroups: GroupMemberTreeGroup[]
  selectedMemberGroupId: string | null
  selectedId: number | null
  query: string
  onSelect: (id: number) => void
  activeSection?: string
  onOpenProfile: () => void
  onOpenSessions: () => void
  onOpenContacts: (kind: 'contacts_tg' | 'contacts_saved' | 'contacts_frequent') => void
  onOpenGroups: () => void
  onOpenGroupMembers: (dialogId: string) => void
  onOpenMedia: () => void
  onOpenSeal: () => void
  stats?: any
}) {
  const [open, setOpen] = useState<Record<string, boolean>>({
    root: true,
    profile: true,
    contacts: true,
    group_members: false,
    private: true,
    bots: true,
    groups: true,
    channels: true,
    saved: true,
    service: true,
    media: false,
    seal: false,
  })
  const toggle = (key: string) => setOpen(v => ({ ...v, [key]: !v[key] }))
  const groups = buildTreeGroups(dialogs)
  const branchKeys = ['root', 'profile', 'contacts', 'group_members', ...groups.map(group => group.key)]
  const setAllBranches = (expanded: boolean) => setOpen(current => {
    const next = { ...current }
    for (const key of branchKeys) next[key] = expanded
    return next
  })
  const q = query.trim()

  const Row = ({ depth = 0, icon: Icon, label, count, active, onClick, branchKey, tone = 'slate' }: any) => {
    const palette = TREE_TONES[tone as TreeTone] || TREE_TONES.slate
    return (
      <button
        onClick={onClick || (branchKey ? () => toggle(branchKey) : undefined)}
        className={cn(
          'group flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-sm transition',
          active ? 'bg-sky-500 text-white shadow-sm ring-1 ring-sky-500' : palette.row,
          branchKey && !active && 'font-medium',
        )}
        style={{ paddingLeft: 8 + depth * 16 }}
        title={label}
      >
        <span className={cn('grid h-4 w-4 shrink-0 place-items-center', active ? 'text-white/90' : 'text-current/65')}>
          {branchKey ? (open[branchKey] ? <ChevronDown size={13} /> : <ChevronRight size={13} />) : null}
        </span>
        <span className={cn(
          'grid h-6 w-6 shrink-0 place-items-center rounded-md ring-1 ring-inset transition',
          active ? 'bg-white/20 text-white ring-white/20' : palette.icon,
        )}>
          <Icon size={14} />
        </span>
        <span className="min-w-0 flex-1 truncate">{label}</span>
        {count !== undefined && (
          <span className={cn(
            'shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-medium tabular-nums',
            active ? 'bg-white/20 text-white' : palette.count,
          )}>
            {count}
          </span>
        )}
      </button>
    )
  }

  return (
    <div className="space-y-1 p-1">
      <div className="grid grid-cols-2 gap-1 border-b border-border/70 px-1 pb-2 pt-1">
        <button
          type="button"
          onClick={() => setAllBranches(true)}
          className="inline-flex items-center justify-center gap-1 rounded-md border border-border bg-background px-2 py-1.5 text-xs text-foreground transition hover:border-accent/50 hover:bg-accent/10"
          title="展开账号资料、联系人及全部会话分类"
          aria-label="全部展开"
        >
          <ChevronsDown size={14} className="text-accent" />
          全部展开
        </button>
        <button
          type="button"
          onClick={() => setAllBranches(false)}
          className="inline-flex items-center justify-center gap-1 rounded-md border border-border bg-background px-2 py-1.5 text-xs text-foreground transition hover:border-accent/50 hover:bg-accent/10"
          title="折叠证据树中的全部层级"
          aria-label="全部折叠"
        >
          <ChevronsUp size={14} className="text-muted-foreground" />
          全部折叠
        </button>
      </div>
      <Row depth={0} icon={Send} label={accountLabel || 'Telegram'} count={stats?.messages || 0} branchKey="root" tone="sky" />
      {open.root && (
        <>
          <Row depth={1} icon={FileText} label="账号资料" count={1} branchKey="profile" tone="indigo" />
          {open.profile && (
            <>
              <Row depth={2} icon={User} label="资料卡" count={1} active={activeSection === 'profile'} onClick={onOpenProfile} tone="indigo" />
              <Row depth={2} icon={Database} label="登录 Sessions" count={stats?.sessions || 0} active={activeSection === 'sessions'} onClick={onOpenSessions} tone="indigo" />
            </>
          )}
          <Row depth={1} icon={Users} label="联系人" count={stats?.contacts || 0} branchKey="contacts" tone="emerald" />
          {open.contacts && (
            <>
              <Row depth={2} icon={User} label="TG 联系人" count={stats?.telegram_contacts || 0} active={activeSection === 'contacts_tg'} onClick={() => onOpenContacts('contacts_tg')} tone="emerald" />
              <Row depth={2} icon={Phone} label="同步手机联系人" count={stats?.saved_contacts || 0} active={activeSection === 'contacts_saved'} onClick={() => onOpenContacts('contacts_saved')} tone="cyan" />
              <Row depth={2} icon={Flame} label="常用联系人" count={stats?.frequent_contacts || 0} active={activeSection === 'contacts_frequent'} onClick={() => onOpenContacts('contacts_frequent')} tone="amber" />
            </>
          )}
          <Row depth={1} icon={Users} label="群组列表" count={stats?.groups || 0} active={activeSection === 'groups_list'} onClick={onOpenGroups} tone="violet" />
          <Row depth={1} icon={Users} label="群成员" count={stats?.group_members || 0} branchKey="group_members" tone="violet" />
          {open.group_members && groupMemberGroups.map(group => (
            <Row
              key={group.id}
              depth={2}
              icon={Users}
              label={group.name}
              count={group.count}
              active={activeSection === 'group_members' && selectedMemberGroupId === group.id}
              onClick={() => onOpenGroupMembers(group.id)}
              tone="violet"
            />
          ))}
          {open.group_members && !groupMemberGroups.length && (
            <div className="ml-10 rounded-md border border-dashed border-violet-200 bg-violet-50/50 px-2 py-2 text-xs text-violet-700 dark:border-violet-900/50 dark:bg-violet-950/20 dark:text-violet-300">
              当前封存无群成员明细
            </div>
          )}
          {groups.map(group => {
            const Icon = group.icon
            const tone = TREE_GROUP_TONES[group.key] || 'slate'
            return (
              <div key={group.key}>
                <Row depth={1} icon={Icon} label={group.label} count={group.count} branchKey={group.key} tone={tone} />
                {open[group.key] && group.dialogs.map(d => (
                  <Row
                    key={d.id}
                    depth={2}
                    icon={MessagesSquare}
                    label={d.name || d.id}
                    count={d.count || d.messages?.length || 0}
                    active={activeSection === 'dialog' && selectedId === d.id}
                    onClick={() => onSelect(d.id)}
                    tone={tone}
                  />
                ))}
              </div>
            )
          })}
          <Row depth={1} icon={ImageIcon} label="媒体附件" count={stats?.media || 0} active={activeSection === 'media'} onClick={onOpenMedia} tone="fuchsia" />
          <Row depth={1} icon={Folder} label="封存批次" count={stats?.acquisitions || 0} active={activeSection === 'seal'} onClick={onOpenSeal} tone="slate" />
        </>
      )}
      {q && !dialogs.length && <div className="px-3 py-3 text-center text-xs text-muted-foreground">无匹配会话</div>}
    </div>
  )
}

type TreeViewMode = 'overview' | 'dialog' | 'all_messages' | 'global_search' | 'sensitive_findings' | 'victim_matches' | 'profile' | 'sessions' | 'contacts_tg' | 'contacts_saved' | 'contacts_frequent' | 'groups_list' | 'group_members' | 'media' | 'seal'

function TreeDetailPanel({
  mode,
  data,
  latest,
  allMedia,
  name,
  dialogs,
  memberGroupId,
  memberGroupName,
  activeAcquisition,
  onOpenDialog,
}: {
  mode: TreeViewMode
  data: any
  latest: any
  allMedia: any[]
  name: string
  dialogs?: Dialog[]
  memberGroupId?: string | null
  memberGroupName?: string
  activeAcquisition?: string | null
  onOpenDialog?: (id: number) => void
}) {
  const [groupQ, setGroupQ] = useState('')
  const [groupFilters, setGroupFilters] = useState<Record<string, string>>({})
  const [memberQ, setMemberQ] = useState('')
  const [memberFilters, setMemberFilters] = useState<Record<string, string>>({})
  const [memberPage, setMemberPage] = useState(1)
  const [memberResult, setMemberResult] = useState<any>({ items: [], total: 0, filtered_total: 0, stats: {} })
  const [memberLoading, setMemberLoading] = useState(false)
  const [memberError, setMemberError] = useState('')
  const titleMap: Record<TreeViewMode, string> = {
    overview: '账号总览',
    dialog: '会话',
    all_messages: '时间线展示',
    global_search: '全局搜索',
    sensitive_findings: '敏感标识发现',
    victim_matches: '本案受害人命中',
    profile: '账号资料',
    sessions: '登录 Sessions',
    contacts_tg: 'TG 联系人',
    contacts_saved: '同步手机联系人',
    contacts_frequent: '常用联系人',
    groups_list: '群组列表',
    group_members: '群成员',
    media: '媒体附件',
    seal: '封存批次',
  }
  const Empty = ({ text }: { text: string }) => <div className="grid h-full place-items-center text-sm text-muted-foreground">{text}</div>
  const groupRows = useMemo(() => (dialogs || []).filter(isGroupDialog).map(d => ({
    id: d.id,
    avatar: avatarText(d.name),
    photo: (d.entity_detail?.profile_photos || []).find(p => p.media_file) || d.profile_photo,
    name: d.name || String(d.id),
    username: d.username ? '@' + d.username : '',
    type: [d.dialog_type_label || d.dialog_type_tag_labels?.join(' / ') || '群组', d.participants_count != null ? `${d.participants_count} 成员` : ''].filter(Boolean).join(' · '),
    ownerId: firstText(d.owner_id, d.creator_id, d.admin_id),
    ownerName: firstText(d.owner_name, d.creator_name, d.admin_name),
    notice: firstText(d.announcement, d.notice, d.pinned_message_text),
    intro: firstText(d.about, d.description, d.intro),
    joinedAt: firstText(d.joined_date, d.join_date, d.date),
    latestAt: dialogLatestDate(d),
    messages: d.count || d.messages?.length || 0,
    media: d.media || 0,
  })), [dialogs])
  const filteredGroupRows = useMemo(() => {
    const q = groupQ.trim().toLowerCase()
    return groupRows.filter(row => {
      if (q && !groupRowSearchBlob(row).includes(q)) return false
      return Object.entries(groupFilters).every(([key, value]) => {
        const needle = value.trim().toLowerCase()
        if (!needle) return true
        return String((row as any)[key] ?? '').toLowerCase().includes(needle)
      })
    })
  }, [groupRows, groupQ, groupFilters])
  const setGroupFilter = (key: string, value: string) => setGroupFilters(v => ({ ...v, [key]: value }))
  const memberRows = useMemo(() => (memberResult.items || []).map((m: any) => ({
    dialogId: m.dialog_id,
    dialogName: m.dialog_name || m.group_name || m.chat_name || String(m.dialog_id || '—'),
    avatar: avatarText(m.name || m.username || m.id),
    id: m.id,
    username: m.username ? '@' + m.username : '',
    phone: m.phone || '',
    name: m.name || [m.first_name, m.last_name].filter(Boolean).join(' ') || m.username || m.id || '—',
    firstName: m.first_name || '',
    lastName: m.last_name || '',
    role: m.creator ? 'Creator' : m.admin_rights ? 'Admin' : (m.role || 'member'),
    bot: !!m.bot,
    verified: !!m.verified,
    restricted: !!m.restricted,
    deleted: !!m.deleted,
    statusText: [
      m.bot ? 'Bot' : '',
      m.verified ? '已验证' : '',
      m.restricted ? '受限' : '',
      m.deleted ? '已注销' : '',
    ].filter(Boolean).join(' / ') || '普通',
    date: m.date || '',
    inviterId: m.inviter_id || '',
    sources: m.sources || [],
  })), [memberResult.items])
  const setMemberFilter = (key: string, value: string) => setMemberFilters(v => ({ ...v, [key]: value }))
  const memberPageSize = 100
  const memberTotal = Number(memberResult.total || 0)
  const memberFilteredTotal = Number(memberResult.filtered_total || 0)
  const memberPageCount = Math.max(1, Math.ceil(memberFilteredTotal / memberPageSize))

  useEffect(() => {
    setMemberQ('')
    setMemberFilters({})
    setMemberPage(1)
    setMemberResult({ items: [], total: 0, filtered_total: 0, stats: {} })
    setMemberError('')
  }, [memberGroupId])

  useEffect(() => {
    setMemberPage(1)
  }, [memberQ, memberFilters])

  useEffect(() => {
    if (mode !== 'group_members' || !memberGroupId) {
      setMemberResult({ items: [], total: 0, filtered_total: 0, stats: {} })
      setMemberLoading(false)
      setMemberError('')
      return
    }
    let cancelled = false
    const timer = window.setTimeout(() => {
      setMemberLoading(true)
      setMemberError('')
      api.tgGroupMembers(name, memberGroupId, {
        offset: (memberPage - 1) * memberPageSize,
        limit: memberPageSize,
        q: memberQ.trim(),
        acquisition_id: activeAcquisition || '',
        member_id: memberFilters.id || '',
        member_name: memberFilters.name || '',
        username: memberFilters.username || '',
        phone: memberFilters.phone || '',
        role: memberFilters.role || '',
        status: memberFilters.statusText || '',
        date: memberFilters.date || '',
      })
        .then((result: any) => {
          if (!cancelled) setMemberResult(result || { items: [], total: 0, filtered_total: 0, stats: {} })
        })
        .catch((error: any) => {
          if (!cancelled) {
            setMemberResult({ items: [], total: 0, filtered_total: 0, stats: {} })
            setMemberError(String(error?.message || error || '群成员加载失败'))
          }
        })
        .finally(() => {
          if (!cancelled) setMemberLoading(false)
        })
    }, 250)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [mode, name, memberGroupId, memberPage, memberQ, memberFilters, activeAcquisition])

  const panelTitle = mode === 'group_members' && memberGroupName
    ? `群成员 · ${memberGroupName}`
    : titleMap[mode]

  return (
    <div className="rounded-xl border border-border bg-white text-slate-950 overflow-hidden flex flex-col min-w-0 dark:bg-background dark:text-foreground" style={TELEGRAM_PANEL_STYLE}>
      <div className="h-[60px] px-4 border-b border-border flex items-center justify-between gap-3 bg-white dark:bg-background">
        <div className="min-w-0 flex items-center gap-3">
          <ChevronLeft size={24} className="text-muted-foreground shrink-0" />
          <div className="min-w-0">
            <div className="text-xl font-semibold truncate">{panelTitle}</div>
            <div className="text-xs text-muted-foreground">左侧证据树选中对象 · 当前账号 {data.account?.display_name || data.account?.name || name}</div>
          </div>
        </div>
      </div>
      <div className="flex-1 overflow-auto p-4">
        {mode === 'profile' && (
          <div className="space-y-4">
            <div
              className="relative overflow-hidden rounded-xl border border-sky-200/80 p-5 text-slate-950 shadow-sm dark:border-sky-900/50"
              style={{
                backgroundColor: '#d9f2ff',
                backgroundImage: `linear-gradient(135deg, rgba(215,244,255,.96) 0%, rgba(170,226,255,.9) 48%, rgba(238,250,255,.96) 100%), url("${telegramPatternUrl}")`,
                backgroundSize: 'cover, 560px auto',
                backgroundRepeat: 'no-repeat, repeat',
                backgroundBlendMode: 'normal, soft-light',
              }}
            >
              <div className="relative z-10 flex flex-wrap items-center justify-between gap-4">
                <div className="flex min-w-0 items-center gap-4">
                  <EvidenceAvatar
                    name={tgDisplayName(data.me) || data.account?.display_name || data.account?.name || name}
                    photo={(data.me_full?.profile_photos || []).find((p: ProfilePhotoEvidence) => p.media_file)}
                    className="h-16 w-16"
                    textClassName="text-2xl"
                  />
                  <div className="min-w-0">
                    <div className="truncate text-2xl font-semibold">{tgDisplayName(data.me) || data.account?.display_name || data.account?.name || name || '—'}</div>
                    <div className="mt-1 text-sm text-slate-600">
                      昵称 {tgNickname(data.me)} · {tgUsernameLabel(data.me?.username)} · uid {data.me?.id || '—'}
                    </div>
                    <div className="mt-1 break-all text-xs text-slate-500">
                      账号空间 {data.account?.account_id || '—'}
                    </div>
                  </div>
                </div>
                <div className="grid grid-cols-3 gap-2 text-center">
                  <div className="rounded-lg bg-white/75 px-4 py-2 shadow-sm">
                    <div className="text-lg font-semibold">{data.dialogs?.length || 0}</div>
                    <div className="text-[11px] text-slate-500">会话</div>
                  </div>
                  <div className="rounded-lg bg-white/75 px-4 py-2 shadow-sm">
                    <div className="text-lg font-semibold">{data.stats?.messages || data.messages?.length || 0}</div>
                    <div className="text-[11px] text-slate-500">消息</div>
                  </div>
                  <div className="rounded-lg bg-white/75 px-4 py-2 shadow-sm">
                    <div className="text-lg font-semibold">{data.acquisitions?.length || 0}</div>
                    <div className="text-[11px] text-slate-500">封存</div>
                  </div>
                </div>
              </div>
            </div>
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-sm font-semibold">
                <FileText size={15} className="text-accent" />
                账号身份字段
              </div>
              <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                <InfoTile icon={User} label="账号别名" value={data.account?.display_name || data.account?.name || name || '—'} hint="本系统内用于案件管理的采集别名" tone="sky" />
                <InfoTile icon={User} label="账号昵称" value={tgNickname(data.me)} hint="Telegram 资料中的 first_name / last_name" tone="emerald" />
                <InfoTile icon={Send} label="显示名称" value={tgDisplayName(data.me)} hint="Telegram 账号资料中的展示名" tone="emerald" />
                <InfoTile icon={Hash} label="Telegram UID" value={data.me?.id || '—'} hint="账号在 Telegram 侧的稳定数字标识" tone="violet" />
                <InfoTile icon={User} label="用户名（@username）" value={tgUsernameLabel(data.me?.username)} hint="未设置时不代表账号无效" tone="slate" />
                <InfoTile icon={Phone} label="手机号" value={data.me?.phone || '—'} hint="仅展示已采集到的账号绑定号码" tone="amber" />
                <InfoTile icon={ShieldCheck} label="账号状态" value={data.account?.status || '—'} hint={data.account?.verified ? '已完成授权验证' : '以当前封存记录为准'} tone={data.account?.verified ? 'emerald' : 'slate'} />
              </div>
              <EntityEvidenceCard detail={data.me_full} title="当前账号 FullUser 与头像历史" />
              <AccountPrivateEvidence drafts={data.drafts} folders={data.dialog_folders} />
              <div className="flex items-center gap-2 pt-1 text-sm font-semibold">
                <Database size={15} className="text-accent" />
                取证空间与封存
              </div>
              <div className="grid gap-3 md:grid-cols-2">
                <InfoTile icon={Database} label="账号空间" value={data.account?.account_id || '—'} hint="同一案件内 TG 账号的独立证据空间" tone="sky" />
                <InfoTile icon={Bookmark} label="封存批次" value={data.acquisitions?.length || 0} hint="每次采集独立形成 acquisition 批次" tone="emerald" />
                <InfoTile icon={Folder} label="账号数据目录" value={data.account?.account_root || '—'} hint="账号级原始数据、派生数据和封存结果存放位置" tone="slate" className="md:col-span-2" />
                <InfoTile icon={Clock3} label="最近封存时间" value={localDateTime(latest?.created_at || latest?.finished_at) || '—'} hint={latest?.acquisition_id ? `批次 ${latest.acquisition_id}` : '暂无封存批次'} tone="amber" className="md:col-span-2" />
              </div>
            </div>
          </div>
        )}
        {mode === 'sessions' && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-3">
              <InfoTile icon={Database} label="登录会话数" value={data.sessions?.length || 0} hint="来自 Telegram authorizations 快照" tone="sky" />
              <InfoTile icon={ShieldCheck} label="当前会话" value={(data.sessions || []).filter((s: any) => s.current).length || 0} hint="标记为 current 的授权设备" tone="emerald" />
              <InfoTile icon={Clock3} label="最近活跃" value={localDateTime((data.sessions || [])[0]?.date_active) || '—'} hint="按封存数据展示，不补造缺失时间" tone="amber" />
            </div>
            <div className="grid gap-3 md:grid-cols-2">
              {(data.sessions || []).map((s: any, i: number) => (
                <div key={i} className="rounded-xl border border-border/80 bg-gradient-to-br from-white via-background to-muted/20 p-3.5 shadow-sm dark:from-background dark:via-background dark:to-muted/10">
                  <div className="flex items-start gap-3">
                    <div className={cn('grid h-11 w-11 shrink-0 place-items-center rounded-xl ring-1', s.current ? 'bg-emerald-50 text-emerald-700 ring-emerald-100 dark:bg-emerald-950/30 dark:text-emerald-300' : 'bg-slate-50 text-slate-600 ring-slate-100 dark:bg-slate-900/40 dark:text-slate-300')}>
                      <Database size={18} />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <div className="font-semibold">{[s.app_name, s.device_model].filter(Boolean).join(' · ') || s.hash || '未知设备'}</div>
                        {s.current ? <Badge className="text-[10px]">当前</Badge> : null}
                      </div>
                      <div className="mt-1 text-xs text-muted-foreground">{[s.platform, s.system_version, s.app_version].filter(Boolean).join(' · ') || '无平台版本信息'}</div>
                      <div className="mt-2 grid gap-1 text-xs text-muted-foreground sm:grid-cols-2">
                        <div>IP：<span className="font-mono text-foreground">{s.ip || '—'}</span></div>
                        <div>地区：{[s.country, s.region].filter(Boolean).join(' / ') || '—'}</div>
                        <div>创建：{localDateTime(s.date_created) || '—'}</div>
                        <div>活跃：{localDateTime(s.date_active) || '—'}</div>
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
            {!data.sessions?.length && <Empty text="当前封存未包含 Sessions 数据；使用新版采集重新提取后可显示。" />}
          </div>
        )}
        {mode === 'contacts_tg' && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-3">
              <InfoTile icon={Users} label="TG 联系人" value={data.contacts?.length || 0} hint="Telegram contacts.GetContacts 结果" tone="sky" />
              <InfoTile icon={Phone} label="含手机号" value={(data.contacts || []).filter((c: any) => c.phone).length} hint="仅统计封存中存在 phone 的记录" tone="emerald" />
              <InfoTile icon={Bot} label="Bot / 特殊对象" value={(data.contacts || []).filter((c: any) => c.bot || c.is_bot).length} hint="可疑/机器人对象后续可继续细分" tone="violet" />
            </div>
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {(data.contacts || []).map((c: any, i: number) => {
                const display = c.name || [c.first_name, c.last_name].filter(Boolean).join(' ') || c.username || c.id || '—'
                return (
                  <div key={i} className="rounded-xl border border-border/80 bg-gradient-to-br from-white via-background to-muted/20 p-3 shadow-sm transition hover:-translate-y-0.5 hover:shadow-md dark:from-background dark:via-background dark:to-muted/10">
                    <div className="flex items-start gap-3">
                      <div className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-sky-100 text-sm font-semibold text-sky-700 ring-1 ring-sky-200 dark:bg-sky-950/40 dark:text-sky-300 dark:ring-sky-900/40">{avatarText(display)}</div>
                      <div className="min-w-0 flex-1">
                        <div className="truncate font-semibold">{display}</div>
                        <div className="mt-1 truncate text-xs text-muted-foreground">{c.username ? '@' + c.username : '未设置 username'}</div>
                        <div className="mt-2 space-y-1 text-xs text-muted-foreground">
                          <div>UID：<span className="font-mono text-foreground">{c.id || '—'}</span></div>
                          <div>手机号：<span className="font-mono text-foreground">{c.phone || '无手机号'}</span></div>
                        </div>
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
            {!data.contacts?.length && <Empty text="无 TG 联系人数据。" />}
          </div>
        )}
        {mode === 'contacts_saved' && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-3">
              <InfoTile icon={Phone} label="同步手机联系人" value={data.saved_contacts?.length || 0} hint="Telegram 云端同步通讯录快照" tone="sky" />
              <InfoTile icon={User} label="含姓名" value={(data.saved_contacts || []).filter((c: any) => c.name || c.first_name || c.last_name).length} hint="来自通讯录字段" tone="emerald" />
              <InfoTile icon={Clock3} label="最近记录时间" value={localDateTime((data.saved_contacts || [])[0]?.date) || '—'} hint="按封存原始顺序展示" tone="amber" />
            </div>
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {(data.saved_contacts || []).map((c: any, i: number) => {
                const display = c.name || [c.first_name, c.last_name].filter(Boolean).join(' ') || c.phone || '—'
                return (
                  <div key={i} className="rounded-xl border border-border/80 bg-gradient-to-br from-white via-background to-muted/20 p-3 shadow-sm transition hover:-translate-y-0.5 hover:shadow-md dark:from-background dark:via-background dark:to-muted/10">
                    <div className="flex items-start gap-3">
                      <div className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-emerald-100 text-sm font-semibold text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:ring-emerald-900/40">{avatarText(display)}</div>
                      <div className="min-w-0 flex-1">
                        <div className="truncate font-semibold">{display}</div>
                        <div className="mt-1 text-xs text-muted-foreground">同步时间：{localDateTime(c.date) || '—'}</div>
                        <div className="mt-2 text-xs text-muted-foreground">手机号：<span className="font-mono text-foreground">{c.phone || '—'}</span></div>
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
            {!data.saved_contacts?.length && <Empty text="当前封存未包含同步手机联系人数据；新版采集可提取 contacts.GetSaved 结果。" />}
          </div>
        )}
        {mode === 'contacts_frequent' && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-3">
              <InfoTile icon={Flame} label="常用联系人" value={data.frequent_contacts?.length || 0} hint="Telegram top peers / frequent contacts" tone="amber" />
              <InfoTile icon={Users} label="用户对象" value={(data.frequent_contacts || []).filter((c: any) => String(c.category || c.kind || '').toLowerCase().includes('user')).length} hint="按 category/kind 估算" tone="sky" />
              <InfoTile icon={MessagesSquare} label="会话对象" value={(data.frequent_contacts || []).filter((c: any) => String(c.category || c.kind || '').toLowerCase().includes('chat')).length} hint="按 category/kind 估算" tone="violet" />
            </div>
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {(data.frequent_contacts || []).map((c: any, i: number) => {
                const display = c.title || c.name || c.username || c.id || '—'
                return (
                  <div key={i} className="rounded-xl border border-border/80 bg-gradient-to-br from-white via-background to-amber-50/40 p-3 shadow-sm transition hover:-translate-y-0.5 hover:shadow-md dark:from-background dark:via-background dark:to-amber-950/10">
                    <div className="flex items-start gap-3">
                      <div className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-amber-100 text-sm font-semibold text-amber-700 ring-1 ring-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:ring-amber-900/40">{avatarText(display)}</div>
                      <div className="min-w-0 flex-1">
                        <div className="truncate font-semibold">{display}</div>
                        <div className="mt-1 text-xs text-muted-foreground">{c.category || '未分类'} · {c.kind || '未知类型'}</div>
                        <div className="mt-2 text-xs text-muted-foreground">rating：<span className="font-mono text-foreground">{Number(c.rating || 0).toFixed(2)}</span></div>
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
            {!data.frequent_contacts?.length && <Empty text="无常用联系人数据。" />}
          </div>
        )}
        {mode === 'groups_list' && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-4">
              <InfoTile icon={Users} label="群组对象" value={groupRows.length} hint="普通群、超级群、论坛群统一归集" tone="sky" />
              <InfoTile icon={Search} label="当前匹配" value={filteredGroupRows.length} hint="受搜索和列过滤影响" tone="emerald" />
              <InfoTile icon={Hash} label="消息合计" value={groupRows.reduce((n, r) => n + Number(r.messages || 0), 0)} hint="按已封存 dialogs 汇总" tone="violet" />
              <InfoTile icon={ImageIcon} label="媒体合计" value={groupRows.reduce((n, r) => n + Number(r.media || 0), 0)} hint="群组会话内媒体数量" tone="amber" />
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs text-muted-foreground">
                群组对象 {groupRows.length} 个 · 当前匹配 {filteredGroupRows.length} 个；字段来自已封存 dialogs，缺失项保持为空。
              </div>
              <div className="relative w-72 max-w-full">
                <Search size={13} className="absolute left-2 top-2 text-muted-foreground" />
                <input
                  value={groupQ}
                  onChange={e => setGroupQ(e.target.value)}
                  placeholder="搜索群 ID / 群名 / 群主 / 公告 / 简介"
                  className="h-8 w-full rounded-md border border-border bg-background pl-7 pr-7 text-xs outline-none focus:border-accent/50"
                />
                {groupQ && (
                  <button
                    onClick={() => setGroupQ('')}
                    className="absolute right-2 top-1.5 text-muted-foreground hover:text-foreground"
                    title="清空群组搜索"
                  >
                    ×
                  </button>
                )}
              </div>
            </div>
            <div className="overflow-auto rounded-xl border border-border/80 bg-white shadow-sm dark:bg-background">
              <table className="min-w-[1180px] w-full text-sm">
                <thead className="sticky top-0 z-10 bg-gradient-to-r from-sky-50 via-background to-muted/60 text-xs text-muted-foreground backdrop-blur dark:from-sky-950/20 dark:via-background dark:to-muted/40">
                  <tr className="border-b border-border">
                    <th className="w-10 px-2 py-2 text-left font-medium">序号</th>
                    <th className="w-14 px-2 py-2 text-left font-medium">群头像</th>
                    <th className="px-2 py-2 text-left font-medium">群组 ID</th>
                    <th className="px-2 py-2 text-left font-medium">群组名称</th>
                    <th className="px-2 py-2 text-left font-medium">群主 ID</th>
                    <th className="px-2 py-2 text-left font-medium">群主昵称</th>
                    <th className="px-2 py-2 text-left font-medium">群公告</th>
                    <th className="px-2 py-2 text-left font-medium">群简介</th>
                    <th className="px-2 py-2 text-left font-medium">加入时间</th>
                    <th className="px-2 py-2 text-left font-medium">消息/媒体</th>
                  </tr>
                  <tr className="border-b border-border bg-background/70">
                    <th />
                    <th />
                    {[
                      ['id', '过滤 ID'],
                      ['name', '过滤名称'],
                      ['ownerId', '过滤群主ID'],
                      ['ownerName', '过滤昵称'],
                      ['notice', '过滤公告'],
                      ['intro', '过滤简介'],
                      ['joinedAt', '过滤时间'],
                      ['type', '过滤类型'],
                    ].map(([key, placeholder]) => (
                      <th key={key} className="px-2 py-1">
                        <input
                          value={groupFilters[key] || ''}
                          onChange={e => setGroupFilter(key, e.target.value)}
                          placeholder={placeholder}
                          className="h-6 w-full rounded border border-border bg-background px-1.5 text-[11px] outline-none focus:border-accent/50"
                        />
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {filteredGroupRows.map((row, i) => (
                    <tr
                      key={row.id}
                      className="border-b border-border hover:bg-accent/5 cursor-pointer transition-colors"
                      onClick={() => onOpenDialog?.(Number(row.id))}
                    >
                      <td className="px-2 py-2 text-xs text-muted-foreground">{i + 1}</td>
                      <td className="px-2 py-2">
                        <EvidenceAvatar name={row.name} photo={row.photo} className="h-8 w-8" textClassName="text-xs" />
                      </td>
                      <td className="px-2 py-2 font-mono text-xs">{row.id}</td>
                      <td className="px-2 py-2">
                        <div className="font-medium">{row.name}</div>
                        <div className="text-[11px] text-muted-foreground">{row.username || row.type}</div>
                      </td>
                      <td className="px-2 py-2 font-mono text-xs text-muted-foreground">{row.ownerId || '—'}</td>
                      <td className="px-2 py-2 text-muted-foreground">{row.ownerName || '—'}</td>
                      <td className="max-w-[240px] px-2 py-2 text-xs text-muted-foreground">
                        <div className="line-clamp-2 break-words">{row.notice || '—'}</div>
                      </td>
                      <td className="max-w-[260px] px-2 py-2 text-xs text-muted-foreground">
                        <div className="line-clamp-2 break-words">{row.intro || '—'}</div>
                      </td>
                      <td className="px-2 py-2 text-xs text-muted-foreground">{localDateTime(row.joinedAt) || '—'}</td>
                      <td className="px-2 py-2 text-xs text-muted-foreground">
                        {row.messages} / {row.media}
                        <div className="text-[10px]">{localDateTime(row.latestAt) || '无最新时间'}</div>
                      </td>
                    </tr>
                  ))}
                  {!filteredGroupRows.length && (
                    <tr>
                      <td colSpan={10} className="px-3 py-8 text-center text-sm text-muted-foreground">
                        {groupRows.length ? '无匹配群组。' : '当前封存范围内无群组对象。'}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}
        {mode === 'group_members' && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-violet-200/80 bg-gradient-to-r from-violet-50 via-background to-fuchsia-50/50 px-4 py-3 dark:border-violet-900/50 dark:from-violet-950/25 dark:via-background dark:to-fuchsia-950/10">
              <div className="min-w-0">
                <div className="flex items-center gap-2 font-semibold text-violet-900 dark:text-violet-100">
                  <Users size={16} />
                  <span className="truncate">{memberGroupName || '尚未选择群组'}</span>
                </div>
                <div className="mt-1 font-mono text-[11px] text-muted-foreground">群 ID：{memberGroupId || '—'}</div>
              </div>
              {memberGroupId && Number.isFinite(Number(memberGroupId)) && (
                <Button variant="outline" size="sm" onClick={() => onOpenDialog?.(Number(memberGroupId))}>
                  <MessagesSquare size={14} />
                  查看该群会话
                </Button>
              )}
            </div>
            <div className="grid gap-3 md:grid-cols-4">
              <InfoTile icon={Users} label="该群成员记录" value={memberTotal} hint="仅统计当前选择群组" tone="sky" />
              <InfoTile icon={Search} label="当前匹配" value={memberFilteredTotal} hint="受搜索和列过滤影响" tone="emerald" />
              <InfoTile icon={Bot} label="Bot" value={memberResult.stats?.bots || 0} hint="机器人账号数量" tone="violet" />
              <InfoTile icon={ShieldCheck} label="异常/受限" value={memberResult.stats?.abnormal || 0} hint="受限、已注销等状态" tone="amber" />
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs text-muted-foreground">
                当前群成员 {memberTotal} 条 · 匹配 {memberFilteredTotal} 条 · 每页最多展示 {memberPageSize} 条。
              </div>
              <div className="relative w-72 max-w-full">
                <Search size={13} className="absolute left-2 top-2 text-muted-foreground" />
                <input
                  value={memberQ}
                  onChange={e => setMemberQ(e.target.value)}
                  placeholder="搜索成员ID / 昵称 / username / 手机号"
                  className="h-8 w-full rounded-md border border-border bg-background pl-7 pr-7 text-xs outline-none focus:border-accent/50"
                />
                {memberQ && (
                  <button
                    onClick={() => setMemberQ('')}
                    className="absolute right-2 top-1.5 text-muted-foreground hover:text-foreground"
                    title="清空群成员搜索"
                  >
                    ×
                  </button>
                )}
              </div>
            </div>
            {memberError && (
              <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700 dark:border-rose-900/50 dark:bg-rose-950/20 dark:text-rose-300">
                {memberError}
              </div>
            )}
            <div className="overflow-auto rounded-xl border border-border/80 bg-white shadow-sm dark:bg-background">
              <table className="min-w-[1020px] w-full text-sm">
                <thead className="sticky top-0 z-10 bg-gradient-to-r from-sky-50 via-background to-muted/60 text-xs text-muted-foreground backdrop-blur dark:from-sky-950/20 dark:via-background dark:to-muted/40">
                  <tr className="border-b border-border">
                    <th className="w-10 px-2 py-2 text-left font-medium">序号</th>
                    <th className="w-14 px-2 py-2 text-left font-medium">头像</th>
                    <th className="px-2 py-2 text-left font-medium">用户ID</th>
                    <th className="px-2 py-2 text-left font-medium">昵称</th>
                    <th className="px-2 py-2 text-left font-medium">用户名</th>
                    <th className="px-2 py-2 text-left font-medium">手机号</th>
                    <th className="px-2 py-2 text-left font-medium">角色</th>
                    <th className="px-2 py-2 text-left font-medium">状态</th>
                    <th className="px-2 py-2 text-left font-medium">加入时间</th>
                  </tr>
                  <tr className="border-b border-border bg-background/70">
                    <th />
                    <th />
                    {[
                      ['id', '过滤用户ID'],
                      ['name', '过滤昵称'],
                      ['username', '过滤用户名'],
                      ['phone', '过滤手机号'],
                      ['role', '过滤角色'],
                      ['statusText', '过滤状态'],
                      ['date', '过滤时间'],
                    ].map(([key, placeholder]) => (
                      <th key={key} className="px-2 py-1">
                        <input
                          value={memberFilters[key] || ''}
                          onChange={e => setMemberFilter(key, e.target.value)}
                          placeholder={placeholder}
                          className="h-6 w-full rounded border border-border bg-background px-1.5 text-[11px] outline-none focus:border-accent/50"
                        />
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {!memberLoading && memberRows.map((row: any, i: number) => {
                    const statusText = [
                      row.bot ? 'Bot' : '',
                      row.verified ? '已验证' : '',
                      row.restricted ? '受限' : '',
                      row.deleted ? '已注销' : '',
                    ].filter(Boolean).join(' / ') || '普通'
                    return (
                      <tr key={`${row.dialogId}-${row.id}-${i}`} className="border-b border-border hover:bg-accent/5 transition-colors">
                        <td className="px-2 py-2 text-xs text-muted-foreground">{(memberPage - 1) * memberPageSize + i + 1}</td>
                        <td className="px-2 py-2">
                          <div className="grid h-8 w-8 place-items-center rounded-full bg-emerald-100 text-xs font-semibold text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:ring-emerald-900/40">
                            {row.avatar}
                          </div>
                        </td>
                        <td className="px-2 py-2 font-mono text-xs">{row.id || '—'}</td>
                        <td className="px-2 py-2">
                          <div className="font-medium">{row.name}</div>
                          <div className="text-[11px] text-muted-foreground">{[row.firstName, row.lastName].filter(Boolean).join(' ') || '—'}</div>
                        </td>
                        <td className="px-2 py-2 text-muted-foreground">{row.username || '—'}</td>
                        <td className="px-2 py-2 text-muted-foreground">{row.phone || '—'}</td>
                        <td className="px-2 py-2 text-muted-foreground">{row.role || 'member'}</td>
                        <td className="px-2 py-2 text-muted-foreground">{statusText}</td>
                        <td className="px-2 py-2 text-xs text-muted-foreground">{localDateTime(row.date) || '—'}</td>
                      </tr>
                    )
                  })}
                  {memberLoading && (
                    <tr>
                      <td colSpan={9} className="px-3 py-10 text-center text-sm text-muted-foreground">
                        <span className="inline-flex items-center gap-2"><Loader2 size={15} className="animate-spin" />正在按群加载成员…</span>
                      </td>
                    </tr>
                  )}
                  {!memberLoading && !memberRows.length && (
                    <tr>
                      <td colSpan={9} className="px-3 py-8 text-center text-sm text-muted-foreground">
                        {memberTotal ? '无匹配群成员。' : '当前封存未包含该群成员列表；请在账号采集封存中开启“提取群成员列表”后重新采集。'}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            {memberFilteredTotal > 0 && (
              <div className="flex items-center justify-end gap-2">
                <span className="mr-1 text-xs text-muted-foreground">
                  第 {memberPage} / {memberPageCount} 页 · 共 {memberFilteredTotal} 条
                </span>
                <Button variant="outline" size="sm" disabled={memberPage <= 1} onClick={() => setMemberPage(page => Math.max(1, page - 1))}>
                  上一页
                </Button>
                <Button variant="outline" size="sm" disabled={memberPage >= memberPageCount} onClick={() => setMemberPage(page => Math.min(memberPageCount, page + 1))}>
                  下一页
                </Button>
              </div>
            )}
          </div>
        )}
        {mode === 'media' && (
          <div className="grid grid-cols-3 gap-2 md:grid-cols-4 xl:grid-cols-6">
            {allMedia.map((m, i) => (
              <a key={i} href={api.tgMediaUrl(m.media_file!)} target="_blank" rel="noreferrer" className="group aspect-square rounded-lg border border-border overflow-hidden bg-muted/40 hover:border-accent/40 transition" title={`${m.dname} · ${localDateTime(m.date)}`}>
                {IMG.test(m.media_file!)
                  ? <img src={api.tgMediaUrl(m.media_file!)} className="w-full h-full object-cover" />
                  : <div className="grid h-full place-items-center p-2 text-center text-[10px] text-muted-foreground"><Paperclip size={16} />{m.media_file!.split('/').pop()?.slice(-18)}</div>}
              </a>
            ))}
            {!allMedia.length && <div className="col-span-6"><Empty text="无媒体附件。" /></div>}
          </div>
        )}
        {mode === 'seal' && (
          <div className="space-y-2">
            {(data.acquisitions || []).map((a: any) => (
              <div key={a.acquisition_id} className="rounded-lg border border-border bg-background/70 p-3 text-sm">
                <div className="font-mono break-all">{a.acquisition_id}</div>
                <div className="mt-1 text-xs text-muted-foreground">{localDateTime(a.created_at)} · {a.messages || 0} 消息 · {a.media || 0} 媒体 · {a.raw_records || 0} 条 TL 对象记录</div>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {a.raw_records > 0
                    ? <Badge className="bg-emerald-600 text-[10px]">TL 对象固定层已封存</Badge>
                    : <Badge variant="outline" className="text-[10px]">历史规范化批次</Badge>}
                  {a.raw_capture?.tl_layer && <Badge variant="outline" className="text-[10px]">TL Layer {a.raw_capture.tl_layer}</Badge>}
                </div>
                <div className="mt-2 flex flex-wrap gap-2">
                  {a.view_html && <a href={api.tgDumpFileUrl(name, a.acquisition_id, 'html')} target="_blank" rel="noreferrer"><Button variant="outline" className="h-7 text-xs">HTML</Button></a>}
                  {a.result && <a href={api.tgDumpFileUrl(name, a.acquisition_id, 'json')} target="_blank" rel="noreferrer"><Button variant="outline" className="h-7 text-xs">JSON</Button></a>}
                  <a href={api.tgAcquisitionExportUrl(name, a.acquisition_id)} target="_blank" rel="noreferrer"><Button variant="outline" className="h-7 text-xs">ZIP</Button></a>
                </div>
              </div>
            ))}
            {!data.acquisitions?.length && <Empty text="无封存批次。" />}
          </div>
        )}
      </div>
    </div>
  )
}

function AccountOverviewPanel({
  data,
  latest,
  name,
  acquisitionRows,
  acqFilter,
  setAcqFilter,
  viewStats,
}: {
  data: any
  latest: any
  name: string
  acquisitionRows: any[]
  acqFilter: 'all' | string
  setAcqFilter: (value: 'all' | string) => void
  viewStats: any
}) {
  const activeAcq = acqFilter === 'all' ? null : acqFilter
  return (
    <div className="rounded-xl border border-border bg-white text-slate-950 overflow-hidden flex flex-col min-w-0 dark:bg-background dark:text-foreground" style={TELEGRAM_PANEL_STYLE}>
      <div className="flex-1 overflow-auto p-4 space-y-4">
        <div
          className="relative overflow-hidden rounded-xl border border-sky-200/80 p-5 text-slate-950 shadow-sm dark:border-sky-900/50"
          style={{
            backgroundColor: '#d9f2ff',
            backgroundImage: `linear-gradient(135deg, rgba(215,244,255,.96) 0%, rgba(170,226,255,.9) 48%, rgba(238,250,255,.96) 100%), url("${telegramPatternUrl}")`,
            backgroundSize: 'cover, 560px auto',
            backgroundRepeat: 'no-repeat, repeat',
            backgroundBlendMode: 'normal, soft-light',
          }}
        >
          <div className="relative z-10 flex flex-wrap items-center justify-between gap-4">
            <div className="flex min-w-0 items-center gap-4">
              <div className="grid h-16 w-16 shrink-0 place-items-center rounded-full bg-sky-500 text-2xl font-semibold text-white shadow-sm">
                {avatarText(tgDisplayName(data.me) || data.account?.display_name || data.account?.name || name)}
              </div>
              <div className="min-w-0">
                <div className="truncate text-2xl font-semibold">{data.account?.display_name || data.account?.name || tgDisplayName(data.me) || name}</div>
                <div className="mt-1 text-sm text-slate-600">昵称 {tgNickname(data.me)} · {tgUsernameLabel(data.me?.username)} · {data.me?.phone || '无手机号'} · uid {data.me?.id || '—'}</div>
                <div className="mt-1 break-all text-xs text-slate-500">账号空间 {data.account?.account_id || '—'}</div>
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-end gap-2">
              <a href={api.tgExportUrl(name)} download>
                <Button variant="outline" className="h-8 bg-white/85 text-xs"><FileArchive size={14} />导出取证 ZIP</Button>
              </a>
              {latest?.view_html && <a href={api.tgDumpFileUrl(name, latest.acquisition_id, 'html')} target="_blank" rel="noreferrer"><Button variant="outline" className="h-8 bg-white/85 text-xs"><FileArchive size={14} />最新视图</Button></a>}
              {latest?.result && <a href={api.tgDumpFileUrl(name, latest.acquisition_id, 'json')} target="_blank" rel="noreferrer"><Button variant="outline" className="h-8 bg-white/85 text-xs"><Database size={14} />最新 JSON</Button></a>}
              {latest?.acquisition_id && <a href={api.tgAcquisitionExportUrl(name, latest.acquisition_id)} target="_blank" rel="noreferrer"><Button variant="outline" className="h-8 bg-white/85 text-xs">单批次 ZIP</Button></a>}
              {data.account?.status && <Badge variant="outline" className="bg-white/80">{data.account.status}</Badge>}
              {data.acquisitions?.length ? <Badge className="bg-sky-600">{data.acquisitions.length} 次封存</Badge> : null}
            </div>
          </div>
        </div>
        {acquisitionRows.length > 0 && (
          <Card className="overflow-hidden border-border/80 bg-gradient-to-br from-white via-background to-sky-50/40 shadow-sm dark:from-background dark:via-background dark:to-sky-950/10">
            <CardContent className="py-3 space-y-2">
              <div className="flex items-center gap-2 text-sm font-medium"><Bookmark size={15} className="text-accent" />按封存批次过滤</div>
              <div className="flex flex-wrap gap-2">
                <button
                  onClick={() => setAcqFilter('all')}
                  className={cn(
                    'rounded-full border px-3 py-1 text-xs transition',
                    acqFilter === 'all' ? 'border-accent/40 bg-accent/10 text-accent' : 'border-border bg-background text-muted-foreground',
                  )}
                >
                  全部批次
                </button>
                {acquisitionRows.slice(0, 12).map((a: any) => (
                  <button
                    key={a.acquisition_id}
                    onClick={() => setAcqFilter(a.acquisition_id)}
                    className={cn(
                      'rounded-full border px-3 py-1 text-xs transition flex items-center gap-1.5',
                      acqFilter === a.acquisition_id ? 'border-accent/40 bg-accent/10 text-accent' : 'border-border bg-background text-muted-foreground',
                    )}
                  >
                    <Clock3 size={11} />
                    <span className="font-mono">{a.acquisition_id.slice(0, 10)}</span>
                  </button>
                ))}
              </div>
            </CardContent>
          </Card>
        )}

        <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
          <Stat icon={MessagesSquare} label={activeAcq ? '当前批次会话' : '会话'} value={viewStats.dialogs} />
          <Stat icon={Hash} label={activeAcq ? '当前批次消息' : '消息'} value={viewStats.messages} />
          <Stat icon={ImageIcon} label={activeAcq ? '当前批次媒体' : '媒体文件'} value={viewStats.media} />
          <Stat icon={Users} label="联系人" value={viewStats.contacts} />
        </div>

        {data.acquisitions?.length ? (
          <Card className="overflow-hidden border-border/80 bg-gradient-to-br from-white via-background to-muted/20 shadow-sm dark:from-background dark:via-background dark:to-muted/10">
            <CardContent className="py-3 space-y-2">
              <div className="flex items-center gap-2 text-sm font-medium"><Bookmark size={15} className="text-accent" />封存批次</div>
              <div className="flex flex-wrap gap-2">
                {data.acquisitions.slice(0, 8).map((a: any) => (
                  <span key={a.acquisition_id} className="inline-flex items-center gap-2 rounded-full border border-border/80 bg-white/80 px-3 py-1 text-xs shadow-sm dark:bg-background">
                    <Clock3 size={11} className="text-muted-foreground" />
                    <span className="font-mono">{a.acquisition_id.slice(0, 10)}</span>
                    <span className="text-muted-foreground">{localDateTime(a.created_at).slice(0, 16)}</span>
                    {a.raw_records > 0 && <span className="text-emerald-700 dark:text-emerald-300">RAW {a.raw_records}</span>}
                  </span>
                ))}
              </div>
            </CardContent>
          </Card>
        ) : (
          <Card>
            <CardContent className="py-6 text-center text-sm text-muted-foreground">当前账号暂无封存批次。</CardContent>
          </Card>
        )}

        <div className="space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold"><Folder size={15} className="text-accent" />数据存放目录</div>
          <div className="grid gap-3 md:grid-cols-2">
            <InfoTile
              icon={Folder}
              label="账号独立空间"
              value={data.account?.account_root || `work/tg_accounts/cases/<案件名称>/accounts/${data.account?.account_id || '<账号空间>'}`}
              hint="此账号的采集状态和封存资料目录；登录凭据单独加密保存"
              tone="sky"
            />
            <InfoTile
              icon={Bookmark}
              label="当前封存批次目录"
              value={latest?.root || '暂无封存批次'}
              hint={latest?.acquisition_id ? `当前批次 ${latest.acquisition_id}` : '重新采集后会生成 acquisition 目录'}
              tone="emerald"
            />
            <InfoTile
              icon={Database}
              label="目录层级"
              value="案件 / TG 账号 / 导入原件与封存批次 / 原始记录、附件、校验信息与分析结果"
              hint="raw 固定 TL 对象重序列化结果；不等同于网络原始报文"
              tone="slate"
              className="md:col-span-2"
            />
          </div>
        </div>
      </div>
    </div>
  )
}

function MessageEvidence({ msg, account }: { msg?: Msg | null; account: string }) {
  if (!msg) {
    return (
      <Card>
        <CardContent className="py-3 text-xs text-muted-foreground">
          点击任意消息可查看证据来源、哈希与批次信息
        </CardContent>
      </Card>
    )
  }
  const activeFlags = Object.entries(msg.flags || {}).filter(([, enabled]) => enabled).map(([name]) => name)
  const hasPropagation = msg.views != null || msg.forwards != null || msg.reply_count != null || !!msg.reaction_summary?.length
  return (
    <Card className="overflow-hidden border-sky-200/70 shadow-sm dark:border-sky-900/60">
      <div className="border-b border-sky-100 bg-gradient-to-r from-sky-50 via-background to-emerald-50/50 px-4 py-3 dark:border-sky-900/50 dark:from-sky-950/30 dark:via-background dark:to-emerald-950/20">
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2">
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-sky-600 text-white shadow-sm"><ShieldCheck size={17} /></span>
            <div className="min-w-0">
              <div className="text-sm font-semibold">消息证据详情</div>
              <div className="mt-0.5 truncate text-[11px] text-muted-foreground">消息 #{msg.id} · {localDateTime(msg.date) || '未知时间'}</div>
            </div>
          </div>
          {msg.raw_ref?.record ? <Badge className="shrink-0 bg-emerald-600 text-[10px]">TL #{msg.raw_ref.record}</Badge> : <Badge variant="outline" className="shrink-0 text-[10px]">{msg.official_source ? '官方导出资料' : '历史规范化数据'}</Badge>}
        </div>
      </div>
      <CardContent className="space-y-3 py-3">
        <div className="grid grid-cols-2 gap-2 text-xs">
          {msg.official_source && <div className="col-span-2 rounded-lg border border-violet-200 bg-violet-50/50 p-3 text-xs dark:border-border dark:bg-card"><div className="font-medium">官方导出原始位置</div><div className="mt-1 break-all">{msg.official_source.file}{msg.official_source.anchor ? ` #${msg.official_source.anchor}` : msg.official_source.record ? ` · 第 ${msg.official_source.record} 条记录` : ''}</div><p className="mt-1 text-muted-foreground">原文档快照与哈希保存在本批次 raw/export 目录。</p></div>}
          <div className="rounded-lg border border-border/70 bg-muted/20 px-2.5 py-2"><div className="text-[10px] text-muted-foreground">发送者</div><div className="mt-0.5 break-all font-medium">{msg.out ? '本机账号' : msg.sender_name || msg.sender_id || '未取得'}</div></div>
          <div className="rounded-lg border border-border/70 bg-muted/20 px-2.5 py-2"><div className="text-[10px] text-muted-foreground">方向</div><div className="mt-0.5 font-medium">{msg.direction_unknown ? '导出中未取得' : msg.out ? '发出' : '接收'}</div></div>
          <div className="rounded-lg border border-border/70 bg-muted/20 px-2.5 py-2"><div className="text-[10px] text-muted-foreground">回复关系</div><div className="mt-0.5 font-medium">{msg.reply_to_msg_id ? `回复 #${msg.reply_to_msg_id}` : '无'}</div></div>
          <div className="rounded-lg border border-border/70 bg-muted/20 px-2.5 py-2"><div className="text-[10px] text-muted-foreground">最后编辑</div><div className="mt-0.5 font-medium">{localDateTime(msg.edit_date) || '未记录'}</div></div>
        </div>

        {msg.forwarded && <div className="rounded-lg border border-sky-200 bg-sky-50/70 px-3 py-2 text-xs text-sky-800 dark:border-sky-900/60 dark:bg-sky-950/25 dark:text-sky-300"><div className="font-semibold">转发来源</div><div className="mt-1 break-words">{forwardLabel(msg)}</div></div>}
        {(msg.service_action_type || msg.service_action) && <div className="rounded-lg border border-violet-200 bg-violet-50/70 px-3 py-2 text-xs text-violet-800 dark:border-violet-900/60 dark:bg-violet-950/25 dark:text-violet-300"><div className="font-semibold">服务事件</div><div className="mt-1">{serviceActionLabel(msg)}</div></div>}

        {hasPropagation && (
          <div>
            <div className="mb-1.5 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">传播与互动</div>
            <div className="flex flex-wrap gap-1.5">
              {msg.views != null && <Badge variant="outline">阅读 {msg.views}</Badge>}
              {msg.forwards != null && <Badge variant="outline">转发 {msg.forwards}</Badge>}
              {msg.reply_count != null && <Badge variant="outline">回复 {msg.reply_count}</Badge>}
              {(msg.reaction_summary || []).map((r, i) => <Badge key={`${r.type}-${r.value}-${i}`} className={r.chosen ? 'bg-sky-600' : 'bg-slate-600'}>{r.value || r.type} {r.count || 0}</Badge>)}
            </div>
          </div>
        )}

        {(msg.media_type || msg.media || msg.media_file) && (
          <div className="rounded-lg border border-fuchsia-200/80 bg-fuchsia-50/50 px-3 py-2 text-xs dark:border-fuchsia-900/50 dark:bg-fuchsia-950/20">
            <div className="font-semibold text-fuchsia-800 dark:text-fuchsia-300">媒体证据 · {mediaMetadataLabel(msg) || msg.media || '附件'}</div>
            {msg.media_file && <div className="mt-1 break-all text-muted-foreground">文件：{msg.media_file}</div>}
            {msg.media_sha256 && <div className="mt-1 break-all font-mono text-[11px] text-foreground">SHA256：{msg.media_sha256}</div>}
            {msg.media_size != null && <div className="mt-1 text-muted-foreground">大小：{msg.media_size} 字节</div>}
            {msg.media_error && <div className="mt-1 text-rose-700 dark:text-rose-300">下载错误：{msg.media_error}</div>}
          </div>
        )}

        {!!activeFlags.length && <div className="flex flex-wrap gap-1.5">{activeFlags.map(flag => <Badge key={flag} variant="outline" className="text-[10px]">{flag}</Badge>)}</div>}

        {msg.raw_ref && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 px-3 py-2 text-xs dark:border-emerald-900/60 dark:bg-emerald-950/20">
            <div className="font-semibold text-emerald-800 dark:text-emerald-300">TL 对象固定层</div>
            <div className="mt-1 grid gap-1 text-muted-foreground">
              <div>文件：<span className="break-all font-mono text-foreground">{msg.raw_ref.file || 'raw/tl_objects.jsonl'}</span></div>
              <div>记录：#{msg.raw_ref.record || '—'} · {msg.raw_ref.tl_type || '未知类型'} · constructor {msg.raw_ref.constructor_id || '—'}</div>
              <div className="break-all font-mono text-[11px] text-foreground">Payload SHA256：{msg.raw_ref.payload_sha256 || '—'}</div>
              <div className="text-[11px]">来源：Telethon TL 对象确定性重序列化；不表示抓取了 Telegram 网络原始报文。</div>
            </div>
          </div>
        )}

        <div className="space-y-2">
          <JsonDetails label="完整转发、回复头与补全状态" value={{ forward_info: msg.forward_info, reply_header: msg.reply_header, reply_resolution: msg.reply_resolution }} />
          <JsonDetails label="消息实体与按钮" value={{ entities: msg.entities, reply_markup: msg.reply_markup }} />
          <JsonDetails label="反应与线程原始结构" value={{ reactions: msg.reactions, replies: msg.replies }} />
          <JsonDetails label="服务动作与媒体原始结构" value={{ service_action: msg.service_action, media_metadata: msg.media_metadata, media_detail: msg.media_detail }} />
          <JsonDetails label="限制与事实核查" value={{ restriction_reason: msg.restriction_reason, factcheck: msg.factcheck }} />
        </div>

        <div className="pt-1 space-y-1">
          <div className="text-[11px] uppercase tracking-wide text-muted-foreground">来源批次</div>
          <div className="flex flex-wrap gap-1.5">
            {(msg.sources || []).map((s, i) => (
              <a key={i} href={s.acquisition_id ? api.tgAcquisitionExportUrl(account, s.acquisition_id) : '#'} target="_blank" rel="noreferrer" className="rounded-full border border-border bg-background px-2 py-1 text-[11px] hover:border-accent/40 hover:text-accent">
                {s.acquisition_id || '—'}
              </a>
            ))}
            {!msg.sources?.length && <span className="text-xs text-muted-foreground">无来源记录</span>}
          </div>
        </div>
      </CardContent>
    </Card>
  )
}

const inAcquisition = (m: Msg, acq: string | null) =>
  !acq || (m.sources || []).some(s => s.acquisition_id === acq)

const projectDialog = (d: Dialog, acq: string | null): Dialog | null => {
  if (!acq) return d
  const messages = (d.messages || []).filter(m => inAcquisition(m, acq))
  if (!messages.length && !(d.messages || []).length && (d.sources || []).some((s: any) => s.acquisition_id === acq)) {
    return {
      ...d,
      messages: [],
      sources: (d.sources || []).filter((s: any) => s.acquisition_id === acq),
    }
  }
  if (!messages.length) return null
  return {
    ...d,
    messages,
    count: messages.length,
    media: messages.filter(m => m.media_file).length,
    sources: (d.sources || []).filter((s: any) => s.acquisition_id === acq),
    latest_date: messages[messages.length - 1]?.date || '',
  }
}

function TelegramSectionRail() {
  const [compact] = useState(true)
  const [hovered, setHovered] = useState(false)
  const mini = compact && !hovered
  const items = [
    {
      to: '/telegram',
      icon: Send,
      label: '账号采集封存',
      desc: '联网验真、选择字段、生成封存批次',
      active: false,
    },
    { to:'/telegram/live', icon:Radio, label:'实时浏览', desc:'在线查看，不写入采集库', active:false },
    {
      to: '',
      icon: Database,
      label: '已下载数据',
      desc: '离线查看、搜索、批次过滤、证据侧栏',
      active: true,
    },
  ]

  const itemNode = (item: typeof items[number]) => {
    const Icon = item.icon
    const cls = cn(
      'block rounded-xl border px-3 py-3 text-left transition-all duration-200',
      mini && 'grid h-12 w-12 place-items-center p-0',
      item.active
        ? 'border-accent/30 bg-accent/10 text-accent shadow-sm'
        : 'border-transparent hover:border-accent/30 hover:bg-muted/50',
    )
    const body = (
      <>
        <div className={cn('flex items-center gap-2 text-sm font-medium', mini && 'justify-center')}>
          <Icon size={mini ? 18 : 15} />
          {!mini && item.label}
        </div>
        {!mini && <div className="mt-1 text-[11px] text-muted-foreground">{item.desc}</div>}
      </>
    )
    return item.to
      ? <Link key={item.label} to={item.to} title={item.label} className={cls}>{body}</Link>
      : <div key={item.label} title={item.label} className={cls}>{body}</div>
  }

  return (
    <aside
      className={cn('sticky top-20 space-y-2 transition-all duration-200', mini ? 'w-16' : 'w-[200px] xl:w-[220px]')}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <div className={cn('rounded-2xl border border-border bg-card/70 p-2 shadow-sm transition-all duration-200', mini && 'rounded-xl p-1.5')}>
        <div className={cn('space-y-2 transition-all duration-200', mini && 'space-y-1.5')}>
          {items.map(itemNode)}
        </div>
      </div>
    </aside>
  )
}

export default function TelegramData() {
  const [sp] = useSearchParams()
  const name = sp.get('name') || ''
  const [data, setData] = useState<any>(null)
  const [accounts, setAccounts] = useState<any[]>([])
  const [cases, setCases] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [acqFilter, setAcqFilter] = useState<'all' | string>('all')
  const [sel, setSel] = useState<number | null>(null)
  const [q, setQ] = useState('')
  const [tab, setTab] = useState<'profile' | 'chats' | 'all' | 'contacts' | 'media' | 'search'>('chats')
  const [sq, setSq] = useState('')
  const [chatQ, setChatQ] = useState('')
  const [allQ, setAllQ] = useState('')
  const [hits, setHits] = useState<any>(null)
  const [searching, setSearching] = useState(false)
  const [ocrBuilding, setOcrBuilding] = useState(false)
  const [ocrStatus, setOcrStatus] = useState('')
  const [ocrError, setOcrError] = useState('')
  const [picked, setPicked] = useState<Msg | null>(null)
  const [evidenceOpen, setEvidenceOpen] = useState(false)
  const [treeView, setTreeView] = useState<TreeViewMode>('overview')
  const [selectedMemberGroupId, setSelectedMemberGroupId] = useState<string | null>(null)
  const [fullscreen, setFullscreen] = useState(false)
  const [fullLoaded, setFullLoaded] = useState(false)
  const [fullLoading, setFullLoading] = useState(false)
  const [dialogLoading, setDialogLoading] = useState<number | null>(null)
  const [jumpContext, setJumpContext] = useState<any>(null)
  const [jumpLoading, setJumpLoading] = useState(false)
  const [jumpError, setJumpError] = useState('')
  const [dialogRenderLimit, setDialogRenderLimit] = useState(160)
  const [victimForm, setVictimForm] = useState<Record<string, string>>({ victim_id: 'V001' })
  const [victimTab, setVictimTab] = useState<VictimTab>('identity')
  const [victimMatches, setVictimMatches] = useState<any>(null)
  const [victimLoading, setVictimLoading] = useState(false)
  const [victimError, setVictimError] = useState('')
  const [victimScope, setVictimScope] = useState<'account' | 'case'>('account')
  const [sensitiveKind, setSensitiveKind] = useState<'all' | 'id_card' | 'mobile' | 'bank_card'>('all')
  const [sensitiveQ, setSensitiveQ] = useState('')
  const [sensitivePage, setSensitivePage] = useState(1)
  const [sensitiveResult, setSensitiveResult] = useState<any>(null)
  const [sensitiveLoading, setSensitiveLoading] = useState(false)
  const [sensitiveError, setSensitiveError] = useState('')

  const doSearch = () => {
    if (!sq.trim()) return
    setSearching(true)
    api.tgSearch(name, sq, activeAcq || '').then(setHits).catch(() => {}).finally(() => setSearching(false))
  }

  const doBuildOcr = async () => {
    if (!name) return
    setOcrBuilding(true)
    setOcrStatus('')
    setOcrError('')
    setSensitiveKind('all')
    setSensitiveQ('')
    setSensitivePage(1)
    setSensitiveResult(null)
    setSensitiveError('')
    try {
      const r = await api.tgBuildOcr(name, { acquisitionId: activeAcq || '', timeout: 60 })
      if (r?.status === 'error') throw new Error(r.error || 'OCR 生成失败')
      const acqCount = Array.isArray(r?.acquisitions) ? r.acquisitions.length : 0
      const failed = (r?.acquisitions || []).reduce((sum: number, row: any) => sum + Number(row.errors || 0), 0)
      setOcrStatus(`内置 OCR 已处理 ${r?.items ?? 0} 张图片${acqCount ? ` / ${acqCount} 个批次` : ''}${failed ? `，其中 ${failed} 张失败，请核对源图片` : ''}`)
      const refreshed = await api.tgData(name, { messages: true })
      setData(refreshed)
      setFullLoaded(true)
      if (sq.trim()) {
        setHits(await api.tgSearch(name, sq, activeAcq || ''))
      }
    } catch (err: any) {
      setOcrError(String(err?.message || err || 'OCR 生成失败'))
    } finally {
      setOcrBuilding(false)
    }
  }

  const doVictimMatch = async () => {
    const caseId = data?.account?.case_id || 'unassigned'
    const anchorText = victimFormToText(victimForm)
    if (!caseId || !anchorText.trim()) return
    setVictimLoading(true)
    setVictimError('')
    try {
      const saved = await api.tgSaveVictimAnchors(caseId, { text: anchorText })
      const normalizedText = victimAnchorsToText(saved.anchors || [])
      setVictimForm(victimLinesToForm(normalizedText))
      const payload = { acquisition_id: activeAcq || '', limit: 1000 }
      const result = victimScope === 'case'
        ? await api.tgCaseVictimMatches(caseId, payload)
        : await api.tgAccountVictimMatches(name, payload)
      setVictimMatches(result)
    } catch (err: any) {
      setVictimError(String(err?.message || err || '比中失败'))
    } finally {
      setVictimLoading(false)
    }
  }
  const setVictimField = (key: string, value: string) => {
    setVictimForm(v => ({ ...v, [key]: value }))
  }

  useEffect(() => {
    setLoading(true)
    setData(null)
    setFullLoaded(false)
    setFullLoading(false)
    setDialogLoading(null)
    setJumpContext(null)
    setJumpLoading(false)
    setJumpError('')
    setDialogRenderLimit(160)
    setSelectedMemberGroupId(null)
    setOcrStatus('')
    setOcrError('')
    if (!name) {
      document.title = workbenchTitle('TG数据分析')
      Promise.all([
        api.tgAccounts().catch(() => []),
        api.tgCases().catch(() => []),
      ])
        .then(([accountRows, caseRows]: any[]) => {
          setAccounts(accountRows || [])
          setCases(caseRows || [])
        })
        .catch(() => {
          setAccounts([])
          setCases([])
        })
        .finally(() => setLoading(false))
      return
    }
    document.title = workbenchTitle(`TG数据 · ${name}`)
    api.tgData(name, { messages: false, groupMembers: false })
      .then((d: any) => {
        setData(d)
        if (d.dialogs?.[0]) {
          setSel(d.dialogs[0].id)
          setPicked(d.dialogs[0].messages?.[0] || null)
        }
      })
      .catch(() => {})
      .finally(() => setLoading(false))
  }, [name])

  useEffect(() => {
    const caseId = data?.account?.case_id
    if (!name || !caseId) return
    api.tgVictimAnchors(caseId)
      .then((r: any) => {
        const text = victimAnchorsToText(r.anchors || [])
        setVictimForm(victimLinesToForm(text))
        setVictimMatches(null)
        setVictimError('')
      })
      .catch(() => {
        setVictimForm({ victim_id: 'V001' })
      })
  }, [name, data?.account?.case_id])

  const dialogs: Dialog[] = data?.dialogs || []
  const acquisitionRows = data?.acquisitions || []
  const activeAcq = acqFilter === 'all' ? null : acqFilter
  const sensitivePageSize = 100

  useEffect(() => {
    setSensitivePage(1)
  }, [sensitiveKind, sensitiveQ, activeAcq])

  useEffect(() => {
    if (!name || treeView !== 'sensitive_findings') return
    let cancelled = false
    const timer = window.setTimeout(() => {
      setSensitiveLoading(true)
      setSensitiveError('')
      api.tgSensitiveFindings(name, {
        kind: sensitiveKind,
        q: sensitiveQ.trim(),
        acquisition_id: activeAcq || '',
        offset: (sensitivePage - 1) * sensitivePageSize,
        limit: sensitivePageSize,
      })
        .then((result: any) => {
          if (!cancelled) setSensitiveResult(result)
        })
        .catch((error: any) => {
          if (!cancelled) {
            setSensitiveResult(null)
            setSensitiveError(String(error?.message || error || '敏感标识扫描失败'))
          }
        })
        .finally(() => {
          if (!cancelled) setSensitiveLoading(false)
        })
    }, 250)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [name, treeView, sensitiveKind, sensitiveQ, sensitivePage, activeAcq])
  const visibleDialogs = useMemo(
    () => dialogs
      .map(d => projectDialog(d, activeAcq))
      .filter(Boolean) as Dialog[],
    [dialogs, activeAcq],
  )
  const filtered = useMemo(
    () => visibleDialogs.filter(d => !q || (d.name || '').toLowerCase().includes(q.toLowerCase())),
    [visibleDialogs, q],
  )
  const groupMemberGroups = useMemo<GroupMemberTreeGroup[]>(() => {
    if (Array.isArray(data?.group_member_groups) && data.group_member_groups.length) {
      return data.group_member_groups
        .map((group: any) => ({
          id: String(group.id ?? ''),
          name: String(group.name || group.id || '未知群组'),
          count: Number(group.count || 0),
        }))
        .filter((group: GroupMemberTreeGroup) => group.id)
        .sort((a: GroupMemberTreeGroup, b: GroupMemberTreeGroup) => a.name.localeCompare(b.name, 'zh-CN'))
    }
    const dialogNames = new Map(visibleDialogs.map(dialog => [String(dialog.id), dialog.name || String(dialog.id)]))
    const buckets = new Map<string, GroupMemberTreeGroup>()
    for (const member of (data?.group_members || [])) {
      const id = String(member.dialog_id ?? '').trim()
      if (!id) continue
      const name = member.dialog_name || member.group_name || member.chat_name || dialogNames.get(id) || id
      const current = buckets.get(id)
      if (current) current.count += 1
      else buckets.set(id, { id, name, count: 1 })
    }
    return Array.from(buckets.values()).sort((a, b) => a.name.localeCompare(b.name, 'zh-CN'))
  }, [data?.group_member_groups, data?.group_members, visibleDialogs])
  const visibleGroupMemberGroups = useMemo(() => {
    const needle = q.trim().toLowerCase()
    if (!needle) return groupMemberGroups
    return groupMemberGroups.filter(group => `${group.name}\n${group.id}`.toLowerCase().includes(needle))
  }, [groupMemberGroups, q])
  const selectedMemberGroup = groupMemberGroups.find(group => group.id === selectedMemberGroupId)
  const cur = filtered.find(d => d.id === sel) || filtered[0]
  const activeDialog = useMemo(() => {
    const ctxDialog = jumpContext?.dialog
    if (cur && ctxDialog && Number(ctxDialog.id) === Number(cur.id)) {
      return { ...cur, ...ctxDialog, messages: ctxDialog.messages || [] } as Dialog
    }
    return cur
  }, [cur, jumpContext])
  const jumpToOriginal = async (dialogId: number | string, messageId: number | string, fallback?: any) => {
    if (!dialogId || !messageId) return
    const did = Number(dialogId)
    const mid = Number(messageId)
    setQ('')
    setSel(did)
    setTreeView('dialog')
    setPicked(fallback ? ({ ...fallback, id: mid } as Msg) : null)
    setJumpContext(null)
    setJumpError('')
    setJumpLoading(true)
    try {
      const r = await api.tgMessageContext(name, did, mid, { before: 40, after: 40, acquisitionId: activeAcq || '' })
      setJumpContext(r)
      const target = (r?.dialog?.messages || []).find((m: Msg) => Number(m.id) === mid)
      setPicked(target || fallback || null)
      setChatQ('')
    } catch (err: any) {
      setJumpError(String(err?.message || err || '消息上下文加载失败'))
    } finally {
      setJumpLoading(false)
    }
  }
  const expandJumpContext = async (direction: 'older' | 'newer') => {
    const ctx = activeDialog?.context_window
    const did = activeDialog?.id
    const mid = Number(ctx?.target_message_id || picked?.id || 0)
    if (!did || !mid || !ctx) return
    const nextBefore = direction === 'older' ? Number(ctx.before || 40) + 160 : Number(ctx.before || 40)
    const nextAfter = direction === 'newer' ? Number(ctx.after || 40) + 160 : Number(ctx.after || 40)
    setJumpLoading(true)
    setJumpError('')
    try {
      const r = await api.tgMessageContext(name, did, mid, { before: nextBefore, after: nextAfter, acquisitionId: activeAcq || '' })
      setJumpContext(r)
      const target = (r?.dialog?.messages || []).find((m: Msg) => Number(m.id) === mid)
      setPicked(target || picked || null)
    } catch (err: any) {
      setJumpError(String(err?.message || err || '上下文扩展失败'))
    } finally {
      setJumpLoading(false)
    }
  }
  const curMessages = useMemo(() => {
    const rows = activeDialog?.messages || []
    const needle = chatQ.trim().toLowerCase()
    if (!needle) return rows
    return rows.filter(m => messageSearchBlob(m).includes(needle))
  }, [activeDialog, chatQ])
  const renderedCurMessages = useMemo(() => {
    if (activeDialog?.context_window) return curMessages
    return curMessages.slice(0, Math.max(1, dialogRenderLimit))
  }, [activeDialog?.context_window, curMessages, dialogRenderLimit])
  const dialogRenderPending = !activeDialog?.context_window && renderedCurMessages.length < curMessages.length
  const monthTimeline = useMemo(() => {
    const buckets = new Map<string, MonthTimelineItem>()
    curMessages.forEach((m, index) => {
      const key = localMonthKey(m.date)
      const current = buckets.get(key)
      if (current) {
        current.count += 1
        return
      }
      buckets.set(key, {
        key,
        label: monthLabel(key),
        shortLabel: monthShortLabel(key),
        count: 1,
        firstMessageId: Number(m.id),
        firstIndex: index,
      })
    })
    return Array.from(buckets.values()).sort((a, b) => a.key.localeCompare(b.key))
  }, [curMessages])
  const activeMonth = picked?.date ? localMonthKey(picked.date) : monthTimeline[0]?.key
  const jumpToMonth = (item: MonthTimelineItem) => {
    const target = curMessages[item.firstIndex]
    if (!target) return
    if (!activeDialog?.context_window && item.firstIndex >= dialogRenderLimit) {
      setDialogRenderLimit(Math.min(curMessages.length, item.firstIndex + 160))
    }
    setPicked(target)
    window.setTimeout(() => {
      document.getElementById(`tg-msg-${item.firstMessageId}`)?.scrollIntoView({ block: 'center', behavior: 'smooth' })
    }, 120)
  }
  const contextWindow = activeDialog?.context_window
  const canLoadOlderContext = !!contextWindow && Number(contextWindow.start_index || 0) > 0
  const canLoadNewerContext = !!contextWindow && Number(contextWindow.end_index || 0) < Number(contextWindow.total_in_scope || 0) - 1
  const viewStats = useMemo(() => ({
    dialogs: filtered.length,
    messages: filtered.reduce((n, d) => n + (d.count || d.messages?.length || 0), 0),
    media: filtered.reduce((n, d) => n + (d.media || 0), 0),
    groups: filtered.filter(isGroupDialog).length,
    contacts: data?.stats?.contacts || 0,
  }), [filtered, data?.stats?.contacts])
  const allMedia = useMemo(
    () => visibleDialogs.flatMap(d => d.messages
      .filter(m => m.media_file)
      .map(m => ({ ...m, dname: d.name }))),
    [visibleDialogs],
  )
  const allMessages = useMemo(() => {
    const rows = visibleDialogs.flatMap(d => d.messages.map(m => ({
      ...m,
      dname: d.name,
      dialog_id: d.id,
      dialog: d,
    } as Msg & { dname: string; dialog_id: number; dialog: Dialog })))
    const needle = allQ.trim().toLowerCase()
    const matched = needle ? rows.filter(m => messageSearchBlob(m).includes(needle) || (m.dname || '').toLowerCase().includes(needle)) : rows
    return matched.sort((a, b) => String(a.date || '').localeCompare(String(b.date || '')) || (a.id || 0) - (b.id || 0))
  }, [visibleDialogs, allQ])
  const groupedAllMessages = useMemo(() => groupMessageRows(allMessages), [allMessages])

  const groupedMessages = useMemo(() => {
    if (!activeDialog) return []
    return groupMessageRows(renderedCurMessages, activeDialog.album_groups || [])
  }, [activeDialog, renderedCurMessages])

  useEffect(() => {
    setDialogRenderLimit(160)
  }, [activeDialog?.id, chatQ, activeDialog?.context_window])

  useEffect(() => {
    if (treeView !== 'dialog' || !picked?.id || !activeDialog?.context_window) return
    const timer = window.setTimeout(() => {
      document.getElementById(`tg-msg-${picked.id}`)?.scrollIntoView({ block: 'center', behavior: 'smooth' })
    }, 80)
    return () => window.clearTimeout(timer)
  }, [treeView, picked?.id, activeDialog?.context_window])

  useEffect(() => {
    const id = cur?.id
    if (!name || !data || !id || treeView !== 'dialog') return
    if (jumpContext?.dialog && Number(jumpContext.dialog.id) === Number(id)) return
    const base = dialogs.find(d => d.id === id)
    if (!base || dialogLoading === id) return
    const needsMessages = (base.messages || []).length === 0 && (base.count || 0) > 0
    const needsFullEntity = !!base.entity_detail && !Object.prototype.hasOwnProperty.call(base.entity_detail, 'full')
    const needsExtendedEvidence = !!base.extended_evidence_compacted || [
      base.referenced_messages, base.forum_topics, base.admin_log, base.join_requests,
      base.invite_history, base.member_management, base.group_call, base.scheduled_messages,
    ].some(state => state?.compacted)
    if (!needsMessages && !needsFullEntity && !needsExtendedEvidence) return
    let cancelled = false
    setDialogLoading(id)
    api.tgDialogData(name, id)
      .then((r: any) => {
        if (cancelled || !r?.dialog) return
        setData((prev: any) => {
          if (!prev?.dialogs) return prev
          return {
            ...prev,
            dialogs: prev.dialogs.map((d: Dialog) => d.id === id ? { ...d, ...r.dialog } : d),
          }
        })
        if (!cancelled) setPicked(r.dialog.messages?.[0] || null)
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setDialogLoading(v => v === id ? null : v)
      })
    return () => { cancelled = true }
  }, [name, data, dialogs, cur?.id, cur?.count, treeView, jumpContext])

  useEffect(() => {
    if (!name || !data || fullLoaded || fullLoading) return
    if (treeView !== 'all_messages' && treeView !== 'media') return
    let cancelled = false
    setFullLoading(true)
    api.tgData(name, { messages: true })
      .then((d: any) => {
        if (cancelled) return
        setData(d)
        setFullLoaded(true)
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setFullLoading(false)
      })
    return () => { cancelled = true }
  }, [name, data, treeView, fullLoaded])

  useEffect(() => {
    if (cur?.id !== sel) setSel(cur?.id || null)
    setPicked(cur?.messages?.[0] || null)
    setChatQ('')
  }, [cur?.id, activeAcq])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setFullscreen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const messagePanelStyle = fullscreen ? TELEGRAM_FULLSCREEN_STYLE : TELEGRAM_PANEL_STYLE
  const messagePanelClass = cn(
    'rounded-xl border border-border bg-white text-slate-950 overflow-hidden flex flex-col min-w-0 dark:bg-background dark:text-foreground',
    fullscreen && 'fixed inset-3 z-[80] shadow-2xl',
  )
  const withEvidenceColumn = !fullscreen && evidenceOpen && (treeView === 'dialog' || treeView === 'all_messages')

  if (loading) return <div className="grid place-items-center h-[70vh]"><Loader2 className="animate-spin text-muted-foreground" /></div>
  if (!name) {
    const accountTotal = accounts.length
    const analyzableTotal = accounts.filter(a => (a.acquisitions?.length || 0) > 0).length
    const acquisitionTotal = accounts.reduce((n, a) => n + (a.acquisitions?.length || 0), 0)
    const latestMessageTotal = accounts.reduce((n, a) => n + (a.latest_acquisition?.messages || 0), 0)
    const caseMeta = new Map(cases.map(c => [String(c.case_id || 'unassigned'), c]))
    const acqTime = (a: any) => String(a?.latest_acquisition?.finished_at || a?.latest_acquisition?.created_at || '')
    const latestCaseAcqTime = (rows: any[]) => rows.reduce((max, a) => {
      const t = acqTime(a)
      return t && t > max ? t : max
    }, '')
    const groupedCases = (() => {
      const map = new Map<string, { case_id: string; title: string; root: string; created_at: string; updated_at: string; accounts: any[] }>()
      for (const c of cases) {
        const cid = String(c.case_id || 'unassigned')
        map.set(cid, {
          case_id: cid,
          title: c.title || (cid === 'unassigned' ? '未归档案件' : cid),
          root: c.root || '',
          created_at: c.created_at || '',
          updated_at: c.updated_at || '',
          accounts: [],
        })
      }
      for (const a of accounts) {
        const cid = String(a.case_id || 'unassigned')
        const meta = caseMeta.get(cid)
        if (!map.has(cid)) {
          map.set(cid, {
            case_id: cid,
            title: meta?.title || (cid === 'unassigned' ? '未归档案件' : cid),
            root: meta?.root || '',
            created_at: meta?.created_at || '',
            updated_at: meta?.updated_at || '',
            accounts: [],
          })
        }
        map.get(cid)!.accounts.push(a)
      }
      return Array.from(map.values())
        .filter(g => g.accounts.length > 0 || g.case_id !== 'unassigned')
        .sort((a, b) => {
          if (a.case_id === 'unassigned') return 1
          if (b.case_id === 'unassigned') return -1
          const at = latestCaseAcqTime(a.accounts)
          const bt = latestCaseAcqTime(b.accounts)
          if (at || bt) return String(bt).localeCompare(String(at))
          return String(b.created_at || b.updated_at || '').localeCompare(String(a.created_at || a.updated_at || '')) || a.title.localeCompare(b.title, 'zh-CN')
        })
    })()
    return (
      <div className="max-w-none">
        <div className="grid grid-cols-[auto_minmax(0,1fr)] gap-4 items-start">
          <TelegramSectionRail />
          <div className="space-y-4 min-w-0">
            <div className="overflow-hidden rounded-2xl border border-border/80 bg-card shadow-sm">
              <div
                className="border-b border-border/70 p-5"
                style={{
                  backgroundImage: `linear-gradient(135deg, rgba(240,249,255,.96), rgba(255,255,255,.92)), url("${telegramPatternUrl}")`,
                  backgroundSize: 'auto, 520px auto',
                }}
              >
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div className="flex items-start gap-3">
                    <div className="grid h-12 w-12 place-items-center rounded-2xl bg-accent/15 text-accent ring-1 ring-accent/20"><Database size={22} /></div>
                    <div>
                      <h1 className="text-xl font-semibold">Telegram 数据分析</h1>
                      <p className="mt-1 text-xs text-muted-foreground">离线查看采集批次与官方导出资料，按案件浏览、查询和检索。</p>
                    </div>
                  </div>
                  <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                    <div className="rounded-xl border border-border/70 bg-background/80 px-3 py-2 shadow-sm">
                      <div className="text-muted-foreground">登记账号</div>
                      <div className="mt-1 text-base font-semibold">{accountTotal}</div>
                    </div>
                    <div className="rounded-xl border border-border/70 bg-background/80 px-3 py-2 shadow-sm">
                      <div className="text-muted-foreground">可分析</div>
                      <div className="mt-1 text-base font-semibold">{analyzableTotal}</div>
                    </div>
                    <div className="rounded-xl border border-border/70 bg-background/80 px-3 py-2 shadow-sm">
                      <div className="text-muted-foreground">封存批次</div>
                      <div className="mt-1 text-base font-semibold">{acquisitionTotal}</div>
                    </div>
                    <div className="rounded-xl border border-border/70 bg-background/80 px-3 py-2 shadow-sm">
                      <div className="text-muted-foreground">最新消息</div>
                      <div className="mt-1 text-base font-semibold">{latestMessageTotal}</div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
            <OfficialExportImport />
            <Card className="overflow-hidden border-border/80 shadow-sm">
              <CardContent className="p-0">
                <div className="border-b border-border/70 bg-gradient-to-r from-sky-50 via-background to-background px-4 py-3 dark:from-sky-950/20">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="text-sm font-semibold">按案件选择已登记账号</div>
                      <div className="mt-0.5 text-[11px] text-muted-foreground">案件是取证容器；先选案件分组，再进入该案件下的 Telegram 账号分析。</div>
                    </div>
                    <Badge variant="outline" className="bg-background/80">{groupedCases.length} 个案件分组</Badge>
                  </div>
                </div>
                <div className="space-y-4 p-4">
                  {groupedCases.map((group, idx) => {
                    const caseAcqs = group.accounts.reduce((n, a) => n + (a.acquisitions?.length || 0), 0)
                    const caseAnalyzable = group.accounts.filter(a => (a.acquisitions?.length || 0) > 0).length
                    const caseMessages = group.accounts.reduce((n, a) => n + (a.latest_acquisition?.messages || 0), 0)
                    const latestCaseTime = latestCaseAcqTime(group.accounts)
                    const tones = [
                      { rail: 'bg-sky-500', chip: 'bg-sky-50 text-sky-700 ring-sky-100 dark:bg-sky-950/30 dark:text-sky-300', glow: 'from-sky-50/90 via-white to-background dark:from-sky-950/20' },
                      { rail: 'bg-violet-500', chip: 'bg-violet-50 text-violet-700 ring-violet-100 dark:bg-violet-950/30 dark:text-violet-300', glow: 'from-violet-50/90 via-white to-background dark:from-violet-950/20' },
                      { rail: 'bg-emerald-500', chip: 'bg-emerald-50 text-emerald-700 ring-emerald-100 dark:bg-emerald-950/30 dark:text-emerald-300', glow: 'from-emerald-50/90 via-white to-background dark:from-emerald-950/20' },
                      { rail: 'bg-amber-500', chip: 'bg-amber-50 text-amber-700 ring-amber-100 dark:bg-amber-950/30 dark:text-amber-300', glow: 'from-amber-50/90 via-white to-background dark:from-amber-950/20' },
                    ][idx % 4]
                    return (
                      <section key={group.case_id} className="relative overflow-hidden rounded-3xl border border-border/80 bg-card shadow-sm ring-1 ring-black/[0.02]">
                        <div className={cn('absolute left-0 top-0 h-full w-1.5', tones.rail)} />
                        <div className={cn('border-b border-border/70 bg-gradient-to-r px-5 py-4', tones.glow)}>
                          <div className="flex flex-wrap items-start justify-between gap-3">
                            <div className="flex min-w-0 items-start gap-3 pl-1.5">
                              <div className={cn('grid h-11 w-11 shrink-0 place-items-center rounded-2xl text-sm font-bold ring-1', tones.chip)}>
                                {String(idx + 1).padStart(2, '0')}
                              </div>
                              <div className="min-w-0">
                                <div className="flex flex-wrap items-center gap-2">
                                  <div className="flex items-center gap-2 text-base font-semibold">
                                    <Folder size={16} className="text-accent" />
                                    <span className="truncate">{group.title}</span>
                                  </div>
                                  <Badge variant={caseAnalyzable ? 'default' : 'outline'}>{caseAnalyzable ? '含可分析账号' : '暂无可分析账号'}</Badge>
                                </div>
                                <div className="mt-1 text-[11px] text-muted-foreground">
                                  案件名称：<span className="text-foreground">{group.title}</span>
                                  <span className="ml-2">案件标识：{group.case_id}</span>
                                </div>
                                <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
                                  <span>创建时间：{localDateTime(group.created_at) || '—'}</span>
                                  <span>最新采集：{localDateTime(latestCaseTime) || '暂无采集'}</span>
                                </div>
                                <div className="mt-1 max-w-[920px] truncate text-[11px] text-muted-foreground">
                                  保存路径：{group.root || '默认案件目录'}
                                </div>
                              </div>
                            </div>
                            <div className="grid grid-cols-2 gap-1.5 text-[11px] sm:grid-cols-4">
                              <div className="rounded-xl border border-border/70 bg-background/85 px-3 py-2 shadow-sm">
                                <div className="text-muted-foreground">账号</div>
                                <div className="text-sm font-semibold">{group.accounts.length}</div>
                              </div>
                              <div className="rounded-xl border border-border/70 bg-background/85 px-3 py-2 shadow-sm">
                                <div className="text-muted-foreground">可分析</div>
                                <div className="text-sm font-semibold">{caseAnalyzable}</div>
                              </div>
                              <div className="rounded-xl border border-border/70 bg-background/85 px-3 py-2 shadow-sm">
                                <div className="text-muted-foreground">封存</div>
                                <div className="text-sm font-semibold">{caseAcqs}</div>
                              </div>
                              <div className="rounded-xl border border-border/70 bg-background/85 px-3 py-2 shadow-sm">
                                <div className="text-muted-foreground">消息</div>
                                <div className="text-sm font-semibold">{caseMessages}</div>
                              </div>
                            </div>
                          </div>
                        </div>
                        <div className="bg-muted/10 p-4">
                        {group.accounts.length ? (
                        <div className="grid grid-cols-1 gap-3 xl:grid-cols-2 2xl:grid-cols-3">
                  {group.accounts.map(a => (
                    <Link
                      key={a.name}
                      to={`/telegram/data?name=${encodeURIComponent(a.name)}`}
                      className="group rounded-2xl border border-border/80 bg-background p-4 shadow-sm transition hover:-translate-y-0.5 hover:border-accent/35 hover:shadow-md"
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="flex min-w-0 items-start gap-3">
                          <div className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-accent/12 text-base font-semibold text-accent ring-1 ring-accent/15">
                            {initialsOf(a.display_name || a.meta?.name || a.name)}
                          </div>
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <div className="truncate font-semibold">{a.display_name || a.meta?.name || a.name}</div>
                              <Badge variant={a.acquisitions?.length ? 'default' : 'outline'}>
                                {a.acquisitions?.length ? '可分析' : '无封存'}
                              </Badge>
                            </div>
                            <div className="mt-1 truncate text-xs text-muted-foreground">
                              {a.meta?.username ? `@${a.meta.username}` : '未设置 @username'} · {a.phone || '未记录手机号'}
                            </div>
                            <div className="mt-1 break-all text-[11px] text-muted-foreground">账号空间：{a.account_id || '—'}</div>
                          </div>
                        </div>
                        <Send size={16} className="mt-1 shrink-0 text-accent opacity-70 transition group-hover:translate-x-0.5 group-hover:opacity-100" />
                      </div>
                      <div className="mt-3 grid grid-cols-3 gap-2 text-xs">
                        <div className="rounded-xl border border-border/70 bg-background/75 px-3 py-2">
                          <div className="text-[11px] text-muted-foreground">封存</div>
                          <div className="font-semibold">{a.acquisitions?.length || 0}</div>
                        </div>
                        <div className="rounded-xl border border-border/70 bg-background/75 px-3 py-2">
                          <div className="text-[11px] text-muted-foreground">最新消息</div>
                          <div className="font-semibold">{a.latest_acquisition?.messages || 0}</div>
                        </div>
                        <div className="rounded-xl border border-border/70 bg-background/75 px-3 py-2">
                          <div className="text-[11px] text-muted-foreground">最新批次</div>
                          <div className="truncate font-semibold">{a.latest_acquisition?.acquisition_id || '—'}</div>
                        </div>
                      </div>
                    </Link>
                  ))}
                        </div>
                        ) : (
                          <div className="rounded-2xl border border-dashed border-border bg-background/70 p-5 text-sm text-muted-foreground">
                            该案件当前没有登记 Telegram 账号。需要先到“账号采集封存”把账号加入该案件。
                          </div>
                        )}
                        </div>
                      </section>
                    )
                  })}
                  {!accounts.length && (
                    <div className="col-span-full rounded-xl border border-dashed border-border bg-muted/20 p-6 text-sm text-muted-foreground">
                      暂无可分析资料。可在上方导入官方导出目录，或到“账号与采集”保存账号数据。
                    </div>
                  )}
                </div>
              </CardContent>
            </Card>
          </div>
        </div>
      </div>
    )
  }
  const refreshDownloaded = () => {
    api.tgData(name, {messages:true,groupMembers:true}).then(d=>{setData(d);setFullLoaded(true);setJumpContext(null)}).catch(()=>{})
  }
  if (!data) return <><SyncPanel key={name} name={name} onSaved={refreshDownloaded}/><div className="tg-empty">该账号暂无已下载数据。选择同步范围并开始下载后，内容会出现在这里。</div></>

  const latest = data.acquisitions?.[0]

  return (
    <div className="max-w-none space-y-4">
      {data.account?.offline_only ? <section className="rounded-xl border border-violet-200 bg-violet-50/40 p-5 dark:border-border dark:bg-card" aria-label="官方导出离线资料"><div className="flex flex-wrap items-start justify-between gap-4"><div><h2 className="text-base font-semibold">官方导出 · {String(data.account.import_format || '').toUpperCase()} 离线资料</h2><p className="mt-2 text-xs leading-5 text-muted-foreground">时间线、全局搜索、敏感标识发现与本案受害人命中均使用本地数据。仅反映导出文件已有内容，消息时间与本次导入时间分别保留。</p><p className="mt-2 break-all text-xs text-muted-foreground">原导出目录：{data.account.import_directory}</p></div><Link className="tg-action" to="/telegram/data">返回资料库 / 导入其他目录</Link></div><p className="mt-3 text-xs leading-5 text-muted-foreground">{data.account.import_format === 'html' ? 'HTML 未包含的真实 ID、消息方向和账号资料保留未知；界面姓名来自原导出页面。' : '原始 JSON 文档保留快照和哈希，结构化消息可回溯来源文件与记录位置。'} 引用附件需保留原目录；未复制的附件尚未做内容哈希校验。</p></section> : <SyncPanel key={name} name={name} dialogs={data.dialogs} onSaved={refreshDownloaded}/>}
      {activeDialog&&!data.account?.offline_only&&<div className="tg-sync-actions"><Link className="tg-action" to={`/telegram/retention?name=${encodeURIComponent(name)}&dialog=${activeDialog.id}`}>留存此会话后续变化</Link><Link className="tg-action" to={`/telegram/data?name=${encodeURIComponent(name)}&dialog=${activeDialog.id}&view=delivery`}>交付此会话文件夹</Link>{picked?.id&&<Link className="tg-action" to={`/telegram/data?name=${encodeURIComponent(name)}&dialog=${activeDialog.id}&messages=${picked.id}&view=delivery`}>交付选定消息</Link>}</div>}
      <div className="sticky top-0 z-20 rounded-xl border border-border bg-card/95 px-3 py-2 shadow-sm backdrop-blur">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <div className="truncate text-sm font-medium">
              {data.account?.display_name || data.account?.name || data.me?.name || name}
              <span className="ml-2 text-xs font-normal text-muted-foreground">
                uid {data.me?.id || '—'} · {data.acquisitions?.length || 0} 次封存
              </span>
            </div>
            <div className="text-xs text-muted-foreground">常用浏览入口在左侧证据树；案件定位重点功能固定在顶部。</div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
              <Button
                variant={treeView === 'all_messages' ? 'default' : 'outline'}
                className="shrink-0"
                onClick={() => setTreeView('all_messages')}
              >
                <Hash size={15} />
                时间线展示
              </Button>
              <Button
                variant={treeView === 'global_search' ? 'default' : 'outline'}
                className="shrink-0"
                onClick={() => setTreeView('global_search')}
              >
                <Search size={15} />
                全局搜索
              </Button>
              <Button
                variant={treeView === 'sensitive_findings' ? 'default' : 'outline'}
                className="shrink-0"
                onClick={() => setTreeView('sensitive_findings')}
              >
                <ScanText size={15} />
                敏感标识发现
              </Button>
              <Button
                className={cn('shrink-0', treeView === 'victim_matches' && 'ring-2 ring-accent/30')}
                onClick={() => setTreeView('victim_matches')}
              >
                <Target size={15} />
                本案受害人命中
              </Button>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-[auto_minmax(0,1fr)] gap-4 items-start">
        <TelegramSectionRail />
        <div className="min-w-0">
      {tab === 'chats' && (
        <div className={cn(
          'grid gap-4',
          withEvidenceColumn
            ? '2xl:grid-cols-[260px_minmax(0,1fr)_300px] xl:grid-cols-[240px_minmax(0,1fr)]'
            : 'xl:grid-cols-[260px_minmax(0,1fr)]',
        )}>
          <div className="flex min-h-0 flex-col rounded-xl border border-border bg-card/40 overflow-hidden" style={TELEGRAM_PANEL_STYLE}>
            <div className="p-2 border-b border-border">
              <div className="relative">
                <Search size={13} className="absolute left-2 top-2.5 text-muted-foreground" />
                <input
                  value={q}
                  onChange={e => setQ(e.target.value)}
                  placeholder="搜索会话"
                  className="w-full rounded-md border border-border bg-background pl-7 pr-2 py-1.5 text-sm outline-none focus:border-accent/50"
                />
              </div>
            </div>
            <div className="min-h-0 flex-1 overflow-auto">
              <EvidenceTree
                accountLabel={data.account?.display_name || data.account?.name || data.me?.name || name}
                dialogs={filtered}
                groupMemberGroups={visibleGroupMemberGroups}
                selectedMemberGroupId={selectedMemberGroupId}
                selectedId={sel}
                query={q}
                onSelect={(id) => { setJumpContext(null); setJumpError(''); setSel(id); setTreeView('dialog') }}
                activeSection={treeView}
                onOpenProfile={() => setTreeView('profile')}
                onOpenSessions={() => setTreeView('sessions')}
                onOpenContacts={(kind) => setTreeView(kind)}
                onOpenGroups={() => setTreeView('groups_list')}
                onOpenGroupMembers={(dialogId) => {
                  setSelectedMemberGroupId(dialogId)
                  setTreeView('group_members')
                }}
                onOpenMedia={() => setTreeView('media')}
                onOpenSeal={() => setTreeView('seal')}
                stats={{ ...(data.stats || {}), ...viewStats, acquisitions: data.acquisitions?.length || 0 }}
              />
            </div>
          </div>

          {treeView === 'overview' ? (
            <AccountOverviewPanel
              data={data}
              latest={latest}
              name={name}
              acquisitionRows={acquisitionRows}
              acqFilter={acqFilter}
              setAcqFilter={setAcqFilter}
              viewStats={viewStats}
            />
          ) : treeView === 'dialog' ? (
            <div className={messagePanelClass} style={messagePanelStyle}>
              {activeDialog ? (
                <>
                  <div className="min-h-[60px] px-4 py-2 border-b border-border flex flex-wrap items-center justify-between gap-3 bg-white dark:bg-background">
                    <div className="min-w-0 flex items-center gap-3">
                      <ChevronLeft size={24} className="text-muted-foreground shrink-0" />
                      <EvidenceAvatar
                        name={activeDialog.name || String(activeDialog.id)}
                        photo={(activeDialog.entity_detail?.profile_photos || []).find(p => p.media_file) || activeDialog.profile_photo}
                        className="h-10 w-10"
                      />
                      <div className="min-w-0">
                        <div className="text-xl font-semibold truncate">{activeDialog.name}</div>
                        <div className="text-xs text-muted-foreground">
                          {chatQ.trim() ? `命中 ${curMessages.length} / ` : ''}
                          {activeDialog.context_window
                            ? `${curMessages.length} 条上下文 / `
                            : curMessages.length > renderedCurMessages.length
                              ? `已显示 ${renderedCurMessages.length} / ${curMessages.length} 条 · `
                              : ''}
                          {activeDialog.count} 条消息 · {activeDialog.media} 个媒体 · {activeDialog.dialog_type_label || (activeDialog.is_group ? '群' : activeDialog.is_channel ? '频道' : '私聊')}
                        </div>
                      </div>
                    </div>
                    <div className="flex min-w-0 flex-wrap items-center justify-end gap-2 text-xs text-muted-foreground">
                      <div className="relative w-56 max-w-[42vw]">
                        <Search size={13} className="absolute left-2 top-2 text-muted-foreground" />
                        <input
                          value={chatQ}
                          onChange={e => setChatQ(e.target.value)}
                          placeholder="搜索本会话文字 / OCR"
                          className="h-8 w-full rounded-md border border-border bg-background pl-7 pr-7 text-xs outline-none focus:border-accent/50"
                        />
                        {chatQ && (
                          <button
                            onClick={() => setChatQ('')}
                            className="absolute right-2 top-1.5 text-muted-foreground hover:text-foreground"
                            title="清空本会话搜索"
                          >
                            ×
                          </button>
                        )}
                      </div>
                      <ShieldCheck size={13} />
                      {activeDialog.sources?.length || 0} 次封存来源
                      {activeDialog.context_window && (
                        <Button
                          variant="outline"
                          className="h-7 px-2 text-xs"
                          onClick={() => { setJumpContext(null); setJumpError(''); setDialogRenderLimit(160) }}
                        >
                          完整会话分页
                        </Button>
                      )}
                      <Button variant="outline" className="h-7 px-2 text-xs" onClick={() => setEvidenceOpen(v => !v)}>
                        {evidenceOpen ? <PanelRightClose size={13} /> : <PanelRightOpen size={13} />}
                        证据栏
                      </Button>
                      <Button variant="outline" className="h-7 px-2 text-xs" onClick={() => setFullscreen(v => !v)}>
                        {fullscreen ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
                        {fullscreen ? '退出全屏' : '全屏'}
                      </Button>
                    </div>
                  </div>
                  <div className="relative min-h-0 flex-1">
                    <div className="h-full overflow-auto" style={TELEGRAM_CHAT_BG}>
                    <div className={cn('mx-auto max-w-[1120px] px-8 py-4 pb-8', monthTimeline.length > 1 && 'lg:pr-24')}>
                      <DialogExtendedEvidence dialog={activeDialog} />
                      {activeDialog.context_window && (
                        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-800">
                          <div>
                            快速跳转模式：当前显示命中上下文 {activeDialog.context_window.returned} 条
                            {activeDialog.context_window.total_in_scope
                              ? `（第 ${Number(activeDialog.context_window.start_index || 0) + 1}–${Number(activeDialog.context_window.end_index || 0) + 1} / ${activeDialog.context_window.total_in_scope} 条）`
                              : ''}
                            。按需向前/向后扩展，不一次性渲染大群全量消息。
                          </div>
                          <div className="flex gap-1.5">
                            <Button
                              variant="outline"
                              className="h-7 bg-white px-2 text-xs"
                              disabled={jumpLoading || !canLoadOlderContext}
                              onClick={() => expandJumpContext('older')}
                            >
                              {jumpLoading ? <Loader2 size={12} className="animate-spin" /> : <ChevronLeft size={12} />}
                              加载更早
                            </Button>
                            <Button
                              variant="outline"
                              className="h-7 bg-white px-2 text-xs"
                              disabled={jumpLoading || !canLoadNewerContext}
                              onClick={() => expandJumpContext('newer')}
                            >
                              加载更晚
                              {jumpLoading ? <Loader2 size={12} className="animate-spin" /> : <ChevronRight size={12} />}
                            </Button>
                          </div>
                        </div>
                      )}
                      {jumpError && (
                        <div className="mb-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">{jumpError}</div>
                      )}
                      {dialogRenderPending && (
                        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                          <span>完整会话分页显示：已显示 {renderedCurMessages.length} / {curMessages.length} 条。</span>
                          <Button
                            variant="outline"
                            className="h-7 bg-white px-2 text-xs"
                            onClick={() => setDialogRenderLimit(limit => Math.min(limit + 160, curMessages.length))}
                          >
                            继续显示 160 条
                          </Button>
                        </div>
                      )}
                      {groupedMessages.map((row, idx) => row.type === 'day'
                        ? <DaySeparator key={`d-${idx}`} label={row.label || ''} />
                        : row.type === 'album'
                          ? <AlbumBubble key={`a-${row.messages?.[0]?.grouped_id || idx}`} messages={row.messages || []} dialog={activeDialog} selfName={data?.me?.name || name} onSelect={setPicked} />
                          : <Bubble key={row.msg!.id} m={row.msg!} dialog={activeDialog} selfName={data?.me?.name || name} query={chatQ} active={picked?.id === row.msg!.id} onSelect={() => setPicked(row.msg!)} />
                      )}
                      {!groupedMessages.length && (
                        <div className="grid min-h-[320px] place-items-center text-sm text-muted-foreground">
                          {jumpLoading
                            ? <span className="inline-flex items-center gap-2"><Loader2 size={16} className="animate-spin" />正在加载命中上下文…</span>
                            : dialogLoading === activeDialog.id
                            ? <span className="inline-flex items-center gap-2"><Loader2 size={16} className="animate-spin" />正在加载该会话消息…</span>
                            : chatQ.trim() ? '本会话无匹配消息' : '该会话没有可显示消息'}
                        </div>
                      )}
                      {dialogRenderPending && groupedMessages.length > 0 && (
                        <div className="mt-4 flex justify-center">
                          <Button
                            variant="outline"
                            className="bg-white/90"
                            onClick={() => setDialogRenderLimit(limit => Math.min(limit + 160, curMessages.length))}
                          >
                            继续显示 160 条（{renderedCurMessages.length} / {curMessages.length}）
                          </Button>
                        </div>
                      )}
                    </div>
                    </div>
                    <MonthTimelineRail items={monthTimeline} activeMonth={activeMonth} onJump={jumpToMonth} />
                  </div>
                </>
              ) : (
                <div className="grid place-items-center h-full text-sm text-muted-foreground">选择左侧会话</div>
              )}
            </div>
          ) : treeView === 'all_messages' ? (
            <div className={messagePanelClass} style={messagePanelStyle}>
              <div className="min-h-[60px] px-4 py-2 border-b border-border flex flex-wrap items-center justify-between gap-3 bg-white dark:bg-background">
                <div className="min-w-0">
                  <div className="text-xl font-semibold truncate">时间线展示</div>
                  <div className="text-xs text-muted-foreground">
                    {allQ.trim() ? `命中 ${allMessages.length} / ` : ''}{viewStats.messages} 条消息 · {activeAcq || '全部批次'} · 按时间线合并展示
                  </div>
                </div>
                <div className="flex min-w-0 flex-wrap items-center justify-end gap-2 text-xs text-muted-foreground">
                  <div className="relative w-64 max-w-[44vw]">
                    <Search size={13} className="absolute left-2 top-2 text-muted-foreground" />
                    <input
                      value={allQ}
                      onChange={e => setAllQ(e.target.value)}
                      placeholder="搜索时间线 / OCR / 会话名"
                      className="h-8 w-full rounded-md border border-border bg-background pl-7 pr-7 text-xs outline-none focus:border-accent/50"
                    />
                    {allQ && (
                      <button
                        onClick={() => setAllQ('')}
                        className="absolute right-2 top-1.5 text-muted-foreground hover:text-foreground"
                        title="清空时间线搜索"
                      >
                        ×
                      </button>
                    )}
                  </div>
                  <Button variant="outline" className="h-7 px-2 text-xs" onClick={() => setEvidenceOpen(v => !v)}>
                    {evidenceOpen ? <PanelRightClose size={13} /> : <PanelRightOpen size={13} />}
                    证据栏
                  </Button>
                  <Button variant="outline" className="h-7 px-2 text-xs" onClick={() => setFullscreen(v => !v)}>
                    {fullscreen ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
                    {fullscreen ? '退出全屏' : '全屏'}
                  </Button>
                </div>
              </div>
              <div className="flex-1 overflow-auto" style={TELEGRAM_CHAT_BG}>
                <div className="mx-auto max-w-[1120px] px-8 py-4 pb-8">
                  {groupedAllMessages.map((row, idx) => {
                    const msg: any = row.msg
                    return row.type === 'day'
                      ? <DaySeparator key={`all-d-${idx}`} label={row.label || ''} />
                      : (
                        <div key={`all-${msg.dialog_id}-${msg.id}`} className="space-y-1">
                          <div className={cn('px-14 text-[11px] text-muted-foreground', msg.out && 'text-right')}>
                            会话：<button
                              className="text-[#2385d7] hover:underline"
                            onClick={() => jumpToOriginal(msg.dialog_id, msg.id, msg)}
                            >
                              {msg.dname || msg.dialog?.name || msg.dialog_id}
                            </button>
                          </div>
                          <Bubble
                            m={msg}
                            dialog={msg.dialog}
                            selfName={data?.me?.name || name}
                            query={allQ}
                            active={picked?.id === msg.id && (picked as any)?.dialog_id === msg.dialog_id}
                            onSelect={() => setPicked(msg)}
                          />
                        </div>
                      )
                  })}
                  {!groupedAllMessages.length && (
                    <div className="grid min-h-[420px] place-items-center text-sm text-muted-foreground">
                      {fullLoading
                        ? <span className="inline-flex items-center gap-2"><Loader2 size={16} className="animate-spin" />正在加载全量消息…</span>
                        : allQ.trim() ? '时间线无匹配消息' : '当前账号没有可显示消息'}
                    </div>
                  )}
                </div>
              </div>
            </div>
          ) : treeView === 'global_search' ? (
            <div className="rounded-xl border border-border bg-white p-4 text-slate-950 dark:bg-background dark:text-foreground" style={TELEGRAM_PANEL_STYLE}>
              <div className="mb-3 flex items-center justify-between gap-3">
                <div>
                  <div className="text-xl font-semibold">全局搜索</div>
                  <div className="text-xs text-muted-foreground">跨当前账号已封存消息搜索正文、媒体文件名、SHA256 与 OCR 文本。</div>
                </div>
              </div>
              <div className="flex gap-2 mb-3">
                <div className="relative flex-1">
                  <Search size={14} className="absolute left-2.5 top-2.5 text-muted-foreground" />
                  <input
                    value={sq}
                    onChange={e => setSq(e.target.value)}
                    onKeyDown={e => e.key === 'Enter' && doSearch()}
                    placeholder={activeAcq ? '在当前封存批次内搜索消息关键词…' : '跨所有会话搜索消息关键词…'}
                    className="w-full rounded-md border border-border bg-background pl-8 pr-2 py-2 text-sm outline-none focus:border-accent/50"
                  />
                </div>
                <Button variant="outline" onClick={doBuildOcr} disabled={ocrBuilding}>
                  {ocrBuilding ? <Loader2 size={14} className="animate-spin" /> : <ImageIcon size={14} />}
                  生成OCR索引
                </Button>
                <Button onClick={doSearch} disabled={searching}>{searching ? <Loader2 size={14} className="animate-spin" /> : <Search size={14} />}搜索</Button>
              </div>
              {(ocrStatus || ocrError) && (
                <div className={cn(
                  'mb-3 rounded-md border px-3 py-2 text-xs',
                  ocrError ? 'border-red-200 bg-red-50 text-red-700' : 'border-emerald-200 bg-emerald-50 text-emerald-700',
                )}>
                  {ocrError || ocrStatus}
                </div>
              )}
              {hits ? (
                <div>
                  <div className="text-xs text-muted-foreground mb-2">命中 {hits.total} 条{hits.total > hits.hits.length ? `（显示前 ${hits.hits.length}）` : ''}</div>
                  <div className="space-y-1.5 max-h-[calc(100%-86px)] overflow-auto">
                    {hits.hits.map((h: any, i: number) => (
                      <button
                        key={i}
                        onClick={() => {
                          jumpToOriginal(h.dialog_id, h.id, h)
                        }}
                        className="w-full text-left rounded-md border border-border px-3 py-2 hover:border-accent/40 transition bg-background/60"
                      >
                        <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                          <span className="font-medium text-foreground">{h.dialog}</span>
                          <span>{localDateTime(h.date)} · {h.out ? '本机' : h.sender_id}</span>
                        </div>
                        {h.match_mode && h.match_mode !== 'exact' && (
                          <Badge variant="outline" className="mt-1 text-[10px]">
                            变体命中：{h.matched_query}
                          </Badge>
                        )}
                        <div className="text-sm mt-0.5">{h.text ? highlight(h.text, h.matched_query || sq) : <span className="text-muted-foreground">无正文</span>}</div>
                        {h.media_ocr_text && (
                          <div className="mt-1 rounded-md border border-amber-300/70 bg-amber-50 px-2 py-1 text-xs text-amber-950">
                            OCR：{highlight(h.media_ocr_text, h.matched_query || sq)}
                          </div>
                        )}
                      </button>
                    ))}
                    {hits.hits.length === 0 && <div className="text-sm text-muted-foreground py-4 text-center">无匹配</div>}
                  </div>
                </div>
              ) : (
                <div className="grid h-[260px] place-items-center text-sm text-muted-foreground">输入关键词后搜索。</div>
              )}
            </div>
          ) : treeView === 'sensitive_findings' ? (
            <div className="rounded-xl border border-border bg-white text-slate-950 dark:bg-background dark:text-foreground" style={TELEGRAM_PANEL_STYLE}>
              <div className="border-b border-border bg-gradient-to-r from-sky-50 via-white to-amber-50 px-4 py-4 dark:from-sky-950/30 dark:via-background dark:to-amber-950/20">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2 text-xl font-semibold"><ScanText size={20} className="text-accent" />敏感标识发现</div>
                    <div className="mt-1 text-xs text-muted-foreground">
                      只读扫描封存消息正文与本地 OCR，按账号、会话、消息和封存批次保留完整溯源。
                    </div>
                  </div>
                  <a
                    href={api.tgSensitiveFindingsExportUrl(name, {
                      kind: sensitiveKind,
                      q: sensitiveQ.trim(),
                      acquisition_id: activeAcq || '',
                    })}
                    download
                  >
                    <Button variant="outline"><Download size={14} />导出完整 JSON</Button>
                  </a>
                </div>
                <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50/80 px-3 py-2 text-xs leading-relaxed text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/20 dark:text-amber-200">
                  命中仅表示文本中出现通过确定性格式校验的候选标识，不等同于号码归属或身份认定；手机号无校验码，仍须结合消息上下文人工复核。
                </div>
              </div>

              <div className="space-y-4 p-4">
                <div className="flex flex-wrap items-center gap-2">
                  {([
                    ['all', '全部类型', ScanText],
                    ['id_card', '居民身份证', ShieldCheck],
                    ['mobile', '手机号', Phone],
                    ['bank_card', '银行卡号', CreditCard],
                  ] as const).map(([key, label, Icon]) => (
                    <button
                      key={key}
                      onClick={() => setSensitiveKind(key)}
                      className={cn(
                        'inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium transition',
                        sensitiveKind === key
                          ? 'border-sky-400 bg-sky-50 text-sky-700 shadow-sm dark:bg-sky-950/30 dark:text-sky-200'
                          : 'border-border bg-background text-muted-foreground hover:border-sky-300 hover:text-foreground',
                      )}
                    >
                      <Icon size={14} />{label}
                    </button>
                  ))}
                  <div className="relative min-w-[260px] flex-1">
                    <Search size={14} className="absolute left-2.5 top-2.5 text-muted-foreground" />
                    <input
                      value={sensitiveQ}
                      onChange={e => setSensitiveQ(e.target.value)}
                      placeholder="筛选号码、会话名、消息 ID、发送者或上下文"
                      className="w-full rounded-md border border-border bg-background py-2 pl-8 pr-3 text-sm outline-none focus:border-accent/50"
                    />
                  </div>
                </div>

                <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
                  {[
                    ['扫描消息', sensitiveResult?.summary?.messages_scanned || 0],
                    ['命中消息', sensitiveResult?.summary?.matched_messages || 0],
                    ['候选记录', sensitiveResult?.summary?.findings || 0],
                    ['唯一标识', sensitiveResult?.summary?.unique_values || 0],
                    ['OCR 来源', sensitiveResult?.summary?.by_source_field?.media_ocr_text || 0],
                  ].map(([label, value]) => (
                    <div key={String(label)} className="rounded-xl border border-border bg-gradient-to-br from-background to-sky-50/60 px-3 py-2 shadow-sm dark:to-sky-950/20">
                      <div className="text-[11px] text-muted-foreground">{label}</div>
                      <div className="mt-0.5 text-xl font-semibold tabular-nums">{value}</div>
                    </div>
                  ))}
                </div>

                {sensitiveError && (
                  <div className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">{sensitiveError}</div>
                )}

                <div className="overflow-hidden rounded-xl border border-border">
                  <div className="flex items-center justify-between border-b border-border bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
                    <span>
                      {activeAcq ? `封存批次 ${activeAcq}` : '全部封存批次'} · 共 {sensitiveResult?.total || 0} 条
                    </span>
                    {sensitiveLoading && <span className="inline-flex items-center gap-1"><Loader2 size={13} className="animate-spin" />扫描中</span>}
                  </div>
                  <div className="max-h-[calc(100vh-440px)] min-h-[300px] overflow-auto divide-y divide-border">
                    {(sensitiveResult?.findings || []).map((finding: any) => (
                      <div key={finding.finding_id} className="space-y-2 bg-background px-3 py-3 transition hover:bg-sky-50/40 dark:hover:bg-sky-950/10">
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <Badge variant="outline">{finding.type_label}</Badge>
                              <span className="break-all font-mono text-sm font-semibold text-sky-700 dark:text-sky-300">{finding.value}</span>
                              {Number(finding.occurrences_in_field || 1) > 1 && <Badge variant="outline">本字段出现 {finding.occurrences_in_field} 次</Badge>}
                            </div>
                            <div className="mt-1 text-[11px] text-muted-foreground">{finding.validation} · 来源字段 {finding.source_field === 'media_ocr_text' ? '图片 OCR' : '消息正文'}</div>
                          </div>
                          <Button
                            variant="outline"
                            className="h-8 px-2.5 text-xs"
                            onClick={() => jumpToOriginal(finding.dialog_id, finding.message_id, {
                              id: finding.message_id,
                              dialog_id: finding.dialog_id,
                              date: finding.message_date,
                              out: finding.direction === 'out',
                              sender_id: finding.sender_id,
                              text: finding.message_text,
                              media_ocr_text: finding.media_ocr_text,
                            })}
                          >
                            <MessagesSquare size={13} />定位消息
                          </Button>
                        </div>
                        <div className="grid gap-2 text-xs md:grid-cols-2 xl:grid-cols-4">
                          <div><span className="text-muted-foreground">会话：</span>{finding.dialog_name} <span className="font-mono text-muted-foreground">({finding.dialog_id})</span></div>
                          <div><span className="text-muted-foreground">消息 ID：</span><span className="font-mono">{finding.message_id}</span></div>
                          <div><span className="text-muted-foreground">发送者：</span><span className="font-mono">{finding.sender_id || '未取得'}</span> · {finding.direction === 'unknown' ? '方向未取得' : finding.direction === 'out' ? '本机发出' : '接收'}</div>
                          <div><span className="text-muted-foreground">时间：</span>{localDateTime(finding.message_date)}</div>
                        </div>
                        <pre className="max-h-28 overflow-auto whitespace-pre-wrap break-all rounded-lg border border-border bg-muted/20 px-3 py-2 text-xs leading-relaxed">{finding.source_field === 'media_ocr_text' ? finding.media_ocr_text : finding.message_text}</pre>
                        <div className="space-y-1 text-[10px] text-muted-foreground">
                          <div className="break-all">封存批次：{finding.source_acquisition_ids?.join('，') || '—'}</div>
                          <div className="break-all font-mono">发现记录 SHA256：{finding.finding_id}</div>
                        </div>
                      </div>
                    ))}
                    {!sensitiveLoading && !(sensitiveResult?.findings || []).length && (
                      <div className="grid min-h-[300px] place-items-center p-8 text-center text-sm text-muted-foreground">
                        当前筛选条件下没有通过校验的候选标识。
                      </div>
                    )}
                  </div>
                </div>

                {(sensitiveResult?.total || 0) > sensitivePageSize && (
                  <div className="flex items-center justify-end gap-2 text-xs">
                    <Button variant="outline" disabled={sensitivePage <= 1 || sensitiveLoading} onClick={() => setSensitivePage(page => Math.max(1, page - 1))}>上一页</Button>
                    <span className="text-muted-foreground">第 {sensitivePage} / {Math.max(1, Math.ceil((sensitiveResult?.total || 0) / sensitivePageSize))} 页</span>
                    <Button variant="outline" disabled={sensitivePage >= Math.ceil((sensitiveResult?.total || 0) / sensitivePageSize) || sensitiveLoading} onClick={() => setSensitivePage(page => page + 1)}>下一页</Button>
                  </div>
                )}
              </div>
            </div>
          ) : treeView === 'victim_matches' ? (
            <div className="rounded-xl border border-border bg-white p-4 text-slate-950 dark:bg-background dark:text-foreground" style={TELEGRAM_PANEL_STYLE}>
              <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2 text-xl font-semibold"><Target size={20} className="text-accent" />本案受害人命中</div>
                  <div className="text-xs text-muted-foreground">
                    案件 {data.account?.case_id || 'unassigned'} · 用被害人锚点定向比对当前账号或本案件全部账号。
                  </div>
                </div>
                <div className="flex rounded-lg border border-border bg-muted/30 p-1 text-xs">
                  <button
                    onClick={() => setVictimScope('account')}
                    className={cn('rounded-md px-2.5 py-1.5 transition', victimScope === 'account' ? 'bg-background text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground')}
                  >
                    当前账号
                  </button>
                  <button
                    onClick={() => setVictimScope('case')}
                    className={cn('rounded-md px-2.5 py-1.5 transition', victimScope === 'case' ? 'bg-background text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground')}
                  >
                    全案件账号
                  </button>
                </div>
              </div>

              <div className="grid gap-3 lg:grid-cols-[minmax(280px,380px)_minmax(0,1fr)]">
                <div className="space-y-3">
                  <div className="rounded-xl border border-border/80 bg-gradient-to-br from-white via-background to-muted/20 p-3 shadow-sm dark:from-background dark:via-background dark:to-muted/10">
                    <div className="mb-3 flex items-center justify-between gap-2">
                      <div>
                        <div className="text-sm font-semibold">被害人锚点</div>
                        <div className="text-[11px] text-muted-foreground">按类别填写，系统自动生成案件锚点表。</div>
                      </div>
                      <div className="w-28">
                        <input
                          value={victimForm.victim_id || 'V001'}
                          onChange={e => setVictimField('victim_id', e.target.value)}
                          placeholder="V001"
                          className="h-8 w-full rounded-md border border-border bg-background px-2 font-mono text-xs outline-none focus:border-accent/50"
                        />
                      </div>
                    </div>
                    <div className="mb-3 grid grid-cols-2 gap-1 rounded-lg border border-border bg-muted/30 p-1 text-xs sm:grid-cols-3 lg:grid-cols-2 xl:grid-cols-3">
                      {VICTIM_TABS.map(tab => {
                        const Icon = tab.icon
                        return (
                          <button
                            key={tab.key}
                            onClick={() => setVictimTab(tab.key)}
                            className={cn('flex items-center justify-center gap-1 rounded-md px-2 py-1.5 transition', victimTab === tab.key ? 'bg-background text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground')}
                          >
                            <Icon size={13} />
                            {tab.label}
                          </button>
                        )
                      })}
                    </div>
                    <div className="space-y-2">
                      {VICTIM_FIELDS[victimTab].map(field => (
                        <label key={field.key} className="block">
                          <div className="mb-1 flex items-center justify-between gap-2 text-xs">
                            <span className="font-medium">{field.label}</span>
                            <span className="text-[11px] text-muted-foreground">{field.type}</span>
                          </div>
                          <textarea
                            value={victimForm[field.key] || ''}
                            onChange={e => setVictimField(field.key, e.target.value)}
                            placeholder={`${field.placeholder}\n可填多条：一行一个；逗号、分号会作为内容保留`}
                            className="min-h-[68px] w-full resize-y rounded-md border border-border bg-background px-2 py-2 text-sm outline-none focus:border-accent/50"
                          />
                        </label>
                      ))}
                    </div>
                    <div className="mt-3 rounded-lg border border-border bg-background/70 p-2">
                      <div className="mb-1 text-[11px] font-medium text-muted-foreground">将保存的锚点预览</div>
                      <pre className="max-h-24 overflow-auto whitespace-pre-wrap break-all font-mono text-[11px] leading-relaxed text-muted-foreground">{victimFormToText(victimForm) || '尚未填写锚点'}</pre>
                    </div>
                    <div className="mt-3 flex flex-wrap gap-2">
                      <Button onClick={doVictimMatch} disabled={victimLoading || !victimFormToText(victimForm).trim()}>
                        {victimLoading ? <Loader2 size={14} className="animate-spin" /> : <Target size={14} />}
                        保存并比中
                      </Button>
                      <Button variant="outline" onClick={() => { setVictimForm({ victim_id: 'V001' }); setVictimMatches(null); setVictimError('') }}>
                        清空
                      </Button>
                    </div>
                    {victimError && <div className="mt-2 rounded-md border border-destructive/30 bg-destructive/10 px-2 py-1.5 text-xs text-destructive">{victimError}</div>}
                  </div>

                  <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-1">
                    <InfoTile icon={Hash} label="锚点数" value={victimMatches?.summary?.anchors ?? (victimFormToText(victimForm).trim() ? victimFormToText(victimForm).trim().split('\n').filter(Boolean).length : 0)} hint="案件级被害人线索锚点" tone="sky" />
                    <InfoTile icon={ShieldCheck} label="强命中" value={victimMatches?.summary?.strong || 0} hint="UID / username / 手机号 / 钱包 / SHA 等精确线索" tone="emerald" />
                    <InfoTile icon={Search} label="中弱命中" value={(victimMatches?.summary?.medium || 0) + (victimMatches?.summary?.weak || 0)} hint="金额、昵称、话术等需人工复核" tone="amber" />
                  </div>
                </div>

                <div className="min-w-0 overflow-hidden rounded-xl border border-border/80 bg-white shadow-sm dark:bg-background">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-muted/30 px-3 py-2">
                    <div className="text-sm font-semibold">命中表</div>
                    <div className="text-xs text-muted-foreground">
                      {victimMatches ? `命中 ${victimMatches.total || 0} 条` : '尚未比中'} · {activeAcq || '全部封存批次'}
                    </div>
                  </div>
                  {victimMatches ? (
                    <div className="max-h-[calc(100dvh-300px)] overflow-auto">
                      <table className="min-w-[1160px] w-full text-sm">
                        <thead className="sticky top-0 z-10 bg-gradient-to-r from-sky-50 via-background to-muted/60 text-xs text-muted-foreground backdrop-blur dark:from-sky-950/20 dark:via-background dark:to-muted/40">
                          <tr className="border-b border-border">
                            <th className="px-2 py-2 text-left font-medium">被害人</th>
                            <th className="px-2 py-2 text-left font-medium">锚点</th>
                            <th className="px-2 py-2 text-left font-medium">等级</th>
                            <th className="px-2 py-2 text-left font-medium">账号</th>
                            <th className="px-2 py-2 text-left font-medium">位置</th>
                            <th className="px-2 py-2 text-left font-medium">时间/发送人</th>
                            <th className="px-2 py-2 text-left font-medium">命中内容</th>
                            <th className="px-2 py-2 text-left font-medium">证据引用</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(victimMatches.hits || []).map((h: any, i: number) => (
                            <tr key={`${h.account}-${h.dialog_id}-${h.message_id}-${h.anchor_id}-${i}`} className="border-b border-border hover:bg-accent/5">
                              <td className="px-2 py-2 font-mono text-xs">{h.victim_id || '—'}</td>
                              <td className="px-2 py-2">
                                <div className="text-xs text-muted-foreground">{h.anchor_type}</div>
                                <div className="max-w-[180px] break-all font-mono text-xs text-foreground">{h.anchor_value}</div>
                              </td>
                              <td className="px-2 py-2">
                                <span className={cn('inline-flex rounded-full border px-2 py-0.5 text-[11px] font-medium', matchLevelClass(h.match_level))}>{matchLevelLabel(h.match_level)}</span>
                              </td>
                              <td className="px-2 py-2 text-xs">{h.account || '—'}</td>
                              <td className="px-2 py-2">
                                <div className="text-xs font-medium">{h.dialog_name || h.kind || '—'}</div>
                                <div className="font-mono text-[11px] text-muted-foreground">{h.dialog_id || h.matched_field || '—'}</div>
                              </td>
                              <td className="px-2 py-2 text-xs text-muted-foreground">
                                <div>{localDateTime(h.date) || '—'}</div>
                                <div className="font-mono">{h.out ? '本机' : (h.sender_id || '—')}</div>
                              </td>
                              <td className="max-w-[280px] px-2 py-2 text-xs">
                                <div className="line-clamp-3 break-words">{highlight(h.snippet || '', h.matched_value || h.anchor_value || '')}</div>
                              </td>
                              <td className="px-2 py-2">
                                {h.dialog_id && h.message_id ? (
                                  <button
                                    onClick={() => {
                                      jumpToOriginal(Number(h.dialog_id), Number(h.message_id), h)
                                    }}
                                    className="text-xs text-[#2385d7] hover:underline"
                                  >
                                    {h.evidence_ref}
                                  </button>
                                ) : (
                                  <span className="font-mono text-[11px] text-muted-foreground">{h.evidence_ref || '—'}</span>
                                )}
                              </td>
                            </tr>
                          ))}
                          {!(victimMatches.hits || []).length && (
                            <tr><td colSpan={8} className="px-3 py-8 text-center text-sm text-muted-foreground">当前锚点无命中。</td></tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <div className="grid min-h-[360px] place-items-center p-6 text-center text-sm text-muted-foreground">
                      录入平湖本案被害人锚点后执行比中。命中结果会保留账号、会话、消息、字段和证据引用。
                    </div>
                  )}
                </div>
              </div>
            </div>
          ) : (
            <TreeDetailPanel
              mode={treeView}
              data={data}
              latest={latest}
              allMedia={allMedia}
              name={name}
              dialogs={visibleDialogs}
              memberGroupId={selectedMemberGroupId}
              memberGroupName={selectedMemberGroup?.name}
              activeAcquisition={activeAcq}
              onOpenDialog={(id) => { setJumpContext(null); setJumpError(''); setSel(id); setTreeView('dialog') }}
            />
          )}

          {!fullscreen && evidenceOpen && treeView === 'dialog' && <div className="space-y-3 xl:col-span-2 2xl:col-span-1">
            <EntityEvidenceCard detail={activeDialog?.entity_detail} title={activeDialog ? `${activeDialog.name} · 完整资料` : '会话完整资料'} />
            <Card>
              <CardContent className="py-3 space-y-2">
                <div className="flex items-center gap-2 text-sm font-medium"><Flame size={15} className="text-accent" />会话摘要</div>
                <div className="text-xs text-muted-foreground">当前会话: {cur?.name || '—'}</div>
                <div className="text-xs text-muted-foreground">当前过滤: {activeAcq || '全部批次'}</div>
                <div className="text-xs text-muted-foreground">消息数量: {cur?.count || 0}</div>
                <div className="text-xs text-muted-foreground">媒体文件: {cur?.media || 0}</div>
                <div className="text-xs text-muted-foreground">来源批次: {cur?.sources?.length || 0}</div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="py-3 space-y-2">
                <div className="flex items-center gap-2 text-sm font-medium"><Database size={15} className="text-accent" />最后封存</div>
                <div className="text-xs text-muted-foreground break-all">{latest?.acquisition_id || '—'}</div>
                <div className="text-xs text-muted-foreground">{localDateTime(latest?.created_at) || '—'}</div>
                <div className="flex flex-wrap gap-2 pt-1">
                  {latest?.view_html && <a href={api.tgDumpFileUrl(name, latest.acquisition_id, 'html')} target="_blank" rel="noreferrer"><Button variant="outline" className="text-xs">HTML</Button></a>}
                  {latest?.result && <a href={api.tgDumpFileUrl(name, latest.acquisition_id, 'json')} target="_blank" rel="noreferrer"><Button variant="outline" className="text-xs">JSON</Button></a>}
                  {latest?.acquisition_id && <a href={api.tgAcquisitionExportUrl(name, latest.acquisition_id)} target="_blank" rel="noreferrer"><Button variant="outline" className="text-xs">ZIP</Button></a>}
                </div>
              </CardContent>
            </Card>
            <MessageEvidence msg={picked} account={name} />
          </div>}
          {!fullscreen && evidenceOpen && treeView === 'all_messages' && <div className="space-y-3 xl:col-span-2 2xl:col-span-1">
            <MessageEvidence msg={picked} account={name} />
            <Card>
              <CardContent className="py-3 space-y-2 text-xs text-muted-foreground">
                <div className="flex items-center gap-2 text-sm font-medium text-foreground"><ShieldCheck size={15} className="text-accent" />时间线展示说明</div>
                <div>该视图按当前账号和批次过滤结果合并展示，不改变原始 acquisition 文件。</div>
                <div>点击“会话名”可回到单会话定位。</div>
              </CardContent>
            </Card>
          </div>}
        </div>
      )}

      {tab === 'all' && (
        <div className={cn(
          'grid gap-4',
          evidenceOpen
            ? '2xl:grid-cols-[minmax(0,1fr)_300px]'
            : 'grid-cols-1',
        )}>
          <div className={messagePanelClass} style={messagePanelStyle}>
            <div className="min-h-[60px] px-4 py-2 border-b border-border flex flex-wrap items-center justify-between gap-3 bg-white dark:bg-background">
              <div className="min-w-0">
                <div className="text-xl font-semibold truncate">时间线展示</div>
                <div className="text-xs text-muted-foreground">
                  {allQ.trim() ? `命中 ${allMessages.length} / ` : ''}{viewStats.messages} 条消息 · {activeAcq || '全部批次'} · 按时间线合并展示
                </div>
              </div>
              <div className="flex min-w-0 flex-wrap items-center justify-end gap-2 text-xs text-muted-foreground">
                <div className="relative w-64 max-w-[44vw]">
                  <Search size={13} className="absolute left-2 top-2 text-muted-foreground" />
                  <input
                    value={allQ}
                    onChange={e => setAllQ(e.target.value)}
                    placeholder="搜索时间线 / OCR / 会话名"
                    className="h-8 w-full rounded-md border border-border bg-background pl-7 pr-7 text-xs outline-none focus:border-accent/50"
                  />
                  {allQ && (
                    <button
                      onClick={() => setAllQ('')}
                      className="absolute right-2 top-1.5 text-muted-foreground hover:text-foreground"
                      title="清空时间线搜索"
                    >
                      ×
                    </button>
                  )}
                </div>
                <Button variant="outline" className="h-7 px-2 text-xs" onClick={() => setEvidenceOpen(v => !v)}>
                  {evidenceOpen ? <PanelRightClose size={13} /> : <PanelRightOpen size={13} />}
                  证据栏
                </Button>
                <Button variant="outline" className="h-7 px-2 text-xs" onClick={() => setFullscreen(v => !v)}>
                  {fullscreen ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
                  {fullscreen ? '退出全屏' : '全屏'}
                </Button>
              </div>
            </div>
            <div className="flex-1 overflow-auto" style={TELEGRAM_CHAT_BG}>
              <div className="mx-auto max-w-[1120px] px-8 py-4 pb-8">
                {groupedAllMessages.map((row, idx) => {
                  const msg: any = row.msg
                  return row.type === 'day'
                    ? <DaySeparator key={`all-d-${idx}`} label={row.label || ''} />
                    : (
                      <div key={`all-${msg.dialog_id}-${msg.id}`} className="space-y-1">
                        <div className={cn('px-14 text-[11px] text-muted-foreground', msg.out && 'text-right')}>
                          会话：<button
                            className="text-[#2385d7] hover:underline"
                            onClick={() => { setTab('chats'); jumpToOriginal(msg.dialog_id, msg.id, msg) }}
                          >
                            {msg.dname || msg.dialog?.name || msg.dialog_id}
                          </button>
                        </div>
                        <Bubble
                          m={msg}
                          dialog={msg.dialog}
                          selfName={data?.me?.name || name}
                          query={allQ}
                          active={picked?.id === msg.id && (picked as any)?.dialog_id === msg.dialog_id}
                          onSelect={() => setPicked(msg)}
                        />
                      </div>
                    )
                })}
                {!groupedAllMessages.length && (
                  <div className="grid min-h-[420px] place-items-center text-sm text-muted-foreground">
                    {fullLoading
                      ? <span className="inline-flex items-center gap-2"><Loader2 size={16} className="animate-spin" />正在加载全量消息…</span>
                      : allQ.trim() ? '时间线无匹配消息' : '当前账号没有可显示消息'}
                  </div>
                )}
              </div>
            </div>
          </div>
          {!fullscreen && evidenceOpen && <div className="space-y-3">
            <MessageEvidence msg={picked} account={name} />
            <Card>
              <CardContent className="py-3 space-y-2 text-xs text-muted-foreground">
                <div className="flex items-center gap-2 text-sm font-medium text-foreground"><ShieldCheck size={15} className="text-accent" />时间线展示说明</div>
                <div>该视图按当前账号和批次过滤结果合并展示，不改变原始 acquisition 文件。</div>
                <div>点击“会话名”可跳回单会话定位。</div>
              </CardContent>
            </Card>
          </div>}
        </div>
      )}

      {tab === 'profile' && (
        <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_360px]">
          <Card>
            <CardContent className="py-4 space-y-3">
              <div className="flex items-center gap-2 text-sm font-medium"><FileText size={15} className="text-accent" />账号资料卡</div>
              <div className="grid gap-3 md:grid-cols-2">
                <div className="rounded-lg border border-border bg-background/70 p-3">
                  <div className="text-xs text-muted-foreground">账号别名</div>
                  <div className="mt-1 font-medium break-all">{data.account?.display_name || data.account?.name || name || '—'}</div>
                </div>
                <div className="rounded-lg border border-border bg-background/70 p-3">
                  <div className="text-xs text-muted-foreground">显示名称</div>
                  <div className="mt-1 font-medium break-all">{tgDisplayName(data.me)}</div>
                </div>
                <div className="rounded-lg border border-border bg-background/70 p-3">
                  <div className="text-xs text-muted-foreground">Telegram UID</div>
                  <div className="mt-1 font-mono text-sm break-all">{data.me?.id || '—'}</div>
                </div>
                <div className="rounded-lg border border-border bg-background/70 p-3">
                  <div className="text-xs text-muted-foreground">用户名（@username）</div>
                  <div className="mt-1 font-medium break-all">{tgUsernameLabel(data.me?.username)}</div>
                </div>
                <div className="rounded-lg border border-border bg-background/70 p-3">
                  <div className="text-xs text-muted-foreground">手机号</div>
                  <div className="mt-1 font-mono text-sm break-all">{data.me?.phone || '—'}</div>
                </div>
                <div className="rounded-lg border border-border bg-background/70 p-3 md:col-span-2">
                  <div className="text-xs text-muted-foreground">账号空间</div>
                  <div className="mt-1 font-mono text-xs break-all">{data.account?.account_id || '—'}</div>
                </div>
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="py-4 space-y-3">
              <div className="flex items-center gap-2 text-sm font-medium"><Database size={15} className="text-accent" />登录 Sessions</div>
              <div className="space-y-2">
                {(data.sessions || []).map((s: any, i: number) => (
                  <div key={i} className="rounded-lg border border-border bg-background/70 px-3 py-2 text-sm">
                    <div className="font-medium">{[s.app_name, s.device_model, s.platform].filter(Boolean).join(' · ') || s.hash || '—'} {s.current ? <Badge className="ml-1 text-[10px]">当前</Badge> : null}</div>
                    <div className="mt-1 text-xs text-muted-foreground">{s.ip || '—'} · {s.country || ''} {s.region || ''}</div>
                    <div className="text-xs text-muted-foreground">active {localDateTime(s.date_active) || '—'}</div>
                  </div>
                ))}
                {!data.sessions?.length && <div className="text-sm text-muted-foreground py-4 text-center">当前封存未包含 Sessions 数据；使用新版采集重新提取后可显示。</div>}
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {tab === 'search' && (
        <div>
          <div className="flex gap-2 mb-3">
            <div className="relative flex-1">
              <Search size={14} className="absolute left-2.5 top-2.5 text-muted-foreground" />
              <input
                value={sq}
                onChange={e => setSq(e.target.value)}
                onKeyDown={e => e.key === 'Enter' && doSearch()}
                placeholder={activeAcq ? '在当前封存批次内搜索消息关键词…' : '跨所有会话搜索消息关键词…'}
                className="w-full rounded-md border border-border bg-background pl-8 pr-2 py-2 text-sm outline-none focus:border-accent/50"
              />
            </div>
            <Button variant="outline" onClick={doBuildOcr} disabled={ocrBuilding}>
              {ocrBuilding ? <Loader2 size={14} className="animate-spin" /> : <ImageIcon size={14} />}
              生成OCR索引
            </Button>
            <Button onClick={doSearch} disabled={searching}>{searching ? <Loader2 size={14} className="animate-spin" /> : <Search size={14} />}搜索</Button>
          </div>
          {(ocrStatus || ocrError) && (
            <div className={cn(
              'mb-3 rounded-md border px-3 py-2 text-xs',
              ocrError ? 'border-red-200 bg-red-50 text-red-700' : 'border-emerald-200 bg-emerald-50 text-emerald-700',
            )}>
              {ocrError || ocrStatus}
            </div>
          )}
          {hits && (
            <div>
              <div className="text-xs text-muted-foreground mb-2">命中 {hits.total} 条{hits.total > hits.hits.length ? `（显示前 ${hits.hits.length}）` : ''}</div>
              <div className="space-y-1.5 max-h-[60vh] overflow-auto">
                {hits.hits.map((h: any, i: number) => (
                  <button
                    key={i}
                    onClick={() => {
                      setTab('chats')
                      jumpToOriginal(h.dialog_id, h.id, h)
                    }}
                    className="w-full text-left rounded-md border border-border px-3 py-2 hover:border-accent/40 transition bg-background/60"
                  >
                    <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                      <span className="font-medium text-foreground">{h.dialog}</span>
                      <span>{localDateTime(h.date)} · {h.out ? '本机' : h.sender_id}</span>
                    </div>
                    {h.match_mode && h.match_mode !== 'exact' && (
                      <Badge variant="outline" className="mt-1 text-[10px]">
                        变体命中：{h.matched_query}
                      </Badge>
                    )}
                    <div className="text-sm mt-0.5">{h.text ? highlight(h.text, h.matched_query || sq) : <span className="text-muted-foreground">无正文</span>}</div>
                    {h.media_ocr_text && (
                      <div className="mt-1 rounded-md border border-amber-300/70 bg-amber-50 px-2 py-1 text-xs text-amber-950">
                        OCR：{highlight(h.media_ocr_text, h.matched_query || sq)}
                      </div>
                    )}
                  </button>
                ))}
                {hits.hits.length === 0 && <div className="text-sm text-muted-foreground py-4 text-center">无匹配</div>}
              </div>
            </div>
          )}
        </div>
      )}

      {tab === 'contacts' && (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
            <Stat icon={Users} label="TG联系人" value={data?.stats?.telegram_contacts || data.contacts?.length || 0} />
            <Stat icon={Phone} label="同步手机联系人" value={data?.stats?.saved_contacts || data.saved_contacts?.length || 0} />
            <Stat icon={Flame} label="常用联系人" value={data?.stats?.frequent_contacts || data.frequent_contacts?.length || 0} />
            <Stat icon={Database} label="登录Sessions" value={data?.stats?.sessions || data.sessions?.length || 0} />
          </div>
          <div className="rounded-xl border border-border overflow-hidden">
            <div className="bg-muted/35 px-3 py-2 text-xs font-medium">同步手机通讯录联系人</div>
            <table className="w-full text-sm">
              <thead className="bg-muted/50 text-xs text-muted-foreground">
                <tr>
                  <th className="text-left font-medium px-3 py-2">姓名</th>
                  <th className="text-left font-medium px-3 py-2">手机号</th>
                  <th className="text-left font-medium px-3 py-2">保存时间</th>
                </tr>
              </thead>
              <tbody>
                {(data.saved_contacts || []).map((c: any, i: number) => (
                  <tr key={i} className="border-t border-border hover:bg-muted/30">
                    <td className="px-3 py-2 font-medium flex items-center gap-1.5"><User size={12} className="opacity-50" />{c.name || [c.first_name, c.last_name].filter(Boolean).join(' ') || '—'}</td>
                    <td className="px-3 py-2 font-mono text-xs">{c.phone || '—'}</td>
                    <td className="px-3 py-2 text-xs text-muted-foreground">{localDateTime(c.date) || '—'}</td>
                  </tr>
                ))}
                {!data.saved_contacts?.length && <tr><td colSpan={3} className="px-3 py-4 text-center text-muted-foreground">未提取到同步手机通讯录联系人</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="rounded-xl border border-border overflow-hidden">
            <div className="bg-muted/35 px-3 py-2 text-xs font-medium">Telegram 用户联系人</div>
            <table className="w-full text-sm">
              <thead className="bg-muted/50 text-xs text-muted-foreground">
                <tr>
                  <th className="text-left font-medium px-3 py-2">昵称</th>
                  <th className="text-left font-medium px-3 py-2">用户名</th>
                  <th className="text-left font-medium px-3 py-2">手机号</th>
                  <th className="text-left font-medium px-3 py-2">UID</th>
                  <th className="text-left font-medium px-3 py-2">标记</th>
                </tr>
              </thead>
              <tbody>
                {(data.contacts || []).map((c: any, i: number) => (
                  <tr key={i} className="border-t border-border hover:bg-muted/30">
                    <td className="px-3 py-2 font-medium flex items-center gap-1.5"><User size={12} className="opacity-50" />{c.name || '—'}</td>
                    <td className="px-3 py-2 text-muted-foreground">{c.username ? '@' + c.username : '—'}</td>
                    <td className="px-3 py-2 font-mono text-xs flex items-center gap-1">{c.phone ? <><Phone size={11} className="opacity-50" />{c.phone}</> : '—'}</td>
                    <td className="px-3 py-2 font-mono text-xs">{c.id}</td>
                    <td className="px-3 py-2 text-xs text-muted-foreground">{[c.mutual ? 'mutual' : '', c.bot ? 'bot' : '', c.verified ? 'verified' : '', c.restricted ? 'restricted' : '', c.deleted ? 'deleted' : ''].filter(Boolean).join(' / ') || '—'}</td>
                  </tr>
                ))}
                {!data.contacts?.length && <tr><td colSpan={5} className="px-3 py-4 text-center text-muted-foreground">无 Telegram 用户联系人</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
            <div className="rounded-xl border border-border overflow-hidden">
              <div className="bg-muted/35 px-3 py-2 text-xs font-medium">常用联系人 / Frequent contacts</div>
              <div className="divide-y divide-border">
                {(data.frequent_contacts || []).slice(0, 100).map((c: any, i: number) => (
                  <div key={i} className="px-3 py-2 text-sm">
                    <div className="font-medium">{c.title || c.name || c.username || c.id || '—'}</div>
                    <div className="text-xs text-muted-foreground">{c.category || '—'} · {c.kind || '—'} · rating {Number(c.rating || 0).toFixed(2)}</div>
                  </div>
                ))}
                {!data.frequent_contacts?.length && <div className="px-3 py-4 text-center text-sm text-muted-foreground">无常用联系人数据</div>}
              </div>
            </div>
            <div className="rounded-xl border border-border overflow-hidden">
              <div className="bg-muted/35 px-3 py-2 text-xs font-medium">登录 Sessions</div>
              <div className="divide-y divide-border">
                {(data.sessions || []).map((s: any, i: number) => (
                  <div key={i} className="px-3 py-2 text-sm">
                    <div className="font-medium">{[s.app_name, s.device_model, s.platform].filter(Boolean).join(' · ') || s.hash || '—'} {s.current ? <Badge className="ml-1 text-[10px]">当前</Badge> : null}</div>
                    <div className="text-xs text-muted-foreground">{s.ip || '—'} · {s.country || ''} {s.region || ''} · active {localDateTime(s.date_active) || '—'}</div>
                  </div>
                ))}
                {!data.sessions?.length && <div className="px-3 py-4 text-center text-sm text-muted-foreground">无 Sessions 数据</div>}
              </div>
            </div>
          </div>
        </div>
      )}

      {tab === 'media' && (
        <div>
          <div className="text-xs text-muted-foreground mb-2">
            {fullLoading ? '正在加载媒体索引…' : `共 ${allMedia.length} 个媒体文件`}
          </div>
          <div className="grid grid-cols-3 gap-2 md:grid-cols-4 xl:grid-cols-6">
            {allMedia.map((m, i) => (
              <a
                key={i}
                href={api.tgMediaUrl(m.media_file!)}
                target="_blank"
                rel="noreferrer"
                title={`${m.dname} · ${localDateTime(m.date)}`}
                className="aspect-square rounded-lg border border-border overflow-hidden bg-muted grid place-items-center hover:border-accent/40"
              >
                {IMG.test(m.media_file!)
                  ? <img src={api.tgMediaUrl(m.media_file!)} className="w-full h-full object-cover" />
                  : <div className="text-[10px] text-muted-foreground p-1 text-center break-all"><Paperclip size={16} className="mx-auto mb-1" />{m.media_file!.split('/').pop()?.slice(-14)}</div>
                }
              </a>
            ))}
            {!allMedia.length && (
              <div className="col-span-6 text-sm text-muted-foreground py-4 text-center">
                {fullLoading ? <span className="inline-flex items-center gap-2"><Loader2 size={16} className="animate-spin" />正在加载媒体文件列表…</span> : '无媒体文件'}
              </div>
            )}
          </div>
        </div>
      )}
        </div>
      </div>
    </div>
  )
}
