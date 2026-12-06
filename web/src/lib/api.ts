import type {
  BudgetLimits,
  CoreGenerationsResponse,
  CoreLexiconSearchResponse,
  CoreLexiconWordResponse,
  CoreProvidersResponse,
  CoreSentencesResponse,
  CoreStatus,
  CoreSyncResponse,
  CoreTtsSynthesizeRequest,
  CoreTtsSynthesizeResponse,
  CoreVoicesResponse,
  HealthResponse,
  Catalog,
  Contribution,
  MetaResponse,
  ProviderInfo,
  Recording,
  Review,
  Run,
  SecretsStatus,
  SettingsResponse,
  SynthesizeRequest,
  SynthesizeResponse,
  UsageResponse,
  PiperDownloadResult,
  PiperVoicesStatus,
  PreviewRequest,
  PreviewResponse,
  StylesResponse,
} from './types'

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: {
      Accept: 'application/json',
      ...(init?.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
      ...(init?.headers ?? {}),
    },
  })
  const body = (await response.json().catch(() => ({}))) as Record<string, unknown>
  // Catalog fetches can return a usable payload with ok=false (e.g. curated
  // fallbacks when a provider key/runtime isn't configured yet). Surface the
  // catalog itself instead of treating it as a request failure.
  const payloadWithWarning = response.ok && body.ok === false && 'catalog' in body
  if (!response.ok || (body.ok === false && !payloadWithWarning)) {
    throw new ApiError(
      String(body.error ?? `Request failed (${response.status})`),
      response.status,
    )
  }
  return body as T
}

export const api = {
  health: () => request<HealthResponse>('/api/health'),
  meta: () => request<MetaResponse>('/api/meta'),
  providers: () => request<{ ok: true; providers: ProviderInfo[] }>('/api/v1/providers'),
  catalog: (name: string, refresh = true) =>
    request<{ ok: true; catalog: Catalog }>(
      `/api/providers/${encodeURIComponent(name)}/catalog${refresh ? '?refresh=true' : ''}`,
    ),
  synthesize: (payload: SynthesizeRequest) =>
    request<SynthesizeResponse>('/api/synthesize', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  styles: (provider?: string) =>
    request<StylesResponse>(
      provider
        ? `/api/styles?provider=${encodeURIComponent(provider)}`
        : '/api/styles',
    ),
  preview: (payload: PreviewRequest) =>
    request<PreviewResponse>('/api/preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  clearPreviews: (maxAgeSeconds = 0) =>
    request<{ ok: boolean; removed: number }>(
      `/api/preview?max_age_seconds=${maxAgeSeconds}`,
      { method: 'DELETE' },
    ),
  analyze: (payload: { text: string; language?: string }) =>
    request<import('./types').AnalyzeResponse>('/api/analyze', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  runs: () => request<{ ok: true; runs: Run[] }>('/api/runs'),
  run: (id: string) => request<{ ok: true; run: Run; reviews: Review[] }>(`/api/runs/${id}`),
  recordings: () => request<{ ok: true; recordings: Recording[] }>('/api/recordings'),
  uploadRecording: (form: FormData) =>
    request<{ ok: true; recording: Recording }>('/api/recordings', {
      method: 'POST',
      body: form,
    }),

  // Settings, keys, cost
  secrets: () => request<SecretsStatus>('/api/secrets'),
  setSecrets: (values: Record<string, string>) =>
    request<SecretsStatus>('/api/secrets', {
      method: 'POST',
      body: JSON.stringify({ values }),
    }),
  clearSecret: (name: string) =>
    request<SecretsStatus>(`/api/secrets/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  settings: () => request<SettingsResponse>('/api/settings'),
  saveSettings: (patch: {
    tier_policy?: Record<string, string>
    price_filter?: Record<string, string>
    budget?: Partial<BudgetLimits>
    storage?: { preferred: 'local' | 'r2' | 's3' | 'auto' }
  }) => request<{ ok: true; changed: string[] }>('/api/settings', { method: 'POST', body: JSON.stringify(patch) }),
  usage: (days = 30) => request<UsageResponse>(`/api/usage?days=${days}`),
  refreshCatalogs: (providers?: string[]) =>
    request<{ ok: true; refreshed: Record<string, unknown> }>('/api/catalog/refresh', {
      method: 'POST',
      body: JSON.stringify(providers ? { providers } : {}),
    }),

  // Sound-check + contributions
  review: (payload: { run_id: string; verdict: string; rating?: number; artifacts?: string[]; note?: string }) =>
    request<{ ok: true; review: Review }>('/api/reviews', { method: 'POST', body: JSON.stringify(payload) }),
  reviews: (runId?: string) =>
    request<{ ok: true; reviews: Review[] }>(`/api/reviews${runId ? `?run_id=${runId}` : ''}`),
  contribute: (form: FormData) =>
    request<{ ok: true; contribution: Contribution }>('/api/contributions', { method: 'POST', body: form }),
  contributions: (status = '') =>
    request<{ ok: true; contributions: Contribution[] }>(`/api/contributions${status ? `?status=${status}` : ''}`),
  setContributionStatus: (id: string, status: string) =>
    request<{ ok: true; contribution: Contribution }>(`/api/contributions/${id}/status`, {
      method: 'POST',
      body: JSON.stringify({ status }),
    }),

  // Piper local voices (official ONNX library; all=true fetches the full
  // multi-language upstream inventory)
  piperVoices: (all = false, refresh = false) =>
    request<PiperVoicesStatus>(
      `/api/piper/voices${all || refresh ? `?all=${all ? 1 : 0}&refresh=${refresh ? 1 : 0}` : ''}`,
    ),
  downloadPiperVoices: (payload: { name?: string; names?: string[] } = {}) =>
    request<PiperDownloadResult>('/api/piper/voices/download', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // zolai-core integration (connectivity, registry, provider settings)
  coreStatus: () => request<CoreStatus>('/api/core/status'),
  coreVoices: () => request<CoreVoicesResponse>('/api/core/voices'),
  coreGenerations: (batchId = '', limit = 50) =>
    request<CoreGenerationsResponse>(
      `/api/core/generations?limit=${limit}${batchId ? `&batch_id=${encodeURIComponent(batchId)}` : ''}`,
    ),
  coreProviders: () => request<CoreProvidersResponse>('/api/core/providers'),
  coreSettings: (payload: { base_url?: string; api_key?: string }) =>
    request<{ ok: true; changed: string[] }>('/api/core/settings', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  coreSync: () =>
    request<CoreSyncResponse>('/api/core/sync', { method: 'POST' }),
  coreLexiconSearch: (q?: string, cursor?: string) =>
    request<CoreLexiconSearchResponse>(
      '/api/core/lexicon/search?q=' +
        encodeURIComponent((q || '').trim()) +
        (cursor ? '&cursor=' + encodeURIComponent(cursor) : ''),
      { method: 'GET' },
    ),
  coreLexiconWord: (word: string) =>
    request<CoreLexiconWordResponse>('/api/core/lexicon/word/' + encodeURIComponent(word), {
      method: 'GET',
    }),
  coreSentences: (q?: string, limit?: number, offset?: number, language?: string) => {
    const params = new URLSearchParams()
    if (q) params.set('q', q)
    if (limit != null) params.set('limit', String(limit))
    if (offset != null) params.set('offset', String(offset))
    if (language) params.set('language', language)
    const qs = params.toString()
    return request<CoreSentencesResponse>('/api/core/sentences' + (qs ? '?' + qs : ''), { method: 'GET' })
  },
  // zolai-core TTS (public /api/v1/tts/* surface, proxied via /api/core/tts/*)
  coreTtsHealth: () =>
    request<{ status: string; engine: string; available_voices: number; gpu_available: boolean; supported_languages: string[]; supported_formats: string[] }>('/api/v1/tts/health'),
  coreTtsVoices: () => request<CoreVoicesResponse>('/api/v1/tts/voices/local'),
  coreTtsSynthesize: (payload: CoreTtsSynthesizeRequest) =>
    request<CoreTtsSynthesizeResponse>('/api/v1/tts/synthesize', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  registerVoice: (payload: {
    voice_key: string
    provider: string
    provider_voice_id: string
    style_default?: string | null
    legal_status?: string
    legal_notes?: string | null
  }) =>
    request<{ ok: true; voice: Record<string, unknown> }>('/api/registry/voices', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  logGenerations: (payload: {
    voice_key: string
    batch_id: string
    model: string
    items: { id?: string; sha256: string; style?: string | null }[]
    source_ref?: string | null
    api_version?: string | null
    manifest_path?: string | null
  }) =>
    request<{ ok: true; batch_id: string; inserted: number; updated: number; errors: number }>(
      '/api/registry/generations',
      { method: 'POST', body: JSON.stringify(payload) },
    ),
}

export const queryKeys = {
  meta: ['meta'] as const,
  health: ['health'] as const,
  providers: ['providers'] as const,
  catalog: (name: string) => ['catalog', name] as const,
  runs: ['runs'] as const,
  recordings: ['recordings'] as const,
  secrets: ['secrets'] as const,
  settings: ['settings'] as const,
  usage: ['usage'] as const,
  reviews: ['reviews'] as const,
  contributions: ['contributions'] as const,
  piperVoices: (all = false) => ['piper-voices', all] as const,
  coreStatus: ['core-status'] as const,
  coreVoices: ['core-voices'] as const,
  coreGenerations: (batchId = '') => ['core-generations', batchId] as const,
  coreProviders: ['core-providers'] as const,
  styles: (provider = '') => ['styles', provider] as const,
  coreLexiconSearch: (q?: string, cursor?: string) => ['core-lexicon-search', q, cursor] as const,
  coreLexiconWord: (word: string) => ['core-lexicon-word', word] as const,
  coreSentences: (q?: string, limit?: number, offset?: number, language?: string) => ['core-sentences', q, limit, offset, language] as const,
  coreTtsHealth: ['core-tts-health'] as const,
  coreTtsVoices: ['core-tts-voices'] as const,
  coreTtsSynthesize: ['core-tts-synthesize'] as const,
}


/** Format helpers shared by the studio panels. */
export function formatBytes(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} kB`
  return `${(value / 1024 / 1024).toFixed(2)} MB`
}

/** USD display. `null` means unknown, which is not the same as zero. */
export function money(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'unknown'
  return value === 0 ? '$0.00' : `$${value.toFixed(value < 0.01 ? 6 : 4)}`
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return '—'
  if (seconds < 60) return `${seconds.toFixed(2)} s`
  const mins = Math.floor(seconds / 60)
  return `${mins}m ${(seconds - mins * 60).toFixed(0)}s`
}
