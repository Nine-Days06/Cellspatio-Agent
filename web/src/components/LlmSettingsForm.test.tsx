import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { LlmSettingsForm } from '@/components/LlmSettingsForm'
import { fetchLlmSettings, updateLlmSettings } from '@/lib/api'
import { desktopInvoke } from '@/lib/host'

const view = {
  provider: 'zhipu',
  model: 'glm-4-flash',
  base_url: 'https://open.bigmodel.cn/api/paas/v4',
  onboarded: true,
  configured: true,
  connected: ['zhipu'],
  disabled_models: {},
  presets: [
    {
      id: 'zhipu',
      label: '智谱',
      client: 'zhipuai',
      base_url: 'https://open.bigmodel.cn/api/paas/v4',
      effort_param: 'thinking',
      models: [
        { id: 'glm-4-flash', name: 'glm-4-flash', efforts: [], effort_param: '' },
        { id: 'glm-4.6', name: 'glm-4.6', efforts: [], effort_param: '' },
      ],
      connected: true,
    },
    {
      id: 'deepseek',
      label: 'DeepSeek',
      client: 'openai',
      base_url: 'https://api.deepseek.com/v1',
      effort_param: '',
      models: [{ id: 'deepseek-chat', name: 'deepseek-chat', efforts: [], effort_param: '' }],
      connected: false,
    },
  ],
}

vi.mock('@/lib/api', () => ({
  fetchLlmSettings: vi.fn(async () => view),
  updateLlmSettings: vi.fn(async () => ({ ...view, provider: 'deepseek', model: 'deepseek-chat' })),
  testLlmConnection: vi.fn(async () => ({ ok: true, error: '' })),
}))
vi.mock('@/lib/host', () => ({ isDesktop: () => true, desktopInvoke: vi.fn(async () => null) }))

describe('LlmSettingsForm', () => {
  afterEach(() => vi.clearAllMocks())

  it('切换供应商后保存到凭据库并热切换', async () => {
    render(<LlmSettingsForm />)
    await waitFor(() => expect(fetchLlmSettings).toHaveBeenCalled())

    fireEvent.change(screen.getByLabelText('供应商'), { target: { value: 'deepseek' } })
    fireEvent.change(screen.getByLabelText('API Key'), { target: { value: 'sk-new' } })
    fireEvent.click(screen.getByRole('button', { name: '保存并切换' }))

    await waitFor(() =>
      expect(desktopInvoke).toHaveBeenCalledWith('save_llm_key', {
        provider: 'deepseek',
        key: 'sk-new',
      }),
    )
    expect(updateLlmSettings).toHaveBeenCalledWith({
      provider: 'deepseek',
      model: 'deepseek-chat',
      base_url: 'https://api.deepseek.com/v1',
      api_key: 'sk-new',
      disabled_models: {},
    })
    expect(await screen.findByText('模型已保存并立即生效')).toBeInTheDocument()
  })

  it('取消勾选模型后随保存提交禁用清单', async () => {
    render(<LlmSettingsForm />)
    await waitFor(() => expect(fetchLlmSettings).toHaveBeenCalled())

    fireEvent.click(screen.getByRole('checkbox', { name: 'glm-4.6' }))
    fireEvent.click(screen.getByRole('button', { name: '保存并切换' }))

    await waitFor(() =>
      expect(updateLlmSettings).toHaveBeenCalledWith({
        provider: 'zhipu',
        model: 'glm-4-flash',
        base_url: 'https://open.bigmodel.cn/api/paas/v4',
        disabled_models: { zhipu: ['glm-4.6'] },
      }),
    )
  })
})
