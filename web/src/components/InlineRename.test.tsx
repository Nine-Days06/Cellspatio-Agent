import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { InlineRename } from '@/components/InlineRename'

describe('InlineRename', () => {
  it('Enter 提交去除首尾空格的新名称', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    render(<InlineRename value="旧名" ariaLabel="重命名" onSubmit={onSubmit} onCancel={vi.fn()} />)
    const input = screen.getByRole('textbox', { name: '重命名' })
    fireEvent.change(input, { target: { value: '  新名  ' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith('新名'))
  })

  it('Esc 取消且不提交', () => {
    const onSubmit = vi.fn()
    const onCancel = vi.fn()
    render(<InlineRename value="旧名" ariaLabel="重命名" onSubmit={onSubmit} onCancel={onCancel} />)
    fireEvent.keyDown(screen.getByRole('textbox', { name: '重命名' }), { key: 'Escape' })
    expect(onCancel).toHaveBeenCalledTimes(1)
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('提交失败回滚原文并提示', async () => {
    const onSubmit = vi.fn().mockRejectedValue(new Error('网络错误'))
    render(<InlineRename value="旧名" ariaLabel="重命名" onSubmit={onSubmit} onCancel={vi.fn()} />)
    const input = screen.getByRole('textbox', { name: '重命名' }) as HTMLInputElement
    fireEvent.change(input, { target: { value: '新名' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('网络错误'))
    expect(input.value).toBe('旧名')
  })

  it('空名称不提交并提示', () => {
    const onSubmit = vi.fn()
    render(<InlineRename value="旧名" ariaLabel="重命名" onSubmit={onSubmit} onCancel={vi.fn()} />)
    const input = screen.getByRole('textbox', { name: '重命名' })
    fireEvent.change(input, { target: { value: '   ' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(onSubmit).not.toHaveBeenCalled()
    expect(screen.getByRole('alert')).toHaveTextContent('名称不能为空')
  })
})
