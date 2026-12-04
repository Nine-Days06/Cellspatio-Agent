import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { clearLlmKey, fetchLlmSettings, testLlmConnection, updateLlmSettings } from '@/lib/api'
import { desktopInvoke, isDesktop } from '@/lib/host'
import type { LlmSettingsView } from '@/lib/types'

/** 模型供应商与模型设置；桌面端 Key 存系统凭据库，保存后立即热切换。 */
export function LlmSettingsForm({ onSaved }: { onSaved?: (view: LlmSettingsView) => void }) {
  const desktop = isDesktop()
  const [view, setView] = useState<LlmSettingsView | null>(null)
  const [provider, setProvider] = useState('zhipu')
  const [model, setModel] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [disabledModels, setDisabledModels] = useState<Record<string, string[]>>({})
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    void fetchLlmSettings()
      .then((current) => {
        setView(current)
        setProvider(current.provider || 'zhipu')
        setModel(current.model)
        setBaseUrl(current.base_url)
        setDisabledModels(current.disabled_models ?? {})
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : '无法读取模型设置'))
  }, [])

  const presets = view?.presets ?? []
  const activePreset = presets.find((preset) => preset.id === provider)

  function chooseProvider(next: string) {
    setProvider(next)
    const preset = presets.find((item) => item.id === next)
    if (preset) {
      setBaseUrl(preset.base_url)
      setModel(preset.models[0]?.id ?? '')
    }
  }

  function toggleModel(id: string, enabled: boolean) {
    setDisabledModels((current) => {
      const ids = new Set(current[provider] ?? [])
      if (enabled) ids.delete(id)
      else ids.add(id)
      return { ...current, [provider]: [...ids] }
    })
  }

  async function save() {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      if (desktop && apiKey.trim()) {
        await desktopInvoke('save_llm_key', { provider, key: apiKey.trim() })
      }
      const updated = await updateLlmSettings({
        provider,
        model,
        base_url: baseUrl,
        disabled_models: disabledModels,
        ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
      })
      setView(updated)
      setDisabledModels(updated.disabled_models ?? {})
      setApiKey('')
      setNotice('模型已保存并立即生效')
      onSaved?.(updated)
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存模型失败')
    } finally {
      setBusy(false)
    }
  }

  async function test() {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await testLlmConnection({ provider, model, base_url: baseUrl, api_key: apiKey.trim() })
      if (result.ok) setNotice('连接成功')
      else setError(`连接失败：${result.error}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : '测试失败')
    } finally {
      setBusy(false)
    }
  }

  async function clearKey() {
    if (!desktop) return
    setBusy(true)
    try {
      await desktopInvoke('clear_llm_key', { provider })
      setView(await clearLlmKey(provider))
      setNotice('已清除系统凭据库中的 Key')
    } catch (err) {
      setError(err instanceof Error ? err.message : '清除失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3 text-sm">
      <label className="block space-y-1">
        <span>供应商</span>
        <select
          name="llm-provider"
          className="w-full rounded-md border bg-background px-3 py-2 text-foreground"
          value={provider}
          onChange={(event) => chooseProvider(event.target.value)}
        >
          {presets.map((preset) => (
            <option key={preset.id} value={preset.id}>
              {preset.connected ? `${preset.label} · 已连接` : preset.label}
            </option>
          ))}
        </select>
      </label>
      <label className="block space-y-1">
        <span>模型</span>
        <input
          name="llm-model"
          autoComplete="off"
          className="w-full rounded-md border bg-background px-3 py-2 text-foreground"
          list="llm-model-options"
          value={model}
          onChange={(event) => setModel(event.target.value)}
          placeholder="可手填或选择预设模型"
        />
        <datalist id="llm-model-options">
          {(activePreset?.models ?? []).map((item) => (
            <option key={item.id} value={item.id} />
          ))}
        </datalist>
      </label>
      {(activePreset?.models.length ?? 0) > 0 && (
        <fieldset className="space-y-1">
          <legend className="text-muted-foreground">启用的模型</legend>
          {activePreset?.models.map((item) => {
            const current = provider === view?.provider && item.id === view.model
            return (
              <label key={item.id} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={!(disabledModels[provider] ?? []).includes(item.id)}
                  disabled={current}
                  onChange={(event) => toggleModel(item.id, event.target.checked)}
                />
                <span>{item.name}</span>
                {current && (
                  <span className="text-xs text-muted-foreground">（当前模型，先切换再禁用）</span>
                )}
              </label>
            )
          })}
        </fieldset>
      )}
      <label className="block space-y-1">
        <span>Base URL{provider === 'custom' ? '（必填，OpenAI 兼容）' : '（可覆盖）'}</span>
        <input
          name="llm-base-url"
          autoComplete="url"
          inputMode="url"
          className="w-full rounded-md border bg-background px-3 py-2 text-foreground"
          value={baseUrl}
          onChange={(event) => setBaseUrl(event.target.value)}
          placeholder={activePreset?.base_url || 'https://your-endpoint/v1'}
        />
      </label>
      <label className="block space-y-1">
        <span>API Key</span>
        <input
          name="llm-api-key"
          autoComplete="new-password"
          className="w-full rounded-md border bg-background px-3 py-2 text-foreground"
          type="password"
          value={apiKey}
          onChange={(event) => setApiKey(event.target.value)}
          placeholder={view?.configured ? '已配置（留空沿用当前 Key）' : 'sk-…'}
        />
      </label>
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => void save()} disabled={busy}>保存并切换</Button>
        <Button variant="outline" onClick={() => void test()} disabled={busy}>测试连接</Button>
        {desktop && (
          <Button variant="ghost" onClick={() => void clearKey()} disabled={busy}>清除已保存 Key</Button>
        )}
      </div>
      {notice && <p className="text-xs text-muted-foreground">{notice}</p>}
      {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
      {view && !view.configured && (
        <p className="text-xs text-destructive">当前未配置可用模型，回答会降级为关键词/模板。</p>
      )}
    </div>
  )
}
