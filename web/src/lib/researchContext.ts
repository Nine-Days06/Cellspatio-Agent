/** 研究背景字段的唯一前端清单；顺序与后端预览文本一致。 */
export const RESEARCH_FIELDS = [
  { key: 'species', label: '物种', hint: '例如 人、小鼠' },
  { key: 'tissue', label: '组织', hint: '例如 肝、外周血' },
  { key: 'research_question', label: '研究问题', hint: '本轮研究想回答的问题' },
  { key: 'experimental_design', label: '实验设计', hint: '分组、处理与重复' },
  { key: 'method_preferences', label: '方法偏好', hint: '偏好的分析或统计方法' },
] as const

export type ResearchField = (typeof RESEARCH_FIELDS)[number]['key']
