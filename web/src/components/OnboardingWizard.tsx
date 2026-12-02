import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { LlmSettingsForm } from '@/components/LlmSettingsForm'
import {
  fetchKnowledgeSettings,
  fetchLlmSettings,
  testKnowledgeRemote,
  updateKnowledgeSettings,
  updateLlmSettings,
} from '@/lib/api'
import { desktopInvoke, isDesktop } from '@/lib/host'

/** 桌面首次启动的三步引导：模型 → 知识库（可选） → 完成；可跳过。 */
export function OnboardingWizard({ open, onClose }: { open: boolean; onClose: () => void }) {
  const desktop = isDesktop()
  const [step, setStep] = useState(0)
  const [backend, setBackend] = useState<'local' | 'remote'>('local')
  const [remoteUrl, setRemoteUrl] = useState('')
  const [token, setToken] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!open) return
    setStep(0)
    setNotice('')
    setError('')
    void fetchKnowledgeSettings()
      .then((settings) => {
        setBackend(settings.backend === 'remote' ? 'remote' : 'local')
        setRemoteUrl(settings.remote_url)
      })
      .catch(() => {})
  }, [open])

  async function saveKnowledge() {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      if (desktop && token.trim()) await desktopInvoke('save_knowledge_token', { token: token.trim() })
      await updateKnowledgeSettings({
        backend,
        remote_url: backend === 'remote' ? remoteUrl.trim() : '',
        ...(token.trim() ? { token: token.trim() } : {}),
      })
      setNotice('知识库设置已保存')
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存知识库失败')
    } finally {
      setBusy(false)
    }
  }

  async function testKnowledge() {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await testKnowledgeRemote(remoteUrl.trim(), token.trim())
      if (result.ok) setNotice('连接成功')
      else setError(result.message || '连接失败')
    } catch (err) {
      setError(err instanceof Error ? err.message : '测试失败')
    } finally {
      setBusy(false)
    }
  }

  async function finish() {
    try {
      const current = await fetchLlmSettings()
      await updateLlmSettings({
        provider: current.provider,
        model: current.model,
        base_url: current.base_url,
        onboarded: true,
      })
    } catch {
      // 引导标记失败不阻断使用
    }
    onClose()
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !next && void finish()}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>
            {step === 0 ? '连接你的模型' : step === 1 ? '知识库（可选）' : '可以开始了'}
          </DialogTitle>
          <DialogDescription>
            {step === 0
              ? '选择供应商、模型并填入 API Key。回答与文献问答都使用这个模型。'
              : step === 1
                ? '默认使用本地资料库；也可以连接服务器共享文献库。'
                : '配置已保存。之后可随时在首页「模型设置」里修改。'}
          </DialogDescription>
        </DialogHeader>

        {step === 0 && <LlmSettingsForm />}

        {step === 1 && (
          <div className="space-y-3 text-sm">
            <div className="flex flex-wrap gap-2">
              <Button variant={backend === 'local' ? 'default' : 'outline'} onClick={() => setBackend('local')}>
                本地资料库
              </Button>
              <Button variant={backend === 'remote' ? 'default' : 'outline'} onClick={() => setBackend('remote')}>
                连接服务器
              </Button>
            </div>
            {backend === 'remote' && (
              <div className="grid gap-3 md:grid-cols-2">
                <label className="space-y-1">
                  <span>服务器地址</span>
                  <input
                    name="onboarding-remote-url"
                    autoComplete="url"
                    inputMode="url"
                    className="w-full rounded-md border bg-background px-3 py-2 text-foreground"
                    value={remoteUrl}
                    onChange={(event) => setRemoteUrl(event.target.value)}
                    placeholder="https://example.com"
                  />
                </label>
                <label className="space-y-1">
                  <span>知识令牌</span>
                  <input
                    name="onboarding-knowledge-token"
                    autoComplete="new-password"
                    className="w-full rounded-md border bg-background px-3 py-2 text-foreground"
                    type="password"
                    value={token}
                    onChange={(event) => setToken(event.target.value)}
                    placeholder="kb_…"
                  />
                </label>
              </div>
            )}
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" onClick={() => void saveKnowledge()} disabled={busy}>
                保存知识库设置
              </Button>
              {backend === 'remote' && (
                <Button variant="ghost" onClick={() => void testKnowledge()} disabled={busy}>
                  测试连接
                </Button>
              )}
            </div>
            {notice && <p className="text-xs text-muted-foreground">{notice}</p>}
            {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
          </div>
        )}

        <DialogFooter>
          <Button variant="ghost" onClick={() => void finish()}>跳过</Button>
          {step > 0 && (
            <Button variant="outline" onClick={() => setStep(step - 1)}>
              上一步
            </Button>
          )}
          {step < 2 ? (
            <Button
              onClick={() => {
                if (step === 1) void saveKnowledge()
                setStep(step + 1)
              }}
            >
              下一步
            </Button>
          ) : (
            <Button onClick={() => void finish()}>完成</Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
