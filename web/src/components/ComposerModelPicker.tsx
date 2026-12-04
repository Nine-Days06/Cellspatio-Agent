/** 桌面输入框工具区：跨供应商选模型，并按模型能力选推理强度。 */
import { useEffect, useState, type MouseEvent } from 'react'
import { ChevronDown } from 'lucide-react'
import { ContextMenu, type ContextMenuItem } from '@/components/ContextMenu'
import { fetchLlmSettings, updateLlmSettings } from '@/lib/api'
import { isDesktop } from '@/lib/host'
import type { LlmModel, LlmPreset, LlmSettingsView } from '@/lib/types'
import { cn } from '@/lib/utils'

const EFFORT_LABELS: Record<string, string> = {
  none: '无',
  low: '低',
  medium: '中',
  high: '高',
  xhigh: '极高',
  max: '最高',
  on: '开启',
}

type MenuState = { kind: 'model' | 'effort'; x: number; y: number }

export function ComposerModelPicker() {
  const desktop = isDesktop()
  const [view, setView] = useState<LlmSettingsView | null>(null)
  const [menu, setMenu] = useState<MenuState | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!desktop) return
    let active = true
    fetchLlmSettings()
      .then((current) => {
        if (active) setView(current)
      })
      .catch(() => undefined)
    return () => {
      active = false
    }
  }, [desktop])

  if (!desktop || !view) return null

  const data = view
  const currentPreset = data.presets.find((preset) => preset.id === data.provider)
  const currentModel = currentPreset?.models.find((model) => model.id === data.model)
  const efforts = currentModel?.efforts ?? []

  async function apply(patch: {
    provider: string
    model: string
    base_url: string
    reasoning_effort: string
  }) {
    setBusy(true)
    setError('')
    try {
      setView(await updateLlmSettings({ ...patch, disabled_models: data.disabled_models }))
    } catch (err) {
      setError(err instanceof Error ? err.message : '切换模型失败')
    } finally {
      setBusy(false)
    }
  }

  function openMenu(kind: MenuState['kind'], event: MouseEvent<HTMLButtonElement>) {
    const rect = event.currentTarget.getBoundingClientRect()
    setMenu({ kind, x: rect.left, y: rect.top - 6 })
  }

  function chooseModel(preset: LlmPreset, model: LlmModel) {
    // 新模型不支持原强度时回默认，避免把非法档位写进设置。
    const effort = model.efforts.includes(data.reasoning_effort) ? data.reasoning_effort : ''
    void apply({
      provider: preset.id,
      model: model.id,
      // 同供应商内切换模型不改动用户自定义的 BaseURL。
      base_url: preset.id === data.provider ? data.base_url : preset.base_url,
      reasoning_effort: effort,
    })
  }

  function modelItems(): ContextMenuItem[] {
    const items: ContextMenuItem[] = []
    for (const preset of data.presets.filter((item) => item.connected)) {
      if (!preset.models.length) continue
      const disabled = data.disabled_models[preset.id] ?? []
      const visible = preset.models.filter((model) => !disabled.includes(model.id))
      for (const model of visible) {
        items.push({
          id: `${preset.id}:${model.id}`,
          label: model.name,
          group: preset.label,
          checked: preset.id === data.provider && model.id === data.model,
          onSelect: () => chooseModel(preset, model),
        })
      }
      if (preset.id === data.provider && !visible.some((model) => model.id === data.model)) {
        items.push({
          id: `${preset.id}:${data.model}:current`,
          label: data.model,
          group: preset.label,
          checked: true,
          onSelect: () => undefined,
        })
      }
    }
    if (data.model && !items.some((item) => item.checked)) {
      items.push({
        id: `current:${data.model}`,
        label: data.model,
        group: '当前',
        checked: true,
        onSelect: () => undefined,
      })
    }
    return items
  }

  function effortItems(): ContextMenuItem[] {
    return [
      {
        id: 'effort:default',
        label: '默认',
        checked: !data.reasoning_effort,
        onSelect: () => chooseEffort(''),
      },
      ...efforts.map((value) => ({
        id: `effort:${value}`,
        label: EFFORT_LABELS[value] ?? value,
        checked: data.reasoning_effort === value,
        onSelect: () => chooseEffort(value),
      })),
    ]
  }

  function chooseEffort(value: string) {
    void apply({
      provider: data.provider,
      model: data.model,
      base_url: data.base_url,
      reasoning_effort: value,
    })
  }

  return (
    <div className="mt-1 flex flex-wrap items-center gap-1 px-1">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={menu?.kind === 'model'}
        aria-label="切换模型"
        disabled={busy}
        onClick={(event) => openMenu('model', event)}
        className={cn(
          'flex max-w-64 items-center gap-1 rounded-md px-2 py-1 text-xs text-muted-foreground',
          'hover:bg-muted hover:text-foreground disabled:opacity-50',
        )}
      >
        <span className="truncate">{data.model || '选择模型'}</span>
        <ChevronDown className="size-3 shrink-0" aria-hidden="true" />
      </button>
      {efforts.length > 0 && (
        <button
          type="button"
          aria-haspopup="menu"
          aria-expanded={menu?.kind === 'effort'}
          aria-label="推理强度"
          disabled={busy}
          onClick={(event) => openMenu('effort', event)}
          className={cn(
            'flex items-center gap-1 rounded-md px-2 py-1 text-xs text-muted-foreground',
            'hover:bg-muted hover:text-foreground disabled:opacity-50',
          )}
        >
          <span>
            {data.reasoning_effort
              ? (EFFORT_LABELS[data.reasoning_effort] ?? data.reasoning_effort)
              : '默认'}
          </span>
          <ChevronDown className="size-3 shrink-0" aria-hidden="true" />
        </button>
      )}
      {error && (
        <p role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
      <ContextMenu
        open={menu?.kind === 'model'}
        x={menu?.x ?? 0}
        y={menu?.y ?? 0}
        items={modelItems()}
        onClose={() => setMenu(null)}
        ariaLabel="选择模型"
        placeAbove
        wrapLabels
        className="min-w-56 max-w-[28rem]"
      />
      <ContextMenu
        open={menu?.kind === 'effort'}
        x={menu?.x ?? 0}
        y={menu?.y ?? 0}
        items={effortItems()}
        onClose={() => setMenu(null)}
        ariaLabel="选择推理强度"
        placeAbove
      />
    </div>
  )
}
