export interface LanguageOption {
  code: string
  label: string
  status: string
}

/** One provider's published rate-limit / quota note, with source and as-of date. */
export interface ProviderLimitNote {
  note?: string
  source?: string
  as_of?: string
  [key: string]: unknown
}

export interface HealthResponse {
  ok: true
  time: string
  service: string
  version: string
  providers: string[]
  store: string
  database: DatabaseInfo
  storage: StorageInfo
  frontend_built: boolean
}

export interface MetaResponse {
  ok: true
  version: string
  languages: LanguageOption[]
  default_language: string
  max_text: number
  audio_extensions: string[]
  recording_mimes: string[]
  frontend_built: boolean
  providers: ProviderInfo[]
  models: ModelRecord[]
  voices: VoiceRecord[]
  limits: {
    provider_limits: Record<string, Record<string, ProviderLimitNote>>
    model_text_limits: Record<string, number>
  }
  storage: StorageInfo
  database: DatabaseInfo
  counts: Record<string, number>
  generated_at: string
}

export interface ProviderInfo {
  name: string
  label: string
  voice_kind: 'path' | 'name'
  hosted: boolean
  note?: string
  key_envs?: string[]
  key_present: boolean
  tier_policy?: string
}

export interface ModelInfo {
  id: string
  name: string
  voices: string[]
  formats: string[]
  tier: string
  limits: Record<string, unknown>
  pricing?: Record<string, unknown>
  context_length?: number | null
  description?: string
}

export interface Catalog {
  provider: string
  models: string[]
  model_infos: ModelInfo[]
  voices: string[]
  formats: string[]
  source: string
  error: string | null
  key_env: string | null
  key_present: boolean
  tier_filter: string
  tier_policy: string
  price_filter?: string
  price_policy?: string
  details?: Record<string, unknown>
}

/** A model row as persisted in the database (list shape). */
export interface ModelRecord {
  provider_name: string
  slug: string
  title: string
  tier: string
  formats: string[]
  pricing: Record<string, unknown>
  source: string
  updated_at: string
}

export interface VoiceRecord {
  id: string
  provider_name: string
  model_slug: string
  slug: string
  label: string
  origin: string
  path: string | null
  preview_key: string | null
  contributed: boolean
}

export interface Estimate {
  provider: string
  model: string
  tier: string
  characters: number
  estimated_usd: number | null
  basis: string
}

export interface Run {
  id: string
  ok: boolean
  provider: string
  voice: string
  language: string
  model?: string | null
  tier?: string
  format?: string
  audio_url?: string
  out_path?: string
  object_key?: string | null
  storage_backend?: string
  bytes?: number | null
  elapsed_seconds?: number | null
  duration_seconds?: number | null
  characters?: number | null
  cost_usd?: number | null
  created_at: string
  error?: string | null
  text?: string
  metadata?: Record<string, unknown>
}

export interface Recording {
  id: string
  saved_path?: string
  local_path?: string | null
  audio_url: string
  mime: string
  format: string
  bytes: number
  duration_seconds?: number | null
  created_at: string
  source: string
  provider: string
  model: string
  voice: string
  note: string
  storage_backend: string
  object_key: string
}

export interface Contribution {
  id: string
  recording_id: string
  speaker_alias: string
  consent: boolean
  license: string
  language: string
  prompt: string
  mic_device: string
  note: string
  status: 'new' | 'reviewing' | 'accepted' | 'rejected'
  audio_url: string
  saved_path?: string
  bytes: number
  format: string
  duration_seconds?: number | null
  created_at: string
}

export interface Review {
  id: string
  run_id: string
  verdict: 'pass' | 'maybe' | 'fail'
  rating: number | null
  artifacts: string[]
  note: string
  reviewer: string
  created_at: string
}

export interface BudgetLimits {
  daily_usd: number
  monthly_usd: number
  free_only: boolean
}

export interface Gate {
  allowed: boolean
  reasons: string[]
  planned_usd: number | null
  spent_today_usd?: number
  spent_month_usd?: number
  limits: BudgetLimits
}

export interface SynthesizeRequest {
  provider: string
  text: string
  language: string
  voice: string
  model?: string | null
  response_format?: string | null
  base_url?: string | null
  out_name?: string | null
  dry_run: boolean
  note?: string
  /** English-voice Zolai bridge: auto | on | off (piper) / auto | respell | off (hosted). */
  bridge?: string | null
  /** Tone approximation for the bridge: off | stress. */
  tone?: string | null
}

export interface SynthesizeResponse {
  ok: boolean
  dry_run?: boolean
  plan?: Record<string, unknown>
  run?: Run
  estimate?: Estimate
  budget?: Gate
  error?: string
  reasons?: string[]
}

export interface SecretState {
  present: boolean
  source: 'session' | 'environment' | 'missing'
  hint: string
}

export interface SecretsStatus {
  ok?: boolean
  secrets: Record<string, SecretState>
  session_count: number
}

export interface DatabaseInfo {
  dialect: string
  url: string
  sqlite_path: string | null
}

export interface StorageInfo {
  ok?: boolean
  preferred: string
  active: string
  local: { backend: string; root?: string; bytes_used?: number }
  r2: {
    backend: string
    bucket: string
    endpoint: string
    configured: boolean
    account_id_masked?: string
    access_key_masked?: string
  }
}

export interface SettingsResponse {
  ok: true
  tier_policy: Record<string, string>
  price_filter?: Record<string, string>
  budget: BudgetLimits
  storage: StorageInfo
  database: DatabaseInfo
}

export interface UsageProviderRow {
  provider: string
  model?: string
  model_slug?: string
  tier: string
  calls: number
  characters: number
  audio_seconds?: number
  cost_usd: number
  /** Paid calls with no published price — spend here is a floor, not zero. */
  unpriced?: number
  unpriced_calls: number
}

export interface UsageModelRow {
  provider: string
  model: string
  model_slug?: string
  tier?: string
  calls: number
  characters: number
  audio_seconds?: number
  cost_usd: number
  unpriced?: number
  unpriced_calls: number
}

export interface UsageResponse {
  ok: true
  window_days?: number
  days?: number
  since?: string
  calls?: number
  characters?: number
  audio_seconds?: number
  total_usd?: number | null
  unpriced?: number
  totals: {
    calls: number
    characters: number
    audio_seconds: number
    cost_usd: number
    priced_usd?: number
    unpriced_calls: number
  }
  by_provider: UsageProviderRow[]
  by_model: UsageModelRow[]
  budget: BudgetLimits
  spend_today_usd: number
  spend_month_usd: number
  generated_at?: string
}

export interface PiperVoiceLocal {
  path: string
  bytes: number
  language?: string | null
  sample_rate?: number | null
  num_speakers?: number | null
}

export interface PiperVoice {
  name: string
  locale: string
  lang: string
  speaker: string
  quality: string
  approx_bytes: number
  tier: string
  limit_note: string
  upstream: string
  installed: boolean
  installed_path?: string | null
  local: PiperVoiceLocal | null
}

export interface PiperVoicesStatus {
  ok: boolean
  voices_dir: string
  upstream: string
  upstream_as_of: string
  tedim_note: string
  default_set: string[]
  voices: PiperVoice[]
  installed_count: number
  total_count: number
  languages?: string[]
  inventory_source?: string
  inventory_fetched_at?: number
}

export interface PiperDownloadResult {
  ok: boolean
  all_ok?: boolean
  voice?: string
  downloaded?: Record<string, number>
  skipped?: string
  error?: string
  local?: PiperVoiceLocal | null
  status?: PiperVoicesStatus
  results?: PiperDownloadResult[]
}

// ---------------------------------------------------------------- zolai-core

export interface CoreStatus {
  ok: true
  core: {
    base_url: string
    key_present: boolean
    reachable: boolean
    health: Record<string, string | number | boolean | null> | null
    health_error: string | null
    registry: { ok: boolean; count: number; error: string | null }
    providers: { ok: boolean; count: number; error: string | null }
  }
  registry: {
    ok: boolean
    path: string | null
    error?: string | null
    voices?: { total: number; active: number; verified: number }
    generations?: { total: number; batches: number }
  }
  overrides: Record<string, Record<string, string | number | boolean>>
}

export interface CoreVoice {
  voice_key: string
  provider: string
  provider_voice_id: string
  style_default: string | null
  is_active: boolean
  legal_status: string
  legal_notes: string | null
  publishable: boolean
}

export interface CoreVoicesResponse {
  ok: true
  count: number
  voices: CoreVoice[]
}

export interface CoreTtsSynthesizeRequest {
  text: string
  voice?: string
  language?: string
  speed?: number
  format?: string
}

export interface CoreTtsSynthesizeResponse {
  success: boolean
  audio_url?: string
  duration_seconds?: number
  voice: string
  language: string
  error?: string
}

export interface CoreGeneration {
  id: number
  voice_id: number
  batch_id: string
  input_sha256: string
  source_ref: string | null
  model: string
  api_version: string | null
  style: string | null
  manifest_path: string | null
  created_at: string
}

export interface CoreGenerationsResponse {
  ok: true
  count: number
  generations: CoreGeneration[]
}

export interface CoreProviderRow {
  provider: string
  core_managed: boolean
  catalog_id: string | null
  base_url: string | null
  selected_model: string | null
  tier: string | null
  enabled: boolean | null
}

export interface CoreProvidersResponse {
  ok: true
  providers: CoreProviderRow[]
  count: number
}

export interface CoreSyncResponse {
  ok: true
  overrides: Record<string, Record<string, string | number | boolean>>
  synced_at: string
}

/* ---------- Playground (ephemeral preview + styles) ---------- */

export interface StylePreset {
  id: string
  label: string
  description?: string
  params?: Record<string, unknown>
}

export interface ParamRange {
  min: number
  max: number
  step: number
  default: number
}

export interface StyleCapabilities {
  provider: string
  params: Record<string, ParamRange>
  passthrough: boolean
  text_transform: boolean
  writable: boolean
}

export interface StylesResponse {
  ok: boolean
  provider?: string
  presets?: StylePreset[]
  capabilities?: StyleCapabilities
  providers?: Record<string, { presets: StylePreset[]; capabilities: StyleCapabilities }>
}

export interface PreviewRequest {
  text: string
  provider: string
  voice: string
  model?: string | null
  language?: string
  style?: string | null
  params?: Record<string, unknown>
  bridge?: string
  tone?: string
  response_format?: string
}

export interface PreviewResponse {
  ok: boolean
  preview_id?: string
  audio_url?: string
  cached?: boolean
  elapsed_seconds?: number
  provider?: string
  voice?: string
  style?: string | null
  params?: Record<string, unknown>
  bytes?: number
  duration_seconds?: number | null
  runtime?: string | null
  synthesis_seconds?: number | null
  error?: string
}

export interface AnalyzeResponse {
  ok: boolean
  original: string
  normalized: string
  changed: boolean
  provenance: string[]
  language: string
  graphemes: string
  phonemes: string
  phoneme_error?: string | null
  vowels_found: string[]
  vowel_reference: Record<string, { name: string; example: string }>
  digraphs_found: string[]
  tone_marks_found: string[]
  char_count: number
  word_count: number
}

/* ---------- Core lexicon / sentences for TTS playground ---------- */

export interface CoreLexiconItem {
  id?: string | number
  headword?: string
  word?: string
  definition?: string
  gloss?: string
  english?: string
  pos?: string
  part_of_speech?: string
  source_language?: string
  target_language?: string
  examples?: string[] | Array<{ text?: string; translation?: string }>
  [key: string]: unknown
}

export interface CoreLexiconSearchResponse {
  items: CoreLexiconItem[]
  count?: number
  total?: number
  query?: string
  next_cursor?: string | null
  source?: string
}

export interface CoreLexiconWordResponse {
  headword?: string
  word?: string
  definition?: string
  gloss?: string
  english?: string
  pos?: string
  part_of_speech?: string
  senses?: Array<{ definition?: string; gloss?: string; examples?: string[] }>
  examples?: string[] | Array<{ text?: string; translation?: string }>
  [key: string]: unknown
}

export interface CoreSentenceItem {
  id?: string | number
  text: string
  translation?: string | null
  source?: string | null
  language?: string | null
  [key: string]: unknown
}

export interface CoreSentencesResponse {
  items: CoreSentenceItem[]
  count?: number
  total?: number
  source?: string
}
