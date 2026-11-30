import React from 'react'
import { cn } from '@/lib/utils'

type HeaderVariant = 'default' | 'tinted' | 'plain'
type PaddingScale = 'sm' | 'md' | 'lg'

const headerVariantStyles: Record<HeaderVariant, string> = {
  // Transparent: the section is already bg-card, so the header band looks the
  // same and is not a second card inside the first (task 31.3, R21.5).
  default: 'bg-transparent',
  tinted: 'bg-muted/40',
  plain: 'bg-transparent'
}

// Below `sm` the side padding is 16 px for every scale (fixall F2.4, finding
// W2-R1-6): as rems it doubled with a 200% text setting, and `md` and `lg` (24 and
// 32 px) left a phone's primary actions too little width to wrap their labels.
const paddingScale: Record<PaddingScale, string> = {
  sm: 'px-[16px] py-4 sm:px-5 sm:py-5',
  md: 'px-[16px] py-6 sm:px-6',
  lg: 'px-[16px] py-8 sm:px-8'
}

export interface SectionCardProps extends Omit<React.HTMLAttributes<HTMLElement>, 'title'> {
  title?: React.ReactNode
  description?: React.ReactNode
  icon?: React.ReactNode
  actions?: React.ReactNode
  children?: React.ReactNode
  footer?: React.ReactNode
  contentClassName?: string
  headerClassName?: string
  padding?: PaddingScale
  headerVariant?: HeaderVariant
  stickyHeader?: boolean
}

export function SectionCard({
  title,
  description,
  icon,
  actions,
  children,
  footer,
  className,
  contentClassName,
  headerClassName,
  padding = 'md',
  headerVariant = 'default',
  stickyHeader = false,
  ...props
}: SectionCardProps) {
  const hasHeader = Boolean(title || description || icon || actions)

  return (
    <section
      className={cn('interactive-surface motion-card min-w-0 overflow-hidden rounded-lg border border-border/45 bg-card shadow-sm', className)}
      {...props}
    >
      {hasHeader && (
        <div
          className={cn(
            // A tinted header is set apart by its tint; a rule as well would make it
            // a card inside the section (task 31.3, R21.5).
            'flex min-w-0 flex-col gap-3 px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-5',
            headerVariant !== 'tinted' && 'border-b border-border/45',
            headerVariantStyles[headerVariant],
            stickyHeader && 'sticky top-[4.25rem] z-10 bg-card/95',
            headerClassName
          )}
        >
          <div className="flex min-w-0 flex-1 items-start gap-3">
            {icon && (
              <div className="mt-1 flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
                {icon}
              </div>
            )}
            <div className="min-w-0 space-y-1">
              {title && <h2 className="break-words text-lg font-semibold text-foreground">{title}</h2>}
              {description && <p className="max-w-prose break-words text-base sm:text-sm text-foreground">{description}</p>}
            </div>
          </div>
          {actions && <div className="mt-2 flex min-w-0 flex-wrap gap-2 sm:mt-0 sm:justify-end">{actions}</div>}
        </div>
      )}

      <div className={cn('space-y-4', paddingScale[padding], contentClassName)}>{children}</div>

      {footer && (
        <div className={cn('border-t border-border/60', paddingScale[padding])}>{footer}</div>
      )}
    </section>
  )
}
