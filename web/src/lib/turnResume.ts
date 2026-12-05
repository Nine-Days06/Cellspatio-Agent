/** 进行中回合的续接信息：按会话存在 sessionStorage，刷新后据此补发事件。 */

export interface PendingTurn {
  turnId: string
  cursor: number
  /** 提交身份：刷新后重试沿用它，服务端才能识别为同一回合。 */
  submissionId?: string
}

const PREFIX = 'cellspatio.turn.'

const key = (sessionId: string) => `${PREFIX}${sessionId}`

export function readPendingTurn(sessionId: string): PendingTurn | null {
  try {
    const raw = sessionStorage.getItem(key(sessionId))
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<PendingTurn>
    if (typeof parsed.turnId !== 'string' || typeof parsed.cursor !== 'number') return null
    return {
      turnId: parsed.turnId,
      cursor: parsed.cursor,
      ...(typeof parsed.submissionId === 'string' ? { submissionId: parsed.submissionId } : {}),
    }
  } catch {
    return null
  }
}

export function writePendingTurn(sessionId: string, pending: PendingTurn): void {
  try {
    sessionStorage.setItem(key(sessionId), JSON.stringify(pending))
  } catch {
    // 存储被禁用时只是失去刷新续接能力，不影响当前流
  }
}

export function clearPendingTurn(sessionId: string): void {
  try {
    sessionStorage.removeItem(key(sessionId))
  } catch {
    // 同上
  }
}

/** 登出后换工作区，旧会话的挂起记录不再可用，全部丢弃。 */
export function clearAllPendingTurns(): void {
  try {
    const stale = Object.keys(sessionStorage).filter((name) => name.startsWith(PREFIX))
    for (const name of stale) sessionStorage.removeItem(name)
  } catch {
    // 同上
  }
}
