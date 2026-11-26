import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DesktopStartup } from '@/pages/DesktopStartup'

afterEach(() => {
  delete window.__CELLSPATIO_HOST__
  delete window.__TAURI__
  vi.restoreAllMocks()
})

describe('DesktopStartup', () => {
  it('健康检查通过后进入工作区', async () => {
    window.__CELLSPATIO_HOST__ = { apiBase: 'http://127.0.0.1:9123', token: 't', startup: true }
    const onReady = vi.fn()
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{}', { status: 200 }))

    render(<DesktopStartup onReady={onReady} />)

    expect(screen.getByRole('heading', { name: '正在启动本地分析服务' })).toBeInTheDocument()
    await waitFor(() => expect(onReady).toHaveBeenCalled())
  })

  it('sidecar 早退时显示错误与重试', async () => {
    window.__CELLSPATIO_HOST__ = { apiBase: 'http://127.0.0.1:9123', token: 't', startup: true }
    window.__TAURI__ = {
      core: {
        invoke: vi.fn().mockResolvedValue({
          running: false,
          log_path: 'desktop.log',
          last_error: '本地服务已退出（3）',
          log_tail: ['traceback'],
        }),
      },
    }
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('offline'))

    render(<DesktopStartup onReady={vi.fn()} />)

    await waitFor(() => expect(screen.getByText('本地服务已退出（3）')).toBeInTheDocument())
    expect(screen.getByRole('button', { name: '重试启动' })).toBeInTheDocument()
  })
})
