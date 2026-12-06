import type { StageStatus } from '@/lib/types'

export const STAGE_STATUS_LABEL: Record<StageStatus, string> = {
  unknown: '未知',
  pending: '未开始',
  blocked: '受阻',
  running: '运行中',
  review: '待审',
  done: '完成',
  failed: '失败',
}

/** 执行状态与复核状态分开展示，不从复核结果推断执行结果。 */
export function executionStatusLabel(
  execution: string | null,
  fallback: StageStatus,
): string {
  switch (execution) {
    case 'interrupted':
      return '已中断'
    case 'running':
      return '运行中'
    case 'failed':
      return '失败'
    case 'completed':
    case 'succeeded':
      return '完成'
    case 'approved':
      return '已接受'
    case 'rejected':
      return '已拒绝'
    case 'invalidated':
      return '已失效'
    default:
      return STAGE_STATUS_LABEL[fallback]
  }
}
