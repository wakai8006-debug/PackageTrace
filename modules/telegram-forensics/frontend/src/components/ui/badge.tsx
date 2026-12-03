import { cn } from '@/lib/utils'
import { HTMLAttributes } from 'react'
const variants: Record<string, string> = {
  default: 'bg-muted text-muted-foreground',
  danger: 'bg-danger/15 text-danger border-danger/30',
  ok: 'bg-ok/15 text-ok border-ok/30',
  warn: 'bg-warn/15 text-warn border-warn/30',
  accent: 'bg-accent/15 text-accent border-accent/30',
}
export function Badge({ className, variant = 'default', ...p }: HTMLAttributes<HTMLSpanElement> & { variant?: string }) {
  return <span className={cn('inline-flex items-center gap-1 rounded-md border border-transparent px-2 py-0.5 text-xs font-medium', variants[variant], className)} {...p} />
}
