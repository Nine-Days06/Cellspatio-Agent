import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Sidebar } from '@/components/Sidebar'
import { SoftWarnBanner } from '@/components/SoftWarnBanner'
import { ApiError } from '@/lib/api'
import type { EnvStatus, KbStats, Project, SessionSummary } from '@/lib/types'

const deleteSession = vi.fn()
const createSession = vi.fn()
const createProject = vi.fn()
const deleteProject = vi.fn()
const updateProject = vi.fn()
const updateSession = vi.fn()
const fetchSessionUsage = vi.fn()
const fetchProjectUsage = vi.fn()
const fetchProjectBackground = vi.fn()
const saveProjectBackground = vi.fn()
const clearProjectBackground = vi.fn()

vi.mock('@/lib/api', () => ({
  deleteSession: (...args: unknown[]) => deleteSession(...args),
  createSession: (...args: unknown[]) => createSession(...args),
  createProject: (...args: unknown[]) => createProject(...args),
  deleteProject: (...args: unknown[]) => deleteProject(...args),
  updateProject: (...args: unknown[]) => updateProject(...args),
  updateSession: (...args: unknown[]) => updateSession(...args),
  fetchSessionUsage: (...args: unknown[]) => fetchSessionUsage(...args),
  fetchProjectUsage: (...args: unknown[]) => fetchProjectUsage(...args),
  fetchProjectBackground: (...args: unknown[]) => fetchProjectBackground(...args),
  saveProjectBackground: (...args: unknown[]) => saveProjectBackground(...args),
  clearProjectBackground: (...args: unknown[]) => clearProjectBackground(...args),
  fetchKnowledgeLibrary: vi.fn(),
  fetchProjectRun: vi.fn(),
  fetchProjectRuns: vi.fn(),
  fetchSidebar: vi.fn(),
  fetchStages: vi.fn(),
  listProjects: vi.fn(),
  listSessions: vi.fn(),
  ApiError: class ApiError extends Error {
    status: number
    constructor(status: number, message: string) {
      super(message)
      this.name = 'ApiError'
      this.status = status
    }
  },
}))

const sessions: SessionSummary[] = [
  {
    id: 's1',
    title: '肝癌项目',
    title_source: 'explicit',
    updated_at: '2026-09-30T00:00:00',
    message_count: 3,
    project_id: null,
    pinned: false,
    archived_at: null,
  },
  {
    id: 's2',
    title: '新会话',
    title_source: 'default',
    updated_at: '2026-09-29T00:00:00',
    message_count: 0,
    project_id: null,
    pinned: false,
    archived_at: null,
  },
]

const healthyEnv: EnvStatus = {
  rscript: 'C:/R/Rscript.exe',
  kb_path: './knowledge_base',
  kb_ok: true,
  ollama: { state: 'ready', managed: false, detail: '' },
  ollama_start_mode: 'lazy',
}

const healthyKb: KbStats = { initialized: true }

const projects: Project[] = [
  {
    id: 'p1',
    label: '肝项目组',
    kind: 'local',
    root_path: null,
    created_at: '2026-09-30T00:00:00',
    updated_at: '2026-09-30T00:00:00',
    archived_at: null,
    session_count: 1,
  },
]

function renderSidebar(overrides: Partial<Parameters<typeof Sidebar>[0]> = {}) {
  const onSelected = vi.fn()
  const onCreated = vi.fn()
  const onDeleted = vi.fn()
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Sidebar
        sessions={sessions}
        activeId="s1"
        kbStats={healthyKb}
        env={healthyEnv}
        onSelect={onSelected}
        onCreated={onCreated}
        onDeleted={onDeleted}
        {...overrides}
      />
    </QueryClientProvider>,
  )
  return { onSelected, onCreated, onDeleted }
}

beforeEach(() => {
  deleteSession.mockReset()
  createSession.mockReset()
  createProject.mockReset()
  deleteProject.mockReset()
  updateProject.mockReset()
  updateSession.mockReset()
  fetchSessionUsage.mockReset()
  fetchProjectUsage.mockReset()
  fetchProjectBackground.mockReset()
  saveProjectBackground.mockReset()
  clearProjectBackground.mockReset()
  fetchProjectBackground.mockResolvedValue({
    background: {
      project_id: 'p1',
      version: 0,
      species: null,
      tissue: null,
      research_question: null,
      experimental_design: null,
      method_preferences: null,
      updated_at: null,
    },
  })
  vi.restoreAllMocks()
})

describe('Sidebar', () => {
  it('收起时保留节点并把宽度压到 0，便于过渡动画', () => {
    renderSidebar({ collapsed: true })
    const pane = document.getElementById('pane-projects')
    expect(pane).not.toBeNull()
    expect(pane).toHaveAttribute('data-collapsed', 'true')
    expect(pane).toHaveStyle({ width: '0px' })
  })

  it('搜索只筛选本地会话，清空后保留原选中与全部列表', () => {
    const { onSelected } = renderSidebar()
    const search = screen.getByRole('searchbox', { name: '搜索会话' })
    fireEvent.change(search, { target: { value: '肝癌' } })
    expect(screen.getByRole('button', { name: /^肝癌项目/ })).toHaveAttribute('aria-current', 'true')
    expect(screen.queryByRole('button', { name: /^新会话/ })).not.toBeInTheDocument()
    fireEvent.change(search, { target: { value: '不存在' } })
    expect(screen.getByRole('status')).toHaveTextContent('没有匹配的会话')
    fireEvent.change(search, { target: { value: '' } })
    expect(screen.getByRole('button', { name: /^新会话/ })).toBeInTheDocument()
    expect(onSelected).not.toHaveBeenCalled()
    expect(createSession).not.toHaveBeenCalled()
    expect(deleteSession).not.toHaveBeenCalled()
  })
  it('移动会话导航选择后关闭，删除仍须独立二次确认', async () => {
    const { onSelected } = renderSidebar()
    fireEvent.click(screen.getByRole('button', { name: '会话' }))
    const drawer = screen.getByRole('dialog', { name: '会话导航' })
    fireEvent.click(within(drawer).getByRole('button', { name: '删除 肝癌项目' }))
    expect(screen.getByRole('dialog', { name: '确认删除会话' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '取消' }))
    expect(deleteSession).not.toHaveBeenCalled()
    fireEvent.click(within(drawer).getByRole('button', { name: /^新会话/ }))
    expect(onSelected).toHaveBeenCalledWith('s2')
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: '会话导航' })).not.toBeInTheDocument(),
    )
  })

  it('抽屉使用滑入类，关闭时先反向滑出再移除', async () => {
    renderSidebar()
    fireEvent.click(screen.getByRole('button', { name: '会话' }))

    const drawer = screen.getByRole('dialog', { name: '会话导航' })
    expect(drawer.className).toContain('sidebar-drawer')
    expect(drawer.className).not.toContain('sidebar-drawer-out')

    fireEvent.keyDown(document, { key: 'Escape' })
    expect(drawer.className).toContain('sidebar-drawer-out')
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: '会话导航' })).not.toBeInTheDocument(),
    )
  })

  it('减少动效时抽屉立即关闭', () => {
    window.matchMedia = vi.fn().mockReturnValue({ matches: true }) as unknown as typeof window.matchMedia
    renderSidebar()
    fireEvent.click(screen.getByRole('button', { name: '会话' }))
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('dialog', { name: '会话导航' })).not.toBeInTheDocument()
    delete (window as { matchMedia?: typeof window.matchMedia }).matchMedia
  })
  it('渲染会话列表并高亮当前会话', () => {
    renderSidebar()
    // 锚定正则：删除按钮 aria-label「删除 <标题>」也含标题，未锚定会命中 2 个
    expect(
      screen.getByRole('button', { name: /^肝癌项目/ }),
    ).toHaveAttribute('aria-current', 'true')
    expect(screen.getByRole('button', { name: /^新会话/ })).toBeInTheDocument()
  })

  it('点击会话触发 onSelect', () => {
    const { onSelected } = renderSidebar()
    fireEvent.click(screen.getByRole('button', { name: /^新会话/ }))
    expect(onSelected).toHaveBeenCalledWith('s2')
  })

  it('删除需要二次确认，取消则不调接口', () => {
    renderSidebar()
    fireEvent.click(screen.getByRole('button', { name: '删除 肝癌项目' }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '取消' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(deleteSession).not.toHaveBeenCalled()
  })

  it('确认删除后调接口并通知父级', async () => {
    deleteSession.mockResolvedValue({ deleted: 's1' })
    const { onDeleted } = renderSidebar()
    fireEvent.click(screen.getByRole('button', { name: '删除 肝癌项目' }))
    fireEvent.click(screen.getByRole('button', { name: '确认删除' }))
    await waitFor(() => expect(deleteSession).toHaveBeenCalledWith('s1'))
    await waitFor(() => expect(onDeleted).toHaveBeenCalledWith('s1'))
  })

  it('删除遇到 409 显示后端 detail 且不移除会话', async () => {
    // 真实 ApiError 实例（来自被 mock 的同一模块），匹配组件的 instanceof 判别
    deleteSession.mockRejectedValue(new ApiError(409, '该会话已有任务在进行'))
    const { onDeleted } = renderSidebar()
    fireEvent.click(screen.getByRole('button', { name: '删除 肝癌项目' }))
    fireEvent.click(screen.getByRole('button', { name: '确认删除' }))

    await waitFor(() =>
      expect(screen.getByText('该会话已有任务在进行')).toBeInTheDocument(),
    )
    expect(screen.getByText('肝癌项目')).toBeInTheDocument()
    expect(onDeleted).not.toHaveBeenCalled()
  })

  it('知识库未初始化 / R 缺失 / 路径缺失 显示红点', () => {
    renderSidebar({
      kbStats: { initialized: false, error: 'kb not ready' },
      env: { rscript: null, kb_path: './knowledge_base', kb_ok: false, ollama: { state: 'ready', managed: false, detail: '' }, ollama_start_mode: 'lazy' },
    })
    expect(screen.getByTestId('dot-kb')).toHaveAttribute('data-state', 'error')
    expect(screen.getByTestId('dot-rscript')).toHaveAttribute('data-state', 'error')
    expect(screen.getByTestId('dot-kbpath')).toHaveAttribute('data-state', 'error')
  })

  it('环境健康时显示绿点', () => {
    renderSidebar()
    expect(screen.getByTestId('dot-kb')).toHaveAttribute('data-state', 'ok')
    expect(screen.getByTestId('dot-rscript')).toHaveAttribute('data-state', 'ok')
    expect(screen.getByTestId('dot-kbpath')).toHaveAttribute('data-state', 'ok')
  })

  it('ollama 就绪时绿点', () => {
    renderSidebar()
    expect(screen.getByTestId('dot-ollama')).toHaveAttribute('data-state', 'ok')
  })

  it('ollama 缺嵌入模型（needs_model）红点且原样展示 detail 指引', () => {
    renderSidebar({
      env: {
        ...healthyEnv,
        ollama: {
          state: 'needs_model',
          managed: false,
          detail: '未找到嵌入模型 bge-m3，请手动执行 `ollama pull bge-m3`',
        },
      },
    })
    expect(screen.getByTestId('dot-ollama')).toHaveAttribute('data-state', 'error')
    expect(screen.getByTestId('ollama-needs-model')).toHaveTextContent(
      'ollama pull bge-m3',
    )
    expect(screen.getByTestId('ollama-needs-model')).toHaveTextContent(
      '应用不会自动下载模型',
    )
    expect(screen.getByTestId('ollama-needs-model')).toHaveClass('text-[color:var(--review)]')
  })

  it('ollama 不可用（unavailable）显示红点', () => {
    renderSidebar({
      env: { ...healthyEnv, ollama: { state: 'unavailable', managed: false, detail: '' } },
    })
    expect(screen.getByTestId('dot-ollama')).toHaveAttribute('data-state', 'error')
  })

  it('启动模式为 eager 时只读展示「随程序启动」', () => {
    renderSidebar({ env: { ...healthyEnv, ollama_start_mode: 'eager' } })
    expect(screen.getByTestId('ollama-start-mode')).toHaveTextContent('随程序启动')
  })

  it('启动模式为 lazy 时只读展示「按需唤起」', () => {
    renderSidebar({ env: { ...healthyEnv, ollama_start_mode: 'lazy' } })
    expect(screen.getByTestId('ollama-start-mode')).toHaveTextContent('按需唤起')
  })

  it('启动模式只读：无任何可点击的切换控件', () => {
    renderSidebar({ env: { ...healthyEnv, ollama_start_mode: 'eager' } })
    // 只读展示：不得出现按钮/开关，避免用户误以为点一下就能改
    expect(screen.queryByRole('button', { name: /启动模式|随程序启动/ })).toBeNull()
  })
})

it('按项目分组渲染会话，项目头可新建会话', () => {
  createSession.mockResolvedValue({
    session: {
      id: 's3',
      title: '新会话',
      created_at: '2026-10-01T00:00:00',
      updated_at: '2026-10-01T00:00:00',
      summary: null,
      summary_upto: 0,
      downloaded_assets: [],
      project_id: 'p1',
      pinned: false,
      archived_at: null,
    },
  })
  const { onCreated } = renderSidebar({
    projects,
    sessions: [{ ...sessions[0], project_id: 'p1' }],
  })
  expect(screen.getByRole('button', { name: /^肝项目组/ })).toHaveAttribute('aria-expanded', 'true')
  fireEvent.click(screen.getByRole('button', { name: '在 肝项目组 新建会话' }))
  return waitFor(() => {
    expect(createSession).toHaveBeenCalledWith(undefined, 'p1')
    expect(onCreated).toHaveBeenCalledWith(expect.objectContaining({ id: 's3', project_id: 'p1' }))
  })
})

it('项目分组收起后子项不可见且 aria-expanded=false', () => {
  renderSidebar({ projects, sessions: [{ ...sessions[0], project_id: 'p1' }] })

  const header = screen.getByRole('button', { name: /^肝项目组/ })

  fireEvent.click(header)
  expect(header).toHaveAttribute('aria-expanded', 'false')
  const region = screen.getByRole('region', { name: '项目 肝项目组' })
  const group = region.querySelector('.motion-collapse')
  expect(group).toHaveAttribute('aria-hidden', 'true')
  expect(group).toHaveClass('grid-rows-[0fr]')
  expect(group).toHaveAttribute('inert')
  expect(
    within(region).queryByRole('button', { name: /^肝癌项目/ }),
  ).not.toBeInTheDocument()

  fireEvent.click(header)
  expect(header).toHaveAttribute('aria-expanded', 'true')
  expect(within(region).getByRole('button', { name: /^肝癌项目/ })).toBeInTheDocument()
})

it('新建项目：填名后调用 createProject 并刷新', async () => {
  createProject.mockResolvedValue({ project: projects[0] })
  const onChanged = vi.fn()
  renderSidebar({ projects: [], sessions: [], onChanged })
  fireEvent.click(screen.getByRole('button', { name: '新建项目' }))
  fireEvent.change(screen.getByLabelText('新项目名'), { target: { value: ' 肝项目组 ' } })
  fireEvent.click(screen.getByRole('button', { name: '创建项目' }))
  await waitFor(() => expect(createProject).toHaveBeenCalledWith('肝项目组', null))
  await waitFor(() => expect(onChanged).toHaveBeenCalled())
})

it('会话菜单可移动与归档', async () => {
  updateSession.mockResolvedValue({ session: {} })
  const onChanged = vi.fn()
  const onArchived = vi.fn()
  renderSidebar({ projects, onChanged, onArchived })
  fireEvent.click(screen.getByRole('button', { name: '更多 新会话' }))
  fireEvent.change(screen.getByLabelText('移动到项目'), { target: { value: 'p1' } })
  fireEvent.click(screen.getByRole('button', { name: '移动' }))
  await waitFor(() => expect(updateSession).toHaveBeenCalledWith('s2', { project_id: 'p1' }))
  await waitFor(() => expect(onChanged).toHaveBeenCalled())

  fireEvent.click(screen.getByRole('button', { name: '更多 新会话' }))
  fireEvent.click(screen.getByRole('button', { name: '归档会话' }))
  await waitFor(() => expect(onArchived).toHaveBeenCalledWith('s2'))
})

it('会话菜单可重命名并刷新侧栏', async () => {
  updateSession.mockResolvedValue({ session: {} })
  const onChanged = vi.fn()
  renderSidebar({ onChanged })
  fireEvent.click(screen.getByRole('button', { name: '更多 新会话' }))
  fireEvent.click(screen.getByRole('button', { name: '重命名' }))
  fireEvent.change(screen.getByLabelText('会话标题'), { target: { value: '  质控复核  ' } })
  fireEvent.click(screen.getByRole('button', { name: '保存标题' }))
  await waitFor(() => expect(updateSession).toHaveBeenCalledWith('s2', { title: '质控复核' }))
  await waitFor(() => expect(onChanged).toHaveBeenCalled())
})

it('重命名拒绝空白标题且不调用接口', async () => {
  renderSidebar()
  fireEvent.click(screen.getByRole('button', { name: '更多 新会话' }))
  fireEvent.click(screen.getByRole('button', { name: '重命名' }))
  fireEvent.change(screen.getByLabelText('会话标题'), { target: { value: '   ' } })
  fireEvent.click(screen.getByRole('button', { name: '保存标题' }))
  expect(await screen.findByText('标题不能为空')).toBeInTheDocument()
  expect(updateSession).not.toHaveBeenCalled()
})

it('显示已归档后置灰展示归档项目与会话，并可恢复', async () => {
  updateProject.mockResolvedValue({ project: projects[0] })
  updateSession.mockResolvedValue({ session: {} })
  const onChanged = vi.fn()
  renderSidebar({
    projects: [{ ...projects[0], archived_at: '2026-10-01T00:00:00' }],
    sessions: [
      { ...sessions[0], archived_at: '2026-10-02T00:00:00' },
      sessions[1],
    ],
    onChanged,
  })

  expect(screen.queryByRole('region', { name: '已归档' })).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '显示已归档' }))

  const region = screen.getByRole('region', { name: '已归档' })
  expect(within(region).getByText('肝项目组')).toBeInTheDocument()
  expect(within(region).getByText('肝癌项目')).toBeInTheDocument()

  fireEvent.click(within(region).getByRole('button', { name: '恢复项目 肝项目组' }))
  await waitFor(() =>
    expect(updateProject).toHaveBeenCalledWith('p1', { archived: false }),
  )
  await waitFor(() => expect(onChanged).toHaveBeenCalled())

  fireEvent.click(within(region).getByRole('button', { name: '恢复会话 肝癌项目' }))
  await waitFor(() =>
    expect(updateSession).toHaveBeenCalledWith('s1', { archived: false }),
  )
})

it('归档项目下的会话整组隐藏，不进入活动列表', () => {
  renderSidebar({
    projects: [{ ...projects[0], archived_at: '2026-10-01T00:00:00' }],
    sessions: [{ ...sessions[0], project_id: 'p1' }, sessions[1]],
  })
  expect(screen.queryByRole('button', { name: /^肝癌项目/ })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /^肝项目组/ })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: /^新会话/ })).toBeInTheDocument()
})

it('已归档会话可点开只读查看', () => {
  const { onSelected } = renderSidebar({
    sessions: [{ ...sessions[0], archived_at: '2026-10-02T00:00:00' }, sessions[1]],
  })

  fireEvent.click(screen.getByRole('button', { name: '显示已归档' }))
  const region = screen.getByRole('region', { name: '已归档' })
  fireEvent.click(within(region).getByRole('button', { name: '打开会话 肝癌项目' }))

  expect(onSelected).toHaveBeenCalledWith('s1')
})

it('搜索态下打开已归档仍可找到归档项', () => {
  renderSidebar({
    sessions: [{ ...sessions[0], archived_at: '2026-10-02T00:00:00' }, sessions[1]],
  })
  fireEvent.change(screen.getByRole('searchbox', { name: '搜索会话' }), {
    target: { value: '肝癌' },
  })
  expect(screen.queryByRole('region', { name: '已归档' })).not.toBeInTheDocument()

  fireEvent.click(screen.getByRole('button', { name: '显示已归档' }))
  const region = screen.getByRole('region', { name: '已归档' })
  expect(within(region).getByText('肝癌项目')).toBeInTheDocument()
  expect(within(region).getByRole('button', { name: '恢复会话 肝癌项目' })).toBeInTheDocument()
})

it('会话对话框显示只读占用汇总', async () => {
  fetchSessionUsage.mockResolvedValue({
    scope: 'session',
    target_id: 's2',
    bytes: 2048,
    files: 3,
  })
  renderSidebar({ projects })

  fireEvent.click(screen.getByRole('button', { name: '更多 新会话' }))
  await waitFor(() =>
    expect(screen.getByTestId('session-usage')).toHaveTextContent(
      '占用：2.0 KB，3 个文件',
    ),
  )
})

it('项目对话框显示只读占用汇总', async () => {
  fetchProjectUsage.mockResolvedValue({
    scope: 'project',
    target_id: 'p1',
    bytes: 1024,
    files: 1,
  })
  renderSidebar({ projects })

  fireEvent.click(screen.getByRole('button', { name: '项目操作 肝项目组' }))
  await waitFor(() =>
    expect(screen.getByTestId('project-usage')).toHaveTextContent(
      '占用：1.0 KB，1 个文件',
    ),
  )
})

it('项目设置可读取、保存并二次确认清空研究背景', async () => {
  fetchProjectBackground.mockResolvedValue({
    background: {
      project_id: 'p1',
      version: 2,
      species: '人',
      tissue: '肝',
      research_question: null,
      experimental_design: null,
      method_preferences: null,
      updated_at: '2026-12-05T00:00:00',
    },
  })
  saveProjectBackground.mockResolvedValue({
    background: {
      project_id: 'p1',
      version: 3,
      species: '小鼠',
      tissue: '肝',
      research_question: null,
      experimental_design: null,
      method_preferences: null,
      updated_at: '2026-12-05T00:00:01',
    },
  })
  clearProjectBackground.mockResolvedValue({
    background: {
      project_id: 'p1',
      version: 4,
      species: null,
      tissue: null,
      research_question: null,
      experimental_design: null,
      method_preferences: null,
      updated_at: '2026-12-05T00:00:02',
    },
  })
  renderSidebar({ projects })
  fireEvent.click(screen.getByRole('button', { name: '项目操作 肝项目组' }))

  expect(await screen.findByRole('button', { name: '保存研究背景' })).toBeInTheDocument()
  expect(await screen.findByText('版本 2')).toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('物种'), { target: { value: ' 小鼠 ' } })
  fireEvent.click(screen.getByRole('button', { name: '保存研究背景' }))
  await waitFor(() =>
    expect(saveProjectBackground).toHaveBeenCalledWith('p1', {
      species: '小鼠',
      tissue: '肝',
      research_question: null,
      experimental_design: null,
      method_preferences: null,
    }),
  )
  expect(await screen.findByText('已保存，当前版本 3')).toBeInTheDocument()

  fireEvent.click(screen.getByRole('button', { name: '清空研究背景' }))
  expect(clearProjectBackground).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '确认清空' }))
  await waitFor(() => expect(clearProjectBackground).toHaveBeenCalledWith('p1'))
  expect(await screen.findByText('已清空，当前版本 4')).toBeInTheDocument()
})

describe('SoftWarnBanner', () => {
  it('soft_warn 为 true 时显示提醒', () => {
    render(<SoftWarnBanner visible />)
    expect(screen.getByText(/上下文接近压缩阈值/)).toBeInTheDocument()
  })

  it('soft_warn 为 false 时不渲染', () => {
    render(<SoftWarnBanner visible={false} />)
    expect(screen.queryByText(/上下文接近压缩阈值/)).not.toBeInTheDocument()
  })
})
