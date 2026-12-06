/** 桌面端「上次会话」记忆：读写 localStorage，并校验会话仍可恢复。 */
import type { SessionSummary } from '@/lib/types'

export const LAST_SESSION_KEY = 'cellspatio.lastSession'

export function readLastSession(): string | null {
  try {
    return localStorage.getItem(LAST_SESSION_KEY)
  } catch {
    return null
  }
}

/** 只允许 Tauri 宿主写；hosted 浏览器不留下跨会话状态。 */
export function rememberSession(sessionId: string): void {
  if (!window.__TAURI__) return
  try {
    localStorage.setItem(LAST_SESSION_KEY, sessionId)
  } catch {
    // 隐私模式或存储被禁用时忽略
  }
}

export function pickResumeSession(
  sessions: SessionSummary[],
  saved: string | null,
): SessionSummary | null {
  if (!saved) return null
  return sessions.find((session) => session.id === saved && !session.archived_at) ?? null
}
