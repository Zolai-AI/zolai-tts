import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, queryKeys } from '@/lib/api'
import type {
  BudgetLimits,
  Contribution,
  PreviewRequest,
  PreviewResponse,
  Review,
  SynthesizeRequest,
  SynthesizeResponse,
} from '@/lib/types'

/** API health: service, database, storage, frontend build flag. */
export function useHealthQuery() {
  return useQuery({ queryKey: queryKeys.health, queryFn: api.health })
}

/** Provider list for the studio. */
export function useProvidersQuery() {
  return useQuery({ queryKey: queryKeys.providers, queryFn: api.providers })
}

/** Live model/voice/format catalogs for the given providers. */
export function useCatalogsQueries(names: string[]) {
  return useQueries({
    queries: names.map((name) => ({
      queryKey: queryKeys.catalog(name),
      queryFn: () => api.catalog(name),
      enabled: names.length > 0,
    })),
  })
}

export function useRunsQuery() {
  return useQuery({ queryKey: queryKeys.runs, queryFn: api.runs })
}

export function useRecordingsQuery() {
  return useQuery({ queryKey: queryKeys.recordings, queryFn: api.recordings })
}

/** Synthesis request; invalidates the runs list on success. */
export function useSynthesizeMutation(handlers?: {
  onSuccess?: (response: SynthesizeResponse) => void | Promise<void>
  onError?: (error: Error) => void
}) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: SynthesizeRequest) => api.synthesize(payload),
    onSuccess: async (response) => {
      await handlers?.onSuccess?.(response)
      await queryClient.invalidateQueries({ queryKey: queryKeys.runs })
    },
    onError: (error: Error) => handlers?.onError?.(error),
  })
}

/** Recording upload; invalidates the recordings list on success. */
export function useUploadRecordingMutation(handlers?: {
  onSuccess?: () => void | Promise<void>
  onError?: (error: Error) => void
}) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (form: FormData) => api.uploadRecording(form),
    onSuccess: async () => {
      await handlers?.onSuccess?.()
      await queryClient.invalidateQueries({ queryKey: queryKeys.recordings })
    },
    onError: (error: Error) => handlers?.onError?.(error),
  })
}

/** Studio metadata (languages, models, voices, limits, storage, counts). */
export function useMetaQuery() {
  return useQuery({ queryKey: queryKeys.meta, queryFn: api.meta })
}

/** Session key presence. Values never reach the browser state. */
export function useSecretsQuery() {
  return useQuery({ queryKey: queryKeys.secrets, queryFn: api.secrets })
}

export function useSetSecretsMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (values: Record<string, string>) => api.setSecrets(values),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.secrets }),
  })
}

export function useClearSecretMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (name: string) => api.clearSecret(name),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.secrets }),
  })
}

export function useSettingsQuery() {
  return useQuery({ queryKey: queryKeys.settings, queryFn: api.settings })
}

export interface SettingsPatch {
  tier_policy?: Record<string, string>
  price_filter?: Record<string, string>
  budget?: Partial<BudgetLimits>
  storage?: { preferred: 'local' | 'r2' | 's3' | 'auto' }
}

export function useSaveSettingsMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (patch: SettingsPatch) => api.saveSettings(patch),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.settings }),
        queryClient.invalidateQueries({ queryKey: queryKeys.providers }),
        queryClient.invalidateQueries({ queryKey: ['catalog'] }),
        queryClient.invalidateQueries({ queryKey: queryKeys.usage }),
      ])
    },
  })
}

export function useUsageQuery(days = 30) {
  return useQuery({ queryKey: [...queryKeys.usage, days], queryFn: () => api.usage(days) })
}

export function useRefreshCatalogsMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (providers?: string[]) => api.refreshCatalogs(providers),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['catalog'] }),
        queryClient.invalidateQueries({ queryKey: queryKeys.meta }),
        queryClient.invalidateQueries({ queryKey: queryKeys.providers }),
      ])
    },
  })
}

/** Sound-check verdicts. */
export function useReviewsQuery(runId?: string) {
  return useQuery({
    queryKey: runId ? [...queryKeys.reviews, runId] : queryKeys.reviews,
    queryFn: () => api.reviews(runId),
  })
}

export interface ReviewPayload {
  run_id: string
  verdict: Review['verdict']
  rating?: number
  artifacts?: string[]
  note?: string
  reviewer?: string
}

export function useAddReviewMutation(handlers?: { onSuccess?: () => void }) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: ReviewPayload) => api.review(payload),
    onSuccess: async () => {
      handlers?.onSuccess?.()
      await queryClient.invalidateQueries({ queryKey: queryKeys.reviews })
    },
  })
}

/** Voice contributions. */
export function useContributionsQuery(status = '') {
  return useQuery({
    queryKey: status ? [...queryKeys.contributions, status] : queryKeys.contributions,
    queryFn: () => api.contributions(status),
  })
}

export function useContributeMutation(handlers?: { onSuccess?: (row: Contribution) => void }) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (form: FormData) => api.contribute(form),
    onSuccess: async (data) => {
      handlers?.onSuccess?.(data.contribution)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.contributions }),
        queryClient.invalidateQueries({ queryKey: queryKeys.recordings }),
        queryClient.invalidateQueries({ queryKey: queryKeys.meta }),
      ])
    },
  })
}

export function useSetContributionStatusMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, status }: { id: string; status: string }) =>
      api.setContributionStatus(id, status),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.contributions }),
        queryClient.invalidateQueries({ queryKey: queryKeys.meta }),
      ])
    },
  })
}

/** Piper ONNX voices: official English set, or the full upstream library. */
export function usePiperVoicesQuery(enabled = true, all = false) {
  return useQuery({
    queryKey: queryKeys.piperVoices(all),
    queryFn: () => api.piperVoices(all),
    enabled,
    staleTime: 60_000,
  })
}

export function useRefreshPiperInventoryMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (all: boolean) => api.piperVoices(all, true),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['piper-voices'] })
    },
  })
}

export function useDownloadPiperVoicesMutation(handlers?: {
  onSuccess?: (data: import('@/lib/types').PiperDownloadResult) => void
  onError?: (error: Error) => void
}) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: { name?: string; names?: string[] } = {}) => api.downloadPiperVoices(payload),
    onSuccess: async (data) => {
      handlers?.onSuccess?.(data)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['piper-voices'] }),
        queryClient.invalidateQueries({ queryKey: queryKeys.catalog('piper') }),
        queryClient.invalidateQueries({ queryKey: queryKeys.meta }),
        queryClient.invalidateQueries({ queryKey: queryKeys.providers }),
      ])
    },
    onError: (error: Error) => handlers?.onError?.(error),
  })
}

// ------------------------------------------------------------------ zolai-core

/** Core connectivity + local registry + synced overrides (Settings panel). */
export function useCoreStatusQuery() {
  return useQuery({ queryKey: queryKeys.coreStatus, queryFn: api.coreStatus, staleTime: 15_000 })
}

/** Voices in the core TTS registry (API read path). */
export function useCoreVoicesQuery(enabled = true) {
  return useQuery({ queryKey: queryKeys.coreVoices, queryFn: api.coreVoices, enabled, staleTime: 30_000 })
}

/** Search core lexicon words for TTS practice. */
export function useCoreLexiconSearchQuery(q: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.coreLexiconSearch(q),
    queryFn: () => api.coreLexiconSearch(q),
    enabled: enabled && q.trim().length > 0,
    staleTime: 30_000,
  })
}

/** Lookup a single core lexicon word. */
export function useCoreLexiconWordQuery(word: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.coreLexiconWord(word),
    queryFn: () => api.coreLexiconWord(word),
    enabled: enabled && word.trim().length > 0,
    staleTime: 60_000,
  })
}

/** Fetch sentences from core for TTS practice. */
export function useCoreSentencesQuery(
  opts: { q?: string; limit?: number; offset?: number; language?: string } = {},
  enabled = true,
) {
  return useQuery({
    queryKey: queryKeys.coreSentences(opts.q, opts.limit, opts.offset, opts.language),
    queryFn: () => api.coreSentences(opts.q, opts.limit, opts.offset, opts.language),
    enabled,
    staleTime: 30_000,
  })
}

export function useCoreGenerationsQuery(batchId = '', enabled = true) {
  return useQuery({
    queryKey: queryKeys.coreGenerations(batchId),
    queryFn: () => api.coreGenerations(batchId),
    enabled,
    staleTime: 30_000,
  })
}

/** Core ai-provider rows joined to the TTS provider list (masked). */
export function useCoreProvidersQuery(enabled = true) {
  return useQuery({ queryKey: queryKeys.coreProviders, queryFn: api.coreProviders, enabled, staleTime: 30_000 })
}

/** Save core base URL / session API key. */
export function useCoreSettingsMutation(handlers?: {
  onSuccess?: () => void | Promise<void>
  onError?: (error: Error) => void
}) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: { base_url?: string; api_key?: string }) => api.coreSettings(payload),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.coreStatus })
      await handlers?.onSuccess?.()
    },
    onError: (error: Error) => handlers?.onError?.(error),
  })
}

/** Pull provider settings (base_url/model/tier) from core. */
export function useCoreSyncMutation(handlers?: {
  onSuccess?: (overrides: Record<string, Record<string, string | number | boolean>>) => void | Promise<void>
  onError?: (error: Error) => void
}) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => api.coreSync(),
    onSuccess: async (data) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.coreStatus }),
        queryClient.invalidateQueries({ queryKey: queryKeys.providers }),
        queryClient.invalidateQueries({ queryKey: queryKeys.meta }),
      ])
      await handlers?.onSuccess?.(data.overrides)
    },
    onError: (error: Error) => handlers?.onError?.(error),
  })
}

/** ------------------------------------------------------------------ core TTS */

/** TTS service health from zolai-core (public). */
export function useCoreTtsHealthQuery() {
  return useQuery({ queryKey: queryKeys.coreTtsHealth, queryFn: api.coreTtsHealth })
}

/** Voices in the core TTS registry (public). */
export function useCoreTtsVoicesQuery() {
  return useQuery({ queryKey: queryKeys.coreTtsVoices, queryFn: api.coreTtsVoices })
}

/** Synthesize text to speech via zolai-core (public). */
export function useCoreTtsSynthesizeMutation(handlers?: {
  onSuccess?: (response: import('@/lib/types').CoreTtsSynthesizeResponse) => void | Promise<void>
  onError?: (error: Error) => void
}) {
  return useMutation({
    mutationFn: (payload: import('@/lib/types').CoreTtsSynthesizeRequest) => api.coreTtsSynthesize(payload),
    onSuccess: async (response) => {
      await handlers?.onSuccess?.(response)
    },
    onError: (error: Error) => handlers?.onError?.(error),
  })
}

/* ---------------- Playground (ephemeral preview) ---------------- */

/** Style presets + capabilities for one provider (or all when omitted). */
export function useStylesQuery(provider?: string) {
  return useQuery({
    queryKey: queryKeys.styles(provider ?? ''),
    queryFn: () => api.styles(provider),
    staleTime: 5 * 60 * 1000,
  })
}

/**
 * Ephemeral listen: synthesizes without creating a run, dataset row, or usage
 * record. The server content-addresses the audio, so replaying an unchanged
 * line is instant and only edited lines cost a new synthesis.
 */
export function usePreviewMutation() {
  return useMutation<PreviewResponse, Error, PreviewRequest>({ mutationFn: api.preview })
}

/** Drop cached preview audio (all, or older than maxAgeSeconds). */
export function useClearPreviewsMutation() {
  return useMutation<{ ok: boolean; removed: number }, Error, number>({
    mutationFn: (maxAgeSeconds) => api.clearPreviews(maxAgeSeconds ?? 0),
  })
}

export function useAnalyzeTextMutation() {
  return useMutation({
    mutationFn: (payload: { text: string; language?: string }) => api.analyze(payload),
  })
}

/** Register a voice in the shared core registry (direct DB write). */
export function useRegisterVoiceMutation(handlers?: {
  onSuccess?: () => void | Promise<void>
  onError?: (error: Error) => void
}) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: Parameters<typeof api.registerVoice>[0]) => api.registerVoice(payload),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.coreVoices }),
        queryClient.invalidateQueries({ queryKey: queryKeys.coreStatus }),
      ])
      await handlers?.onSuccess?.()
    },
    onError: (error: Error) => handlers?.onError?.(error),
  })
}
