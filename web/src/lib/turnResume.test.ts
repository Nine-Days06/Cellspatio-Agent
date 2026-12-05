import { afterEach, describe, expect, it } from 'vitest'
import {
  clearAllPendingTurns,
  clearPendingTurn,
  readPendingTurn,
  writePendingTurn,
} from '@/lib/turnResume'

afterEach(() => {
  sessionStorage.clear()
})

describe('turnResume', () => {
  it('按会话读写并保留游标', () => {
    writePendingTurn('s1', { turnId: 't1', cursor: 7 })
    writePendingTurn('s2', { turnId: 't2', cursor: 1 })

    expect(readPendingTurn('s1')).toEqual({ turnId: 't1', cursor: 7 })
    expect(readPendingTurn('s2')).toEqual({ turnId: 't2', cursor: 1 })
  })

  it('清空后读不到，损坏内容按无挂起处理', () => {
    writePendingTurn('s1', { turnId: 't1', cursor: 3 })
    clearPendingTurn('s1')
    expect(readPendingTurn('s1')).toBeNull()

    sessionStorage.setItem('cellspatio.turn.s1', '{bad json')
    expect(readPendingTurn('s1')).toBeNull()
  })

  it('登出清理只删挂起回合，保留其他本地偏好', () => {
    writePendingTurn('s1', { turnId: 't1', cursor: 1 })
    writePendingTurn('s2', { turnId: 't2', cursor: 2 })
    sessionStorage.setItem('cellspatio.session.s1', 'keep')

    clearAllPendingTurns()

    expect(readPendingTurn('s1')).toBeNull()
    expect(readPendingTurn('s2')).toBeNull()
    expect(sessionStorage.getItem('cellspatio.session.s1')).toBe('keep')
  })
})
