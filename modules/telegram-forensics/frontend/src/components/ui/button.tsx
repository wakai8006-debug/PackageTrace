import { cn } from '@/lib/utils'
import { ButtonHTMLAttributes } from 'react'
const v: Record<string, string> = {
  default: 'bg-accent text-accent-foreground hover:opacity-90',
  outline: 'border border-border bg-transparent hover:bg-muted',
  ghost: 'hover:bg-muted',
}
const sizes = { default: '', sm: 'px-2.5 py-1.5 text-xs', lg: 'px-5 py-3', icon: 'h-9 w-9 p-0' }
export function Button({ className, variant = 'default', size = 'default', ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: string; size?: keyof typeof sizes }) {
  return <button className={cn('inline-flex items-center justify-center gap-2 rounded-md px-3.5 py-2 text-sm font-medium transition disabled:opacity-50', v[variant], sizes[size], className)} {...p} />
}
