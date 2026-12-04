import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { SettingsPage } from '@/pages/SettingsPage'

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return {
    ...actual,
    fetchLlmSettings: () =>
      Promise.resolve({
        provider: 'zhipu',
        model: 'glm-4.6',
        base_url: '',
        configured: true,
        connected: [],
        disabled_models: {},
        onboarded: true,
        has_key: true,
        presets: [],
      }),
    fetchKnowledgeSettings: () =>
      Promise.resolve({ backend: 'local', remote_url: '', has_token: false }),
  }
})

describe('SettingsPage', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/settings')
  })

  afterEach(() => {
    delete window.__TAURI__
  })

  it('桌面模式展示数据目录并可重新选择', async () => {
    const invoke = vi.fn().mockImplementation((command: string) => {
      if (command === 'desktop_paths') {
        return Promise.resolve({ dataDir: 'D:/研究 数据/cellspatio', logsDir: 'D:/研究 数据/logs' })
      }
      if (command === 'pick_data_dir') return Promise.resolve('D:/新 数据/cellspatio')
      if (command === 'runtime_report') {
        return Promise.resolve({
          python: { version: '3.13.18' },
          r: { present: false, seurat: null },
          requirements: 'Python 3.13、R 4.6.1、Seurat 5.6.0',
        })
      }
      if (command === 'diagnostics') return Promise.resolve('CellSpatio 0.1.0')
      return Promise.resolve(undefined)
    })
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    window.__TAURI__ = { core: { invoke } }
    render(<SettingsPage />)

    expect(await screen.findByText('D:/研究 数据/cellspatio')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '选择' }))
    await waitFor(() => expect(invoke).toHaveBeenCalledWith('pick_data_dir', undefined))
    expect(await screen.findByText('D:/新 数据/cellspatio')).toBeInTheDocument()
    expect(screen.getByText('数据目录已保存，重启应用后生效。')).toBeInTheDocument()
    expect(screen.getByText(/未找到 R 运行时/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '复制诊断' }))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('CellSpatio 0.1.0'))
  })

  it('同页提供主题、模型与知识连接', async () => {
    window.__TAURI__ = { core: { invoke: vi.fn().mockResolvedValue(undefined) } }
    render(<SettingsPage />)
    expect(screen.getAllByText('外观').length).toBeGreaterThan(0)
    expect(await screen.findByText('知识后端')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '保存设置' })).toBeInTheDocument()
  })

  it('hosted 只保留外观设置', async () => {
    render(<SettingsPage />)
    expect(screen.getAllByText('外观').length).toBeGreaterThan(0)
    expect(screen.queryByText('知识后端')).not.toBeInTheDocument()
    expect(screen.queryByText('数据与运行时')).not.toBeInTheDocument()
  })
})
