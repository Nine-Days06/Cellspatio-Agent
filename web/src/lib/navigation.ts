import { useSyncExternalStore } from 'react'

export type Route = '/' | '/login' | '/workspace' | '/runs' | '/knowledge' | '/settings'

const listeners = new Set<() => void>()

function currentPath(): string {
  return window.location.pathname.replace(/\/+$/, '') || '/'
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  window.addEventListener('popstate', listener)
  return () => {
    listeners.delete(listener)
    window.removeEventListener('popstate', listener)
  }
}

function snapshot(): string {
  return currentPath()
}

export function navigate(path: Route, search = ''): void {
  const target = search ? `${path}?${search}` : path
  const current = `${currentPath()}${window.location.search}`
  if (current !== target) window.history.pushState({}, '', target)
  for (const listener of listeners) listener()
}

export function useRoute(): string {
  return useSyncExternalStore(subscribe, snapshot, snapshot)
}

function searchSnapshot(): string {
  return window.location.search
}

/** 查询串单独订阅；同路径切换运行不会触发路由重载。 */
export function useSearch(): string {
  return useSyncExternalStore(subscribe, searchSnapshot, () => '')
}
