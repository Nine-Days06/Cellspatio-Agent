import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import MarkdownContent from '@/components/MarkdownContent'
import {
  KnowledgeEvidence,
  linkKnowledgeCitations,
} from '@/components/KnowledgeEvidence'
import type { ChatKnowledgeResult } from '@/lib/types'

function packageData(overrides: Partial<ChatKnowledgeResult> = {}): ChatKnowledgeResult {
  return {
    outcome: 'supported_answer',
    evidence: [
      {
        evidence_id: 'E1',
        title: 'TP53 in cancer',
        year: '2024',
        content: 'TP53 是抑癌基因。',
        url: 'https://pubmed.ncbi.nlm.nih.gov/1/',
      },
    ],
    sources: [
      {
        source_id: 'PMID 1',
        title: 'TP53 in cancer',
        year: '2024',
        url: 'https://pubmed.ncbi.nlm.nih.gov/1/',
        evidence_ids: ['E1'],
      },
    ],
    citations: ['E1'],
    claims: [{ text: 'TP53 是抑癌基因', evidence_ids: ['E1'] }],
    ...overrides,
  }
}

describe('KnowledgeEvidence', () => {
  it('展开后可查看证据、来源与显式论断', () => {
    render(<KnowledgeEvidence data={packageData()} messageId={7} />)

    expect(screen.getByText('文献证据（1 条）')).toBeInTheDocument()
    expect(screen.getAllByText('[E1]')).toHaveLength(2)
    expect(screen.getAllByText('TP53 in cancer')).toHaveLength(2)
    expect(screen.getByText('TP53 是抑癌基因。')).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: 'TP53 in cancer' })[0]).toHaveAttribute(
      'href',
      'https://pubmed.ncbi.nlm.nih.gov/1/',
    )
    expect(screen.getByText('结构化论断')).toBeInTheDocument()
    expect(screen.getByText('TP53 是抑癌基因')).toBeInTheDocument()
  })

  it('没有证据时不渲染空折叠区', () => {
    const { container } = render(
      <KnowledgeEvidence
        data={packageData({ evidence: [], sources: [], claims: [], citations: [] })}
        messageId={7}
      />,
    )

    expect(container).toBeEmptyDOMElement()
  })

  it('展示本轮重排结果', () => {
    render(
      <KnowledgeEvidence data={packageData({ rerank_status: 'applied' })} messageId={7} />,
    )

    expect(screen.getByTestId('knowledge-rerank')).toHaveTextContent('重排已应用')
  })

  it.each(['answer_incomplete', 'insufficient_evidence'] as const)(
    '%s 时保留证据和来源，但不显示保存入口',
    (outcome) => {
    window.__TAURI__ = { core: { invoke: vi.fn() } }
    render(
      <KnowledgeEvidence
        data={packageData({ outcome, citations: [], claims: [] })}
        messageId={7}
        question="写法是否合适"
        answer={outcome === 'answer_incomplete' ? '回答未完成' : '证据不足'}
      />,
    )

    expect(screen.getByText('文献证据（1 条）')).toBeInTheDocument()
    expect(screen.getByText('TP53 是抑癌基因。')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '保存到本地知识库' })).toBeNull()
    },
  )

  it('部分候选重排时如实标注', () => {
    render(
      <KnowledgeEvidence data={packageData({ rerank_status: 'partial' })} messageId={7} />,
    )

    expect(screen.getByTestId('knowledge-rerank')).toHaveTextContent('部分候选已重排')
  })

  it('重排回退时明确说明保持原顺序', () => {
    render(
      <KnowledgeEvidence
        data={packageData({ rerank_status: 'fallback_timeout' })}
        messageId={7}
      />,
    )

    expect(screen.getByTestId('knowledge-rerank')).toHaveTextContent(
      '重排超时，已按原顺序',
    )
  })

  it('服务异常与未启用也有明确状态', () => {
    const { unmount } = render(
      <KnowledgeEvidence
        data={packageData({ rerank_status: 'fallback_error' })}
        messageId={7}
      />,
    )
    expect(screen.getByTestId('knowledge-rerank')).toHaveTextContent(
      '重排服务异常，已按原顺序',
    )
    unmount()

    render(
      <KnowledgeEvidence data={packageData({ rerank_status: 'disabled' })} messageId={7} />,
    )
    expect(screen.getByTestId('knowledge-rerank')).toHaveTextContent('重排未启用')
  })

  it('旧消息缺少重排字段时不渲染状态', () => {
    render(<KnowledgeEvidence data={packageData()} messageId={7} />)

    expect(screen.queryByTestId('knowledge-rerank')).not.toBeInTheDocument()
  })

  it('不适用重排时不渲染状态', () => {
    render(
      <KnowledgeEvidence
        data={packageData({ rerank_status: 'not_applicable' })}
        messageId={7}
      />,
    )

    expect(screen.queryByTestId('knowledge-rerank')).not.toBeInTheDocument()
  })

  it('引用标记链接到本消息的证据锚点，不存在的编号保持文字', () => {
    expect(linkKnowledgeCitations('答 [E1] 与 [E9]', ['E1'], 7)).toBe(
      '答 [E1](#evidence-7-E1) 与 [E9]',
    )
  })

  it('同一证据编号在不同消息中生成不同锚点，历史引用不被后续轮次覆盖', () => {
    expect(linkKnowledgeCitations('旧答 [E1]', ['E1'], 7)).toBe(
      '旧答 [E1](#evidence-7-E1)',
    )
    expect(linkKnowledgeCitations('新答 [E1]', ['E1'], 8)).toBe(
      '新答 [E1](#evidence-8-E1)',
    )
  })

  it('点击引用展开证据折叠区并滚动定位，展开后正文不再截断', () => {
    const scrollIntoView = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoView

    render(
      <>
        <MarkdownContent text="答 [E1](#evidence-7-E1)" />
        <KnowledgeEvidence data={packageData()} messageId={7} />
      </>,
    )

    const details = screen.getByTestId('knowledge-evidence') as HTMLDetailsElement
    const content = screen.getByText('TP53 是抑癌基因。')
    expect(details.open).toBe(false)
    expect(content.className).toContain('group-open:line-clamp-none')

    fireEvent.click(screen.getByRole('link', { name: 'E1' }))

    expect(details.open).toBe(true)
    expect(scrollIntoView).toHaveBeenCalled()
  })
})

afterEach(() => {
  delete (Element.prototype as unknown as Record<string, unknown>).scrollIntoView
  delete window.__TAURI__
})
