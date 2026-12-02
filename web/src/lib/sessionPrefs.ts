/** 会话内界面状态持久化（桌面端按 session id 存 localStorage）。 */

export interface SessionPrefs {
  stageId: string | null
  inspectorOpen: boolean
  inspectorPinned: boolean
  filter: string
  scrollTop: number
}

const PREFIX = 'cellspatio-session-prefs:'

export function defaultSessionPrefs(): SessionPrefs {
  return {
    stageId: null,
    inspectorOpen: false,
    inspectorPinned: false,
    filter: '',
    scrollTop: 0,
  }
}

function defaultStorage(): Storage | null {
  try {
    return typeof window === 'undefined' ? null : window.localStorage
  } catch {
    return null
  }
}

export function loadSessionPrefs(
  sessionId: string,
  store: Storage | null = defaultStorage(),
): SessionPrefs {
  const prefs = defaultSessionPrefs()
  if (!store) return prefs
  try {
    const raw = store.getItem(`${PREFIX}${sessionId}`)
    if (!raw) return prefs
    const parsed = JSON.parse(raw) as Partial<SessionPrefs>
    return {
      stageId: typeof parsed.stageId === 'string' ? parsed.stageId : null,
      inspectorOpen: Boolean(parsed.inspectorOpen),
      inspectorPinned: Boolean(parsed.inspectorPinned),
      filter: typeof parsed.filter === 'string' ? parsed.filter : '',
      scrollTop: typeof parsed.scrollTop === 'number' ? parsed.scrollTop : 0,
    }
  } catch {
    return prefs
  }
}

export function saveSessionPrefs(
  sessionId: string,
  prefs: SessionPrefs,
  store: Storage | null = defaultStorage(),
): void {
  if (!store) return
  try {
    store.setItem(`${PREFIX}${sessionId}`, JSON.stringify(prefs))
  } catch {
    // 存储不可用时静默跳过。
  }
}
