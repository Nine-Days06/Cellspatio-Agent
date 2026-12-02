import { useSyncExternalStore } from 'react'

let lastError: string | null = null
const listeners = new Set<() => void>()

/** 记录最近一次后台错误；状态栏读取，避免弹模态框。 */
export function reportError(message: unknown): void {
  lastError = String(message ?? '未知错误').slice(0, 240)
  for (const listener of listeners) listener()
}

export function clearError(): void {
  lastError = null
  for (const listener of listeners) listener()
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useLastError(): string | null {
  return useSyncExternalStore(subscribe, () => lastError, () => lastError)
}
