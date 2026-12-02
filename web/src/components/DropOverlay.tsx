/** 拖入文件时的全区域覆盖提示。 */
export function DropOverlay({ active }: { active: boolean }) {
  if (!active) return null
  return (
    <div
      role="presentation"
      data-testid="drop-overlay"
      className="pointer-events-none absolute inset-0 z-40 grid place-items-center border-2 border-dashed border-primary bg-background/80"
    >
      <div className="rounded-xl border border-border bg-card px-6 py-4 text-sm shadow-lg">
        松手导入文件
      </div>
    </div>
  )
}
