import { beforeEach, describe, expect, it } from 'vitest'
import {
  clearRouteState,
  readRouteState,
  readScroll,
  writeRouteState,
  writeScroll,
} from '@/lib/routeState'

beforeEach(() => clearRouteState())

describe('routeState', () => {
  it('按路由与 key 读写，未命中回退默认值', () => {
    expect(readRouteState('/knowledge', 'filter', 'all')).toBe('all')
    writeRouteState('/knowledge', 'filter', 'p1')
    expect(readRouteState('/knowledge', 'filter', 'all')).toBe('p1')
    expect(readRouteState('/home', 'filter', 'all')).toBe('all')
  })

  it('滚动位置按路由独立保存', () => {
    writeScroll('/knowledge', 320)
    expect(readScroll('/knowledge')).toBe(320)
    expect(readScroll('/home')).toBe(0)
  })

  it('清空后不残留', () => {
    writeRouteState('/knowledge', 'filter', 'p1')
    writeScroll('/knowledge', 120)
    clearRouteState()
    expect(readRouteState('/knowledge', 'filter', 'all')).toBe('all')
    expect(readScroll('/knowledge')).toBe(0)
  })
})
