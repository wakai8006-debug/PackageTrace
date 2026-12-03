import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'
export function cn(...inputs: ClassValue[]) { return twMerge(clsx(inputs)) }
export function shortSha(s?: string) { return (s || '').slice(0, 12) }
export function fmtTime(s?: string) {
  if (!s) return '—'
  try { return new Date(s).toLocaleString('zh-CN', { hour12: false }) } catch { return s }
}
