import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SaveAnswerButton } from '@/components/SaveAnswerButton'
import { saveKnowledgeAnswer } from '@/lib/api'

vi.mock('@/lib/api', () => ({ saveKnowledgeAnswer: vi.fn(async () => ({})) }))

describe('SaveAnswerButton', () => {
  afterEach(() => {
    vi.clearAllMocks()
    delete window.__TAURI__
  })

  it('桌面端保存无引用回答时带上问题、答案与项目', async () => {
    window.__TAURI__ = { core: { invoke: vi.fn() } }
    render(
      <SaveAnswerButton question="结论是什么" answer="结论正文" projectId="p1" />,
    )

    fireEvent.click(screen.getByRole('button', { name: '保存到本地知识库' }))

    await waitFor(() =>
      expect(saveKnowledgeAnswer).toHaveBeenCalledWith({
        question: '结论是什么',
        answer: '结论正文',
        citations: [],
        project_id: 'p1',
      }),
    )
    expect(screen.getByText('已保存到本地知识库')).toBeInTheDocument()
  })

  it('非桌面端不显示保存入口', () => {
    render(<SaveAnswerButton question="问" answer="答" />)
    expect(screen.queryByRole('button', { name: '保存到本地知识库' })).toBeNull()
  })
})
