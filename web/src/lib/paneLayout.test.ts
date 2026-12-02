import { describe, expect, it } from 'vitest'
import {
  PANE_BOUNDS,
  clampPaneWidth,
  defaultPaneWidths,
  loadPaneWidths,
  savePaneWidths,
  type PaneWidths,
} from '@/lib/paneLayout'

function memoryStorage(): Storage {
  const data = new Map<string, string>()
  return {
    get length() {
      return data.size
    },
    clear: () => data.clear(),
    getItem: (key: string) => data.get(key) ?? null,
    key: (index: number) => [...data.keys()][index] ?? null,
    removeItem: (key: string) => data.delete(key),
    setItem: (key: string, value: string) => data.set(key, value),
  }
}

describe('paneLayout', () => {
  it('夹取到上下限内', () => {
    expect(clampPaneWidth('projects', 10)).toBe(PANE_BOUNDS.projects.min)
    expect(clampPaneWidth('projects', 9999)).toBe(PANE_BOUNDS.projects.max)
    expect(clampPaneWidth('inspector', 340)).toBe(340)
  })

  it('非法宽度回到默认值', () => {
    expect(clampPaneWidth('spine', Number.NaN)).toBe(PANE_BOUNDS.spine.default)
  })

  it('宽度保存后可原样读回', () => {
    const store = memoryStorage()
    const widths: PaneWidths = { projects: 300, spine: 150, inspector: 400 }
    savePaneWidths(widths, store)
    expect(loadPaneWidths(store)).toEqual(widths)
  })

  it('越界与损坏的存储回退/夹取', () => {
    const store = memoryStorage()
    store.setItem(
      'cellspatio-pane-widths',
      JSON.stringify({ projects: 9999, spine: 'bad', inspector: 100 }),
    )
    const widths = loadPaneWidths(store)
    expect(widths.projects).toBe(PANE_BOUNDS.projects.max)
    expect(widths.spine).toBe(PANE_BOUNDS.spine.default)
    expect(widths.inspector).toBe(PANE_BOUNDS.inspector.min)

    store.setItem('cellspatio-pane-widths', '{not json')
    expect(loadPaneWidths(store)).toEqual(defaultPaneWidths())
  })

  it('无存储时返回默认宽度', () => {
    expect(loadPaneWidths(null)).toEqual(defaultPaneWidths())
  })
})
