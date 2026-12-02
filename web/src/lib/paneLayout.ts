/** 三栏宽度计算与持久化：纯函数，方便单测与跨组件复用。 */

export type PaneId = 'projects' | 'spine' | 'inspector'

export interface PaneBounds {
  min: number
  max: number
  default: number
}

/** 每栏的上下限与默认宽度（像素）。 */
export const PANE_BOUNDS: Record<PaneId, PaneBounds> = {
  projects: { min: 180, max: 420, default: 272 },
  spine: { min: 96, max: 240, default: 176 },
  inspector: { min: 260, max: 560, default: 340 },
}

const STORAGE_KEY = 'cellspatio-pane-widths'

export type PaneWidths = Record<PaneId, number>

export function defaultPaneWidths(): PaneWidths {
  return {
    projects: PANE_BOUNDS.projects.default,
    spine: PANE_BOUNDS.spine.default,
    inspector: PANE_BOUNDS.inspector.default,
  }
}

/** 夹取到该栏的最小/最大宽度；非法数字回到默认值。 */
export function clampPaneWidth(id: PaneId, width: number): number {
  if (!Number.isFinite(width)) return PANE_BOUNDS[id].default
  const { min, max } = PANE_BOUNDS[id]
  return Math.min(max, Math.max(min, Math.round(width)))
}

function defaultStorage(): Storage | null {
  try {
    return typeof window === 'undefined' ? null : window.localStorage
  } catch {
    return null
  }
}

/** 读取持久化宽度；缺失或损坏时逐栏回退默认值。 */
export function loadPaneWidths(store: Storage | null = defaultStorage()): PaneWidths {
  const widths = defaultPaneWidths()
  if (!store) return widths
  try {
    const raw = store.getItem(STORAGE_KEY)
    if (!raw) return widths
    const parsed = JSON.parse(raw) as Partial<Record<PaneId, unknown>>
    for (const id of Object.keys(widths) as PaneId[]) {
      const value = parsed[id]
      if (typeof value === 'number') widths[id] = clampPaneWidth(id, value)
    }
  } catch {
    // 损坏的存储不应阻断工作台。
  }
  return widths
}

/** 保存宽度；存储不可用时静默跳过。 */
export function savePaneWidths(widths: PaneWidths, store: Storage | null = defaultStorage()): void {
  if (!store) return
  try {
    store.setItem(STORAGE_KEY, JSON.stringify(widths))
  } catch {
    // 配额或隐私模式失败时不影响当前会话。
  }
}
