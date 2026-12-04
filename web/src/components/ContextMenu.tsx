/** 通用右键菜单：键盘可达（方向键/Enter/Esc），关闭后焦点回到触发元素。 */
import { Fragment, useEffect, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { cn } from '@/lib/utils'

export interface ContextMenuItem {
  id: string
  label: string
  icon?: ReactNode
  danger?: boolean
  disabled?: boolean
  group?: string
  checked?: boolean
  onSelect: () => void
}

export function ContextMenu({
  open,
  x,
  y,
  items,
  onClose,
  ariaLabel = '上下文菜单',
  placeAbove = false,
  wrapLabels = false,
  className,
}: {
  open: boolean
  x: number
  y: number
  items: ContextMenuItem[]
  onClose: () => void
  ariaLabel?: string
  placeAbove?: boolean
  wrapLabels?: boolean
  className?: string
}) {
  const menuRef = useRef<HTMLDivElement>(null)
  const restoreRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    if (!open) return
    restoreRef.current = document.activeElement as HTMLElement | null
    const focusFirst = () => {
      menuRef.current?.querySelector<HTMLElement>('[role="menuitem"]:not(:disabled)')?.focus()
    }
    focusFirst()
    const onPointerDown = (event: PointerEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) onClose()
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
      }
    }
    window.addEventListener('pointerdown', onPointerDown, true)
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('pointerdown', onPointerDown, true)
      window.removeEventListener('keydown', onKey)
      restoreRef.current?.focus?.()
    }
  }, [open, onClose])

  if (!open) return null

  function moveFocus(step: number): void {
    const buttons = Array.from(
      menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)') ?? [],
    )
    if (buttons.length === 0) return
    const current = buttons.indexOf(document.activeElement as HTMLButtonElement)
    const next = (current + step + buttons.length) % buttons.length
    buttons[next].focus()
  }

  return createPortal(
    <div
      ref={menuRef}
      role="menu"
      aria-label={ariaLabel}
      style={{ left: x, top: y, transform: placeAbove ? 'translateY(-100%)' : undefined }}
      onKeyDown={(event) => {
        if (event.key === 'ArrowDown') {
          event.preventDefault()
          moveFocus(1)
        } else if (event.key === 'ArrowUp') {
          event.preventDefault()
          moveFocus(-1)
        }
      }}
      className={cn(
        'fixed z-[70] max-h-[60vh] min-w-40 overflow-y-auto rounded-md border border-border bg-card p-1 text-sm shadow-lg',
        className,
      )}
    >
      {items.map((item, index) => (
        <Fragment key={item.id}>
          {item.group && item.group !== items[index - 1]?.group && (
            <div
              role="presentation"
              className="px-2 pb-1 pt-2 text-[11px] uppercase tracking-wide text-muted-foreground"
            >
              {item.group}
            </div>
          )}
          <button
            type="button"
            role="menuitem"
            title={item.label}
            disabled={item.disabled}
            data-danger={item.danger ? 'true' : undefined}
            aria-current={item.checked ? 'true' : undefined}
            onClick={() => {
              item.onSelect()
              onClose()
            }}
            className={cn(
              'flex w-full items-center gap-2 rounded-[4px] px-2 py-1.5 text-left text-[13px] outline-none',
              'focus:bg-accent focus:text-accent-foreground hover:bg-accent hover:text-accent-foreground',
              item.danger ? 'text-destructive' : 'text-foreground',
              'disabled:cursor-not-allowed disabled:opacity-50',
            )}
          >
            {item.icon}
            <span className={cn(wrapLabels ? 'whitespace-normal break-words' : 'truncate')}>
              {item.label}
            </span>
            {item.checked && <span className="ml-auto text-xs">✓</span>}
          </button>
        </Fragment>
      ))}
    </div>,
    document.body,
  )
}
