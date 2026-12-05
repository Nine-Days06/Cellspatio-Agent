import { useQuery, type UseQueryResult } from '@tanstack/react-query'
import {
  fetchKnowledgeLibrary,
  fetchProjectBackground,
  fetchProjectRun,
  fetchProjectRuns,
  fetchSidebar,
  fetchStages,
  listProjects,
  listSessions,
} from '@/lib/api'
import { sessionWorkspace } from '@/lib/sessionWorkspace'
import type {
  KnowledgeLibraryView,
  MessagesResponse,
  Project,
  ProjectBackground,
  ProjectRunDetail,
  ProjectRunsResponse,
  SessionStages,
  SessionSummary,
  SidebarResponse,
} from '@/lib/types'

export const queryKeys = {
  sessions: () => ['sessions'] as const,
  projects: () => ['projects'] as const,
  messages: (sessionId: string) => ['messages', sessionId] as const,
  sidebar: (sessionId?: string) => ['sidebar', sessionId ?? ''] as const,
  stages: (sessionId: string) => ['stages', sessionId] as const,
  projectRuns: (projectId: string) => ['project-runs', projectId] as const,
  projectBackground: (projectId: string) => ['project-background', projectId] as const,
  projectRun: (projectId: string, sessionId: string, runId: string) =>
    ['project-run', projectId, sessionId, runId] as const,
  knowledgeLibrary: () => ['knowledge', 'library'] as const,
}

export function useSessions(): UseQueryResult<{ sessions: SessionSummary[] }> {
  return useQuery({
    queryKey: queryKeys.sessions(),
    queryFn: () => listSessions(true),
    staleTime: 30_000,
  })
}

export function useProjects(): UseQueryResult<{ projects: Project[] }> {
  return useQuery({
    queryKey: queryKeys.projects(),
    queryFn: () => listProjects(true),
    staleTime: 30_000,
  })
}

export function useKnowledgeLibrary(): UseQueryResult<KnowledgeLibraryView> {
  return useQuery({
    queryKey: queryKeys.knowledgeLibrary(),
    queryFn: fetchKnowledgeLibrary,
    staleTime: 30_000,
  })
}

export function useMessages(
  sessionId: string | null,
): UseQueryResult<MessagesResponse> {
  return useQuery({
    queryKey: queryKeys.messages(sessionId ?? ''),
    queryFn: () => sessionWorkspace.loadMessages(sessionId as string),
    enabled: Boolean(sessionId),
  })
}

export function useSidebar(
  sessionId?: string,
): UseQueryResult<SidebarResponse> {
  return useQuery({
    queryKey: queryKeys.sidebar(sessionId),
    queryFn: () => fetchSidebar(sessionId),
    refetchInterval: 30_000,
  })
}

export function useStages(sessionId: string | null): UseQueryResult<SessionStages> {
  return useQuery({
    queryKey: queryKeys.stages(sessionId ?? ''),
    queryFn: () => fetchStages(sessionId as string),
    enabled: Boolean(sessionId),
    staleTime: 30_000,
  })
}

export function useProjectRuns(projectId: string | null): UseQueryResult<ProjectRunsResponse> {
  return useQuery({
    queryKey: queryKeys.projectRuns(projectId ?? ''),
    queryFn: () => fetchProjectRuns(projectId as string),
    enabled: Boolean(projectId),
    staleTime: 30_000,
  })
}

export function useProjectBackground(
  projectId: string | null,
  enabled = true,
): UseQueryResult<{ background: ProjectBackground }> {
  return useQuery({
    queryKey: queryKeys.projectBackground(projectId ?? ''),
    queryFn: () => fetchProjectBackground(projectId as string),
    enabled: Boolean(projectId) && enabled,
    staleTime: 30_000,
  })
}

export function useProjectRun(
  projectId: string | null,
  sessionId: string | null,
  runId: string | null,
): UseQueryResult<ProjectRunDetail> {
  return useQuery({
    queryKey: queryKeys.projectRun(projectId ?? '', sessionId ?? '', runId ?? ''),
    queryFn: () => fetchProjectRun(projectId as string, sessionId as string, runId as string),
    enabled: Boolean(projectId && sessionId && runId),
    staleTime: 30_000,
  })
}
