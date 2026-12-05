/** 进行中回合的续接信息：按会话存在 sessionStorage，刷新后据此补发事件。 */

export interface PendingTurn {
  turnId: string
  cursor: number
  /** 提交身份：刷新后重试沿用它，服务端才能识别为同一回合。 */
  submissionId?: string
}

const key = (sessionId: string) => `cellspatio.turn.${sessionId}`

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
