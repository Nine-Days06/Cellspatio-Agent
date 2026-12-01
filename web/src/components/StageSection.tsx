import type { ReactNode } from 'react'

/** 四类分析审阅面板共用的紧凑外壳：标题、参数/产物区、操作区顺序一致。 */
export function StageSection({
  label,
  title,
  children,
}: {
  label: string
  title: string
  children: ReactNode
}) {
  return (
    <section aria-label={label} className="analysis-stage space-y-3 rounded-lg border border-border bg-card/40 p-3">
      <header className="border-b border-border pb-2">
        <h3 className="text-sm font-medium">{title}</h3>
      </header>
      {children}
    </section>
  )
}
