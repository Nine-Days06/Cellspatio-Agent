import { describe, expect, it } from 'vitest'
import { defaultSessionPrefs, loadSessionPrefs, saveSessionPrefs } from '@/lib/sessionPrefs'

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

describe('sessionPrefs', () => {
  it('按会话保存并读回界面状态', () => {
    const store = memoryStorage()
    saveSessionPrefs('s1', {
      stageId: 'qc',
      inspectorOpen: true,
      inspectorPinned: true,
      filter: 'cluster',
      scrollTop: 120,
    }, store)
    expect(loadSessionPrefs('s1', store)).toEqual({
      stageId: 'qc',
      inspectorOpen: true,
      inspectorPinned: true,
      filter: 'cluster',
      scrollTop: 120,
    })
    expect(loadSessionPrefs('s2', store)).toEqual(defaultSessionPrefs())
  })

  it('损坏或缺省时回退默认值', () => {
    const store = memoryStorage()
    store.setItem('cellspatio-session-prefs:s1', '{bad')
    expect(loadSessionPrefs('s1', store)).toEqual(defaultSessionPrefs())
    expect(loadSessionPrefs('s1', null)).toEqual(defaultSessionPrefs())
  })
})
