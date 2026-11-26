import { useState } from 'react'
import { saveKnowledgeAnswer } from '@/lib/api'
import { isDesktop } from '@/lib/host'

export function SaveAnswerButton({
  question,
  answer,
  projectId,
  citations = [],
}: {
  question?: string
  answer?: string
  projectId?: string | null
  citations?: { title?: string; evidence_id: string }[]
}) {
  const [saved, setSaved] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  if (!isDesktop() || !question || !answer) return null

  async function save() {
    setSaving(true)
    setError('')
    try {
      await saveKnowledgeAnswer({
        question: question!,
        answer: answer!,
        citations,
        project_id: projectId ?? null,
      })
      setSaved(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存失败')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="mt-3 flex items-center gap-2 border-t border-border pt-2">
      <button
        type="button"
        onClick={() => void save()}
        disabled={saving || saved}
        className="rounded border border-border px-2 py-1 text-xs hover:bg-muted disabled:opacity-60"
      >
        {saved ? '已保存到本地知识库' : '保存到本地知识库'}
      </button>
      {error && <span className="text-xs text-destructive">{error}</span>}
    </div>
  )
}
