/** Tauri 在首屏前注入的桌面宿主信息；hosted 模式不存在。 */

export interface DesktopHost {
  apiBase?: string
  token?: string
  startup?: boolean
}

interface TauriCore {
  invoke<T = unknown>(command: string, args?: Record<string, unknown>): Promise<T>
}

interface TauriEvent {
  listen<T>(
    event: string,
    handler: (event: { payload: T }) => void,
  ): Promise<() => void>
}

declare global {
  interface Window {
    __CELLSPATIO_HOST__?: DesktopHost
    __TAURI__?: { core?: TauriCore; event?: TauriEvent }
  }
}

export function desktopHost(): DesktopHost | undefined {
  return typeof window === 'undefined' ? undefined : window.__CELLSPATIO_HOST__
}

/** 当前是否运行在 Tauri 壳内；hosted 构建没有 __TAURI__。 */
export function isDesktop(): boolean {
  return typeof window !== 'undefined' && Boolean(window.__TAURI__?.core)
}

export function apiUrl(path: string): string {
  const base = desktopHost()?.apiBase?.trim()
  if (!base) return path
  return `${base.replace(/\/+$/, '')}${path}`
}

/** 只在桌面壳内调用 Rust 命令；hosted 构建里 __TAURI__ 不存在。 */
export function desktopInvoke<T>(command: string, args?: Record<string, unknown>): Promise<T> {
  const invoke = window.__TAURI__?.core?.invoke
  if (!invoke) return Promise.reject(new Error('桌面命令只在桌面应用中可用'))
  return invoke<T>(command, args)
}
