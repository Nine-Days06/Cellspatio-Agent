import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ComposerModelPicker } from '@/components/ComposerModelPicker'
import { fetchLlmSettings, updateLlmSettings } from '@/lib/api'
import type { LlmSettingsView } from '@/lib/types'

vi.mock('@/lib/api', () => ({
  fetchLlmSettings: vi.fn(),
  updateLlmSettings: vi.fn(),
}))
vi.mock('@/lib/host', () => ({ isDesktop: () => true }))

const view: LlmSettingsView = {
  provider: 'openai',
  model: 'gpt-4o',
  base_url: 'https://api.openai.com/v1',
  reasoning_effort: '',
  onboarded: true,
  configured: true,
  connected: ['openai', 'deepseek', 'ollama'],
  disabled_models: { openai: ['gpt-4o-mini'] },
  presets: [
    {
      id: 'openai',
      label: 'OpenAI',
      client: 'openai',
      base_url: 'https://api.openai.com/v1',
      effort_param: 'reasoning_effort',
      connected: true,
      models: [
        { id: 'gpt-4o', name: 'gpt-4o', efforts: [], effort_param: '' },
        { id: 'gpt-4o-mini', name: 'gpt-4o-mini', efforts: [], effort_param: '' },
        {
          id: 'gpt-5.4',
          name: 'GPT-5.4',
          efforts: ['low', 'high'],
          effort_param: 'reasoning_effort',
        },
      ],
    },
    {
      id: 'deepseek',
      label: 'DeepSeek',
      client: 'openai',
      base_url: 'https://api.deepseek.com',
      effort_param: '',
      connected: true,
      models: [{ id: 'deepseek-chat', name: 'deepseek-chat', efforts: [], effort_param: '' }],
    },
    {
      id: 'zhipu',
      label: '智谱 GLM',
      client: 'zhipuai',
      base_url: '',
      effort_param: 'thinking',
      connected: false,
      models: [{ id: 'glm-4.6', name: 'glm-4.6', efforts: ['on'], effort_param: 'thinking' }],
    },
  ],
}

describe('ComposerModelPicker', () => {
  afterEach(() => vi.clearAllMocks())

  it('模型菜单只列已连接且未禁用的模型', async () => {
    vi.mocked(fetchLlmSettings).mockResolvedValue(view)
    render(<ComposerModelPicker />)

    fireEvent.click(await screen.findByRole('button', { name: '切换模型' }))

    expect(screen.getByRole('menuitem', { name: /GPT-5.4/ })).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: /deepseek-chat/ })).toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: /gpt-4o-mini/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: /glm-4.6/ })).not.toBeInTheDocument()
  })

  it('无档位模型不显示强度按钮，切到有档位模型后出现', async () => {
    vi.mocked(fetchLlmSettings).mockResolvedValue(view)
    vi.mocked(updateLlmSettings).mockResolvedValue({
      ...view,
      model: 'gpt-5.4',
      reasoning_effort: 'low',
    })
    render(<ComposerModelPicker />)

    await screen.findByRole('button', { name: '切换模型' })
    expect(screen.queryByRole('button', { name: '推理强度' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '切换模型' }))
    fireEvent.click(screen.getByRole('menuitem', { name: /GPT-5.4/ }))

    await waitFor(() =>
      expect(updateLlmSettings).toHaveBeenCalledWith({
        provider: 'openai',
        model: 'gpt-5.4',
        base_url: 'https://api.openai.com/v1',
        reasoning_effort: '',
        disabled_models: { openai: ['gpt-4o-mini'] },
      }),
    )
    expect(await screen.findByRole('button', { name: '推理强度' })).toBeInTheDocument()
  })

  it('切换模型时原强度不合法则回到默认', async () => {
    vi.mocked(fetchLlmSettings).mockResolvedValue({
      ...view,
      model: 'gpt-5.4',
      reasoning_effort: 'high',
    })
    vi.mocked(updateLlmSettings).mockResolvedValue(view)
    render(<ComposerModelPicker />)

    fireEvent.click(await screen.findByRole('button', { name: '切换模型' }))
    fireEvent.click(screen.getByRole('menuitem', { name: /gpt-4o/ }))

    await waitFor(() =>
      expect(updateLlmSettings).toHaveBeenCalledWith(
        expect.objectContaining({ model: 'gpt-4o', reasoning_effort: '' }),
      ),
    )
  })

  it('同供应商切换保留自定义 BaseURL，跨供应商用预设地址', async () => {
    const custom = { ...view, base_url: 'http://localhost:8080/v1' }
    vi.mocked(fetchLlmSettings).mockResolvedValue(custom)
    vi.mocked(updateLlmSettings).mockImplementation(async (patch) => ({ ...custom, ...patch }))
    render(<ComposerModelPicker />)

    fireEvent.click(await screen.findByRole('button', { name: '切换模型' }))
    fireEvent.click(screen.getByRole('menuitem', { name: /GPT-5.4/ }))
    await waitFor(() =>
      expect(updateLlmSettings).toHaveBeenLastCalledWith(
        expect.objectContaining({ model: 'gpt-5.4', base_url: custom.base_url }),
      ),
    )

    fireEvent.click(screen.getByRole('button', { name: '切换模型' }))
    fireEvent.click(screen.getByRole('menuitem', { name: /deepseek-chat/ }))
    await waitFor(() =>
      expect(updateLlmSettings).toHaveBeenLastCalledWith(
        expect.objectContaining({
          provider: 'deepseek',
          base_url: 'https://api.deepseek.com',
        }),
      ),
    )
  })

  it('选择强度立即提交', async () => {
    vi.mocked(fetchLlmSettings).mockResolvedValue({
      ...view,
      model: 'gpt-5.4',
      reasoning_effort: 'low',
    })
    vi.mocked(updateLlmSettings).mockResolvedValue({
      ...view,
      model: 'gpt-5.4',
      reasoning_effort: 'high',
    })
    render(<ComposerModelPicker />)

    fireEvent.click(await screen.findByRole('button', { name: '推理强度' }))
    fireEvent.click(screen.getByRole('menuitem', { name: '高' }))

    await waitFor(() =>
      expect(updateLlmSettings).toHaveBeenCalledWith(
        expect.objectContaining({ model: 'gpt-5.4', reasoning_effort: 'high' }),
      ),
    )
  })

  it('切换失败时在输入框附近显示错误', async () => {
    vi.mocked(fetchLlmSettings).mockResolvedValue(view)
    vi.mocked(updateLlmSettings).mockRejectedValue(new Error('Key 已失效'))
    render(<ComposerModelPicker />)

    fireEvent.click(await screen.findByRole('button', { name: '切换模型' }))
    fireEvent.click(screen.getByRole('menuitem', { name: /GPT-5.4/ }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Key 已失效')
  })
})
