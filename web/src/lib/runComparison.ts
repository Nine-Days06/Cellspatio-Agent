import type { ProjectRunDetail, ProjectRunStage, RunAttempt, RunInputSummary } from '@/lib/types'

export interface RunSide {
  sessionId: string
  runId: string
}

export interface FileIdentity {
  name: string
  bytes: number
  sha256: string
}

export type InputVerdict =
  | { status: 'same'; reason: null }
  | { status: 'different'; reason: string }
  | { status: 'unknown'; reason: string }

export type RowState = 'comparable' | 'missing' | 'unknown' | 'incomparable'

export interface ComparisonRow {
  label: string
  left: string | null
  right: string | null
  state: RowState
}

export interface ComparisonGroup {
  id: string
  label: string
  leftToolVersion: string | null
  rightToolVersion: string | null
  definitionNote: string | null
  leftAttempt: string | null
  rightAttempt: string | null
  rows: ComparisonRow[]
}

export function runSideParam(side: RunSide): string {
  return `${side.sessionId}/${side.runId}`
}

export function parseRunSide(value: string | null): RunSide | null {
  if (!value) return null
  const index = value.indexOf('/')
  if (index <= 0) return null
  return { sessionId: value.slice(0, index), runId: value.slice(index + 1) }
}

/** 对比与诊断取同一次尝试：最后一次完成，否则最后一次。 */
export function selectedAttempt(stage: ProjectRunStage | undefined): RunAttempt | null {
  if (!stage || stage.attempts.length === 0) return null
  return (
    [...stage.attempts]
      .reverse()
      .find((attempt) => attempt.status === 'completed' || attempt.status === 'succeeded') ??
    stage.attempts[stage.attempts.length - 1]
  )
}

/** 输入内容身份只看字节数与 sha256；路径、文件名和细胞数不参与同源判定。 */
export function compareInputIdentity(
  left: RunInputSummary,
  right: RunInputSummary,
): InputVerdict {
  const leftFiles = identityFiles(left)
  const rightFiles = identityFiles(right)
  if (leftFiles === null || rightFiles === null) {
    return {
      status: 'unknown',
      reason: '输入文件缺少字节数或 sha256，无法核验内容身份',
    }
  }
  if (leftFiles.length === 0 || rightFiles.length === 0) {
    return {
      status: 'unknown',
      reason: '两侧至少一侧没有记录可比较的输入文件身份',
    }
  }
  if (fingerprint(leftFiles) === fingerprint(rightFiles)) {
    return { status: 'same', reason: null }
  }
  return {
    status: 'different',
    reason: differenceReason(leftFiles, rightFiles),
  }
}

function identityFiles(input: RunInputSummary): FileIdentity[] | null {
  const files = input.files ?? []
  if (files.some((file) => typeof file.bytes !== 'number' || !file.sha256)) return null
  return files.map((file) => ({ name: file.name, bytes: file.bytes!, sha256: file.sha256! }))
}

function fingerprint(files: FileIdentity[]): string {
  return files
    .map((file) => `${file.bytes}:${file.sha256}`)
    .sort()
    .join('|')
}

function differenceReason(left: FileIdentity[], right: FileIdentity[]): string {
  if (left.length !== right.length) {
    return `输入文件数不同（左 ${left.length}，右 ${right.length}）`
  }
  const leftByName = new Map(left.map((file) => [file.name, file]))
  const rightByName = new Map(right.map((file) => [file.name, file]))
  const changed = [...leftByName.keys()].filter((name) => {
    const other = rightByName.get(name)
    return !other || other.bytes !== leftByName.get(name)!.bytes || other.sha256 !== leftByName.get(name)!.sha256
  })
  const onlyLeft = [...leftByName.keys()].filter((name) => !rightByName.has(name))
  const onlyRight = [...rightByName.keys()].filter((name) => !leftByName.has(name))
  const parts: string[] = []
  if (changed.length) parts.push(`内容不同：${changed.join('、')}`)
  if (onlyLeft.length) parts.push(`仅左侧有：${onlyLeft.join('、')}`)
  if (onlyRight.length) parts.push(`仅右侧有：${onlyRight.join('、')}`)
  return parts.join('；') || '输入文件内容身份不同'
}

/** 两侧都可核对定义时并排；工具版本不同或缺失时保留事实但标不可比。 */
export function comparisonGroups(
  left: ProjectRunDetail,
  right: ProjectRunDetail,
): ComparisonGroup[] {
  return ['filter', 'pca', 'cluster'].flatMap((id) => {
    const leftStage = left.stages.find((stage) => stage.id === id)
    const rightStage = right.stages.find((stage) => stage.id === id)
    if (!leftStage && !rightStage) return []
    const leftAttempt = selectedAttempt(leftStage)
    const rightAttempt = selectedAttempt(rightStage)
    const version = compatibleVersion(leftAttempt, rightAttempt)
    const rows = rowsFor(id, left, right, leftAttempt, rightAttempt, version)
    return [
      {
        id,
        label: leftStage?.label ?? rightStage?.label ?? id,
        leftToolVersion: leftAttempt?.tool_version ?? null,
        rightToolVersion: rightAttempt?.tool_version ?? null,
        definitionNote: definitionNote(leftAttempt, rightAttempt, version),
        leftAttempt: attemptLabel(leftAttempt),
        rightAttempt: attemptLabel(rightAttempt),
        rows,
      },
    ]
  })
}

function definitionNote(
  left: RunAttempt | null,
  right: RunAttempt | null,
  version: VersionState,
): string | null {
  if (version === 'comparable') return null
  if (!left?.tool_version || !right?.tool_version) {
    return `工具版本未记录（左 ${left?.tool_version ?? '无'} / 右 ${right?.tool_version ?? '无'}）`
  }
  if (left.tool_version !== right.tool_version) {
    return `工具版本不同：左 ${left.tool_version} / 右 ${right.tool_version}`
  }
  const leftProtocol = protocolObject(left.parameters)
  const rightProtocol = protocolObject(right.parameters)
  if (!leftProtocol || !rightProtocol) {
    return `协议未记录（左 ${leftProtocol ? '有' : '无'} / 右 ${rightProtocol ? '有' : '无'}）`
  }
  const keys = [...new Set([...Object.keys(leftProtocol), ...Object.keys(rightProtocol)])]
  const changed = keys.filter(
    (key) => JSON.stringify(leftProtocol[key]) !== JSON.stringify(rightProtocol[key]),
  )
  return changed.length
    ? `协议不同：${changed
        .map((key) => `${key}（左 ${jsonText(leftProtocol[key])} / 右 ${jsonText(rightProtocol[key])}）`)
        .join('；')}`
    : '工具/协议未记录'
}

function protocolObject(parameters: Record<string, unknown> | null): Record<string, unknown> | null {
  const protocol = parameters?.protocol
  return protocol && typeof protocol === 'object'
    ? (protocol as Record<string, unknown>)
    : null
}

function jsonText(value: unknown): string {
  return value === undefined ? '无' : JSON.stringify(value) ?? '无'
}

function attemptLabel(attempt: RunAttempt | null): string | null {
  return attempt?.attempt_id ?? attempt?.preview_id ?? null
}

type VersionState = 'comparable' | 'incomparable' | 'unknown'

function compatibleVersion(left: RunAttempt | null, right: RunAttempt | null): VersionState {
  if (!left?.tool_version || !right?.tool_version) return 'unknown'
  if (left.tool_version !== right.tool_version) return 'incomparable'
  const leftProtocol = protocolSignature(left.parameters)
  const rightProtocol = protocolSignature(right.parameters)
  if (leftProtocol && rightProtocol) {
    return leftProtocol === rightProtocol ? 'comparable' : 'incomparable'
  }
  return leftProtocol || rightProtocol ? 'unknown' : 'comparable'
}

function protocolSignature(parameters: Record<string, unknown> | null): string | null {
  const protocol = protocolObject(parameters)
  if (!protocol) return null
  return JSON.stringify(
    Object.entries(protocol)
      .sort(([left], [right]) => left.localeCompare(right))
      .map(([key, value]) => [key, value]),
  )
}

function rowState(version: VersionState, left: unknown, right: unknown): RowState {
  if (left === null || left === undefined || right === null || right === undefined) {
    return 'missing'
  }
  return version
}

function rowsFor(
  stage: string,
  left: ProjectRunDetail,
  right: ProjectRunDetail,
  leftAttempt: RunAttempt | null,
  rightAttempt: RunAttempt | null,
  version: VersionState,
): ComparisonRow[] {
  const leftParams = leftAttempt?.parameters ?? {}
  const rightParams = rightAttempt?.parameters ?? {}
  const leftResult = leftAttempt?.result ?? {}
  const rightResult = rightAttempt?.result ?? {}
  if (stage === 'filter') {
    return [
      pair('保留细胞数', leftResult.cells, rightResult.cells, version),
      pair('保留特征数', leftResult.features, rightResult.features, version),
      pair('最少特征/细胞', leftParams.n_feature_min, rightParams.n_feature_min, version),
      pair('最多特征/细胞', leftParams.n_feature_max, rightParams.n_feature_max, version),
      pair('线粒体上限 %', leftParams.percent_mt_max, rightParams.percent_mt_max, version),
    ]
  }
  if (stage === 'pca') {
    return [
      pair('可用 PC', leftResult.actual_pcs, rightResult.actual_pcs, version),
      pair('选择维度', dimensionDims(left), dimensionDims(right), version),
    ]
  }
  return [
    pair('聚类细胞数', leftResult.cells, rightResult.cells, version),
    pair('簇数', leftResult.clusters, rightResult.clusters, version),
    pair('簇大小', clusterSizes(leftResult.cluster_sizes), clusterSizes(rightResult.cluster_sizes), version),
    pair('使用维度', leftParams.dims, rightParams.dims, version),
    pair('最小细胞数', protocolValue(leftParams, 'minimum_cells'), protocolValue(rightParams, 'minimum_cells'), version),
  ]
}

function clusterSizes(value: unknown): string | null {
  if (Array.isArray(value)) {
    const items = value.map((item) =>
      item && typeof item === 'object'
        ? `${(item as Record<string, unknown>).cluster_id ?? '?'}: ${
            (item as Record<string, unknown>).cells ?? '?'
          }`
        : String(item),
    )
    return items.length ? items.join('；') : null
  }
  if (value && typeof value === 'object') {
    const items = Object.entries(value).map(([key, cells]) => `${key}: ${String(cells)}`)
    return items.length ? items.join('；') : null
  }
  return text(value)
}

function dimensionDims(detail: ProjectRunDetail): number[] | null {
  const reviews = detail.stages.find((stage) => stage.id === 'dimensions')?.reviews ?? []
  return (reviews.find((review) => review.current) ?? reviews.at(-1))?.dims ?? null
}

function protocolValue(parameters: Record<string, unknown>, key: string): unknown {
  const protocol = parameters.protocol
  return protocol && typeof protocol === 'object' && key in protocol
    ? (protocol as Record<string, unknown>)[key]
    : null
}

function pair(label: string, left: unknown, right: unknown, version: VersionState): ComparisonRow {
  return {
    label,
    left: text(left),
    right: text(right),
    state: rowState(version, left, right),
  }
}

function text(value: unknown): string | null {
  if (value === null || value === undefined) return null
  if (Array.isArray(value)) return value.length ? value.join(', ') : null
  if (typeof value === 'number') return Number.isInteger(value) ? String(value) : value.toPrecision(4)
  if (typeof value === 'string') return value || null
  return String(value)
}
