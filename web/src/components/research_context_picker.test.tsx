import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { ResearchContextPicker } from '@/components/ResearchContextPicker'

const previewProjectBackground = vi.fn()
const useProjectBackground = vi.fn()

vi.mock('@/lib/api', () => ({
  previewProjectBackground: (...args: unknown[]) => previewProjectBackground(...args),
}))

vi.mock('@/lib/queries', () => ({
  useProjectBackground: () => useProjectBackground(),
}))

const background = {
  project_id: 'p1',
  version: 3,
  species: '人',
  tissue: '肝',
  research_question: null,
  experimental_design: null,
  method_preferences: null,
  updated_at: '2026-12-05T00:00:00',
}

beforeEach(() => {
  previewProjectBackground.mockReset()
  useProjectBackground.mockReset()
  useProjectBackground.mockReturnValue({
    data: { background },
    isFetching: false,
    error: null,
  })
  previewProjectBackground.mockResolvedValue({
    project_id: 'p1',
    version: 3,
    fields: ['species'],
    text: '以下是用户为本轮对话提供的研究背景资料。\n\n- 物种：人',
    recipient: { provider: 'zhipu', model: 'glm-4.5' },
  })
})

it('未归类会话说明需先移动到项目', () => {
  render(<ResearchContextPicker projectId={null} sessionId="s1" />)
  fireEvent.click(screen.getByRole('button', { name: '研究背景' }))
  expect(screen.getByText(/当前会话不属于任何项目/)).toBeInTheDocument()
})

it('列出字段、只预览选中项并显示接收方', async () => {
  const onPreview = vi.fn()
  render(<ResearchContextPicker projectId="p1" sessionId="s1" onPreview={onPreview} />)
  fireEvent.click(screen.getByRole('button', { name: '研究背景' }))

  expect(await screen.findByText('当前版本 3')).toBeInTheDocument()
  expect(screen.getByLabelText('引用物种')).not.toBeChecked()
  expect(screen.getByLabelText('引用研究问题')).toBeDisabled()

  fireEvent.click(screen.getByLabelText('引用物种'))
  fireEvent.click(screen.getByLabelText('引用组织'))
  fireEvent.click(screen.getByRole('button', { name: '预览本轮引用' }))
  await waitFor(() =>
    expect(previewProjectBackground).toHaveBeenCalledWith('p1', ['species', 'tissue']),
  )
  expect(await screen.findByText(/zhipu \/ glm-4.5/)).toBeInTheDocument()
  expect(screen.getByText(/物种：人/)).toBeInTheDocument()
  expect(onPreview).toHaveBeenLastCalledWith(expect.objectContaining({ version: 3 }))

  fireEvent.click(screen.getByLabelText('引用组织'))
  expect(screen.queryByText(/zhipu \/ glm-4.5/)).not.toBeInTheDocument()
  expect(onPreview).toHaveBeenLastCalledWith(null)
})

it('勾选字段通知选择状态', async () => {
  const onSelectionChange = vi.fn()
  render(
    <ResearchContextPicker
      projectId="p1"
      sessionId="s1"
      onSelectionChange={onSelectionChange}
    />,
  )
  fireEvent.click(screen.getByRole('button', { name: '研究背景' }))
  await screen.findByText('当前版本 3')

  fireEvent.click(screen.getByLabelText('引用物种'))
  expect(onSelectionChange).toHaveBeenLastCalledWith(true)

  fireEvent.click(screen.getByLabelText('引用物种'))
  expect(onSelectionChange).toHaveBeenLastCalledWith(false)
})

it('背景版本变化后清空旧预览与已删除字段', async () => {
  const onPreview = vi.fn()
  const { rerender } = render(
    <ResearchContextPicker projectId="p1" sessionId="s1" onPreview={onPreview} />,
  )
  fireEvent.click(screen.getByRole('button', { name: '研究背景' }))
  await screen.findByText('当前版本 3')
  fireEvent.click(screen.getByLabelText('引用物种'))
  fireEvent.click(screen.getByRole('button', { name: '预览本轮引用' }))
  await screen.findByText(/zhipu \/ glm-4.5/)

  useProjectBackground.mockReturnValue({
    data: { background: { ...background, version: 4, species: null } },
    isFetching: false,
    error: null,
  })
  rerender(<ResearchContextPicker projectId="p1" sessionId="s1" onPreview={onPreview} />)

  await waitFor(() => expect(onPreview).toHaveBeenLastCalledWith(null))
  expect(screen.queryByText(/zhipu \/ glm-4.5/)).not.toBeInTheDocument()
  expect(screen.getByLabelText('引用物种')).not.toBeChecked()
})

it('关闭或切换会话后清空选择与预览', async () => {
  const { rerender } = render(<ResearchContextPicker projectId="p1" sessionId="s1" />)
  fireEvent.click(screen.getByRole('button', { name: '研究背景' }))
  await screen.findByText('当前版本 3')
  fireEvent.click(screen.getByLabelText('引用物种'))
  fireEvent.click(screen.getByRole('button', { name: '预览本轮引用' }))
  await screen.findByText(/zhipu \/ glm-4.5/)

  fireEvent.click(screen.getByRole('button', { name: /收起研究背景/ }))
  fireEvent.click(screen.getByRole('button', { name: '研究背景' }))
  await screen.findByText('当前版本 3')
  expect(screen.getByLabelText('引用物种')).not.toBeChecked()
  expect(screen.queryByText(/zhipu \/ glm-4.5/)).not.toBeInTheDocument()

  fireEvent.click(screen.getByLabelText('引用物种'))
  rerender(<ResearchContextPicker projectId="p1" sessionId="s2" />)
  expect(screen.queryByRole('button', { name: /收起研究背景/ })).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '研究背景' }))
  expect(await screen.findByText('当前版本 3')).toBeInTheDocument()
  expect(screen.getByLabelText('引用物种')).not.toBeChecked()
})

it('切换会话后丢弃迟到的预览响应', async () => {
  let finish: (value: unknown) => void = () => {}
  previewProjectBackground.mockReturnValue(
    new Promise((resolve) => {
      finish = resolve
    }),
  )
  const onPreview = vi.fn()
  const { rerender } = render(
    <ResearchContextPicker projectId="p1" sessionId="s1" onPreview={onPreview} />,
  )
  fireEvent.click(screen.getByRole('button', { name: '研究背景' }))
  await screen.findByText('当前版本 3')
  fireEvent.click(screen.getByLabelText('引用物种'))
  fireEvent.click(screen.getByRole('button', { name: '预览本轮引用' }))

  rerender(<ResearchContextPicker projectId="p1" sessionId="s2" onPreview={onPreview} />)
  await waitFor(() => expect(onPreview).toHaveBeenLastCalledWith(null))
  const settled = onPreview.mock.calls.length

  finish({
    project_id: 'p1',
    version: 3,
    fields: ['species'],
    text: '旧预览',
    recipient: { provider: 'zhipu', model: 'glm-4.5' },
  })
  await new Promise((resolve) => setTimeout(resolve, 0))
  expect(onPreview).toHaveBeenCalledTimes(settled)
})

it('卸载后丢弃在途预览响应', async () => {
  let finish: (value: unknown) => void = () => {}
  previewProjectBackground.mockReturnValue(
    new Promise((resolve) => {
      finish = resolve
    }),
  )
  const onPreview = vi.fn()
  const { unmount } = render(
    <ResearchContextPicker projectId="p1" sessionId="s1" onPreview={onPreview} />,
  )
  fireEvent.click(screen.getByRole('button', { name: '研究背景' }))
  await screen.findByText('当前版本 3')
  fireEvent.click(screen.getByLabelText('引用物种'))
  fireEvent.click(screen.getByRole('button', { name: '预览本轮引用' }))
  const settled = onPreview.mock.calls.length

  unmount()
  finish({
    project_id: 'p1',
    version: 3,
    fields: ['species'],
    text: '旧预览',
    recipient: { provider: 'zhipu', model: 'glm-4.5' },
  })
  await new Promise((resolve) => setTimeout(resolve, 0))
  expect(onPreview).toHaveBeenCalledTimes(settled)
})

it('在途切换字段后解除忙碌并丢弃旧预览', async () => {
  let finish: (value: unknown) => void = () => {}
  previewProjectBackground.mockReturnValue(
    new Promise((resolve) => {
      finish = resolve
    }),
  )
  render(<ResearchContextPicker projectId="p1" sessionId="s1" />)
  fireEvent.click(screen.getByRole('button', { name: '研究背景' }))
  await screen.findByText('当前版本 3')
  fireEvent.click(screen.getByLabelText('引用物种'))
  fireEvent.click(screen.getByRole('button', { name: '预览本轮引用' }))

  fireEvent.click(screen.getByLabelText('引用组织'))
  expect(await screen.findByRole('button', { name: '预览本轮引用' })).toBeEnabled()

  finish({
    project_id: 'p1',
    version: 3,
    fields: ['species'],
    text: '旧预览',
    recipient: { provider: 'zhipu', model: 'glm-4.5' },
  })
  await new Promise((resolve) => setTimeout(resolve, 0))
  expect(screen.queryByText('旧预览')).not.toBeInTheDocument()
})
