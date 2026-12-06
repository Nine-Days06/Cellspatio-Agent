import { useEffect, useRef, useState } from 'react'

// 会话级路由状态：仅存于内存，整页刷新即清空。
const uiState = new Map<string, unknown>()
const scrollState = new Map<string, number>()

const uiKey = (route: string, key: string) => `${route}::${key}`

export function readRouteState<T>(route: string, key: string, fallback: T): T {
  const value = uiState.get(uiKey(route, key))
  return value === undefined ? fallback : (value as T)
}

export function writeRouteState<T>(route: string, key: string, value: T): void {
  uiState.set(uiKey(route, key), value)
}

export function readScroll(route: string): number {
  return scrollState.get(route) ?? 0
}

export function writeScroll(route: string, y: number): void {
  scrollState.set(route, y)
}

export function clearRouteState(): void {
  uiState.clear()
  scrollState.clear()
}

/** 声明一处需要按路由记忆的局部 UI 状态。 */
export function useRouteState<T>(
  route: string,
  key: string,
  fallback: T,
): readonly [T, (next: T) => void] {
  const [value, setValue] = useState<T>(() => readRouteState(route, key, fallback))
  const update = (next: T) => {
    writeRouteState(route, key, next)
    setValue(next)
  }
  return [value, update] as const
}

/** 记住并恢复某个滚动容器的位置。 */
export function useRememberScroll<T extends HTMLElement>(route: string) {
  const ref = useRef<T>(null)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    el.scrollTop = readScroll(route)
    const onScroll = () => writeScroll(route, el.scrollTop)
    el.addEventListener('scroll', onScroll, { passive: true })
    return () => {
      el.removeEventListener('scroll', onScroll)
      writeScroll(route, el.scrollTop)
    }
  }, [route])
  return ref
}
