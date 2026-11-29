import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import {
  Alert,
  AlertDescription,
  AlertTitle,
} from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { ScrollArea } from '@/components/ui/scroll-area'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

import { Spinner } from '@/components/ui/spinner'
import { Switch } from '@/components/ui/switch'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { HistoryPanel } from '@/features/studio/history-panel'
import { PiperVoicesPanel } from '@/features/studio/piper-voices-panel'
import { Textarea } from '@/components/ui/textarea'
import { Toaster } from '@/components/ui/sonner'
import {
  AudioPlayer,
  AudioPlayerControlBar,
  AudioPlayerDurationDisplay,
  AudioPlayerElement,
  AudioPlayerPlayButton,
  AudioPlayerTimeDisplay,
  AudioPlayerTimeRange,
} from '@/components/ai-elements/audio-player'
import { AudioLines, BadgeCheck, Mic, Settings, Sparkles, Square, Volume2, Wallet } from 'lucide-react'

import { api, formatDuration, money, queryKeys } from '@/lib/api'
import {
  useCatalogsQueries,
  useDownloadPiperVoicesMutation,
  useHealthQuery,
  useMetaQuery,
  usePiperVoicesQuery,
  useRefreshPiperInventoryMutation,
  useProvidersQuery,
  useRecordingsQuery,
  useRunsQuery,
  useSynthesizeMutation,
  useUploadRecordingMutation,
} from '@/hooks/use-api'
import { CostPanel } from '@/features/studio/cost-panel'
import { ContributePanel } from '@/features/studio/contribute-panel'
import { PlaygroundPanel } from '@/features/studio/playground-panel'
import { ReviewPanel } from '@/features/studio/review-panel'
import { SettingsPanel } from '@/features/studio/settings-panel'
import { ThemeToggle } from '@/components/theme-toggle'
import type { Catalog, SynthesizeResponse } from '@/lib/types'
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarSeparator,
  SidebarTrigger,
} from '@/components/ui/sidebar'
import { TooltipProvider } from '@/components/ui/tooltip'

const CUSTOM = '__custom__'
const STUDIO_STORAGE_KEY = 'zolai-tts-studio-v1'

const DEFAULT_LANGUAGES: { code: string; label: string }[] = [
  { code: 'ted', label: 'Tedim' },
  { code: 'zolai', label: 'Zolai' },
  { code: 'zomi', label: 'Zomi' },
  { code: 'en', label: 'English' },
]

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="font-medium">{children}</dd>
    </div>
  )
}

type StudioSettings = {
  provider: string
  language: string
  model: string
  voice: string
  format: string
  baseUrl: string
  customModel: string
  customVoice: string
  dryRun: boolean
  bridge: string
  tone: string
}

function loadStudioSettings(): Partial<StudioSettings> {
  try {
    const raw = localStorage.getItem(STUDIO_STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as Partial<StudioSettings>
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return {}
  }
}

/** Label/value pair for the language selector. */
function StudioView() {
  const [initialSettings] = useState(loadStudioSettings)
  const [provider, setProvider] = useState(() => initialSettings.provider ?? '')
  const [language, setLanguage] = useState(() => initialSettings.language ?? 'zom_Latn')
  const [model, setModel] = useState(() => initialSettings.model ?? '')
  const [voice, setVoice] = useState(() => initialSettings.voice ?? '')
  const [format, setFormat] = useState<string>(() => initialSettings.format ?? 'wav')
  const [baseUrl, setBaseUrl] = useState(() => initialSettings.baseUrl ?? '')
  const [customModel, setCustomModel] = useState(() => initialSettings.customModel ?? '')
  const [customVoice, setCustomVoice] = useState(() => initialSettings.customVoice ?? '')
  // Default demo text is an attested Bible verse ("Jesus wept." — JHN 11:35, from
  // data/zolai.db bible_verses), so the first thing synthesized is real Zolai.
  const [text, setText] = useState('Tua ciangin Jesuh zong a kap hi.')
  const [dryRun, setDryRun] = useState(() => initialSettings.dryRun ?? true)
  const [bridge, setBridge] = useState(() => initialSettings.bridge ?? 'auto')
  const [tone, setTone] = useState(() => initialSettings.tone ?? 'off')
  const [piperFullLibrary, setPiperFullLibrary] = useState(false)
  const [historyRefreshing, setHistoryRefreshing] = useState(false)
  const [result, setResult] = useState<SynthesizeResponse | null>(null)
  const [note, setNote] = useState('')
  const lastProvider = useRef('')
  const queryClient = useQueryClient()

  useEffect(() => {
    try {
      const payload: StudioSettings = {
        provider,
        language,
        model,
        voice,
        format,
        baseUrl,
        customModel,
        customVoice,
        dryRun,
        bridge,
        tone,
      }
      localStorage.setItem(STUDIO_STORAGE_KEY, JSON.stringify(payload))
    } catch {
      // ignore storage failures
    }
  }, [provider, language, model, voice, format, baseUrl, customModel, customVoice, dryRun, bridge, tone])

  const providersQuery = useProvidersQuery()
  const providers = providersQuery.data?.providers ?? []
  const metaQuery = useMetaQuery()
  const languageOptions = metaQuery.data?.languages?.length
    ? metaQuery.data.languages.map((item) => ({ code: item.code, label: item.label }))
    : DEFAULT_LANGUAGES
  useEffect(() => {
    if (!providers.length) return
    setProvider((current) =>
      providers.some((item) => item.name === current)
        ? current
        // Piper first: it works out of the box (installed voices + IPA bridge).
        // MMS needs the heavy torch stack, so never default to it.
        : (providers.find((item) => item.name === 'piper')?.name ??
          providers.find((item) => !item.hosted)?.name ??
          providers[0].name),
    )
  }, [providers])

  const catalogQueries = useCatalogsQueries(providers.map((item) => item.name))
  const catalogs = Object.fromEntries(
    catalogQueries.flatMap((query) => {
      const catalog = query.data?.catalog
      return catalog ? [[catalog.provider, catalog] as const] : []
    }),
  ) as Record<string, Catalog>

  // A local engine whose catalog reports it is not installed (MMS without the
  // torch stack) is a dead end for a fresh visitor — fall back to Piper, which
  // works with installed voices + the IPA bridge. An explicit user choice of
  // MMS on a machine where it IS installed never hits this (no catalog error).
  useEffect(() => {
    if (provider !== 'mms') return
    const err = catalogs.mms?.error
    if (err && /not installed/i.test(err) && providers.some((item) => item.name === 'piper')) {
      setProvider('piper')
    }
  }, [provider, catalogs, providers])

  const runsQuery = useRunsQuery()
  const recordingsQuery = useRecordingsQuery()
  const piperVoicesQuery = usePiperVoicesQuery(provider === 'piper', piperFullLibrary)
  const refreshPiperInventory = useRefreshPiperInventoryMutation()
  const downloadPiperMutation = useDownloadPiperVoicesMutation({
    onSuccess: (data) => {
      const allOk = data.all_ok ?? data.ok
      if (allOk) toast.success('Piper voices updated')
      else toast.warning('Some Piper voices failed to download')
      void queryClient.invalidateQueries({ queryKey: queryKeys.catalog('piper') })
    },
    onError: (err) => toast.error(err.message),
  })
  const [downloadingPiper, setDownloadingPiper] = useState<string | null>(null)
  const [previewingKey, setPreviewingKey] = useState<string | null>(null)
  const previewAudioRef = useRef<HTMLAudioElement | null>(null)

  const previewVoice = async (previewKey: string, voiceId: string, providerName = provider, lang = language) => {
    if (previewingKey === previewKey) {
      previewAudioRef.current?.pause()
      previewAudioRef.current = null
      setPreviewingKey(null)
      return
    }
    previewAudioRef.current?.pause()
    setPreviewingKey(previewKey)
    try {
      const sample =
        lang === 'en'
          ? 'Hello. This is a short voice preview.'
          : 'Lungdam. Hih pen awging etna nam khat ahi hi.'
      const response = await api.synthesize({
        text: sample,
        provider: providerName,
        model: model || null,
        voice: voiceId,
        language: lang || 'ted',
        response_format: 'mp3',
        dry_run: false,
      })
      const audioUrl = response.run?.audio_url
      if (!audioUrl) throw new Error('No audio URL returned')
      const audio = new Audio(audioUrl)
      previewAudioRef.current = audio
      audio.onended = () => {
        setPreviewingKey((current) => (current === previewKey ? null : current))
      }
      audio.onerror = () => {
        setPreviewingKey((current) => (current === previewKey ? null : current))
        toast.error('Could not play voice preview')
      }
      await audio.play()
    } catch (err) {
      setPreviewingKey((current) => (current === previewKey ? null : current))
      toast.error(err instanceof Error ? err.message : 'Voice preview failed')
    }
  }

  const activeProvider = providers.find((item) => item.name === provider)
  const catalog = catalogs[provider]
  const modelInfo = catalog?.model_infos.find((item) => item.id === model)
  const voices =
    provider === 'piper'
      ? (catalog?.voices ?? [])
      : modelInfo?.voices.length
        ? modelInfo.voices
        : (catalog?.voices ?? [])
  const formats = modelInfo?.formats.length ? modelInfo.formats : (catalog?.formats ?? ['wav'])
  const error = providersQuery.error instanceof Error ? providersQuery.error.message : ''
  const synthMutation = useSynthesizeMutation({
    onSuccess: (response) => {
      setResult(response)
      toast.success(response.dry_run ? 'Dry run ready' : 'Synthesis complete')
    },
    onError: (cause) => {
      toast.error(cause instanceof Error ? cause.message : String(cause))
    },
  })

  const uploadMutation = useUploadRecordingMutation({
    onSuccess: () => {
      toast.success('Recording saved locally')
      setNote('')
    },
    onError: (cause) => {
      toast.error(cause instanceof Error ? cause.message : String(cause))
    },
  })

  const busy = synthMutation.isPending || uploadMutation.isPending
  const runs = runsQuery.data?.runs ?? []
  const recordings = recordingsQuery.data?.recordings ?? []

  useEffect(() => {
    if (!catalog) return
    if (lastProvider.current !== provider) {
      lastProvider.current = provider
      const preferred = ['fish-audio/s2.1-pro-free:free', 'heygen/heygen-voice-1-turbo:free']
      setModel(preferred.find((id) => catalog.models.includes(id)) ?? catalog.models[0] ?? '')
      setVoice(catalog.voices[0] ?? '')
      setFormat(catalog.formats[0] ?? 'wav')
      setBaseUrl(provider === 'openrouter' ? 'https://openrouter.ai/api/v1' : '')
      setCustomModel('')
      setCustomVoice('')
      return
    }
    // Same provider: fill empty selections when catalog gains options (e.g. Piper download).
    setModel((current) => current && (current === CUSTOM || catalog.models.includes(current)) ? current : (catalog.models[0] ?? ''))
    setVoice((current) => current && (current === CUSTOM || catalog.voices.includes(current)) ? current : (catalog.voices[0] ?? ''))
    setFormat((current) => current && catalog.formats.includes(current) ? current : (catalog.formats[0] ?? 'wav'))
  }, [provider, catalog])

  function onModelChange(value: string) {
    setModel(value)
    if (value === CUSTOM) return
    const info = catalog?.model_infos.find((item) => item.id === value)
    setVoice(info?.voices[0] ?? catalog?.voices[0] ?? '')
    setFormat(info?.formats[0] ?? catalog?.formats[0] ?? 'wav')
  }

  async function onPiperDownload(names: string[]) {
    const key =
      names.length === 0
        ? '__default__'
        : names.length === 1
          ? names[0]
          : `bulk:${names.length}`
    setDownloadingPiper(key)
    try {
      await downloadPiperMutation.mutateAsync(names.length ? { names } : {})
    } finally {
      setDownloadingPiper(null)
    }
  }

  async function onSynthesize() {
    if (!text.trim()) {
      toast.error('Text is required.')
      return
    }
    const selectedVoice = customVoice || voice
    const selectedModel = customModel || model || null
    if (provider === 'piper' && !selectedVoice) {
      toast.error('Select a Piper voice before synthesizing.')
      return
    }
    try {
      await synthMutation.mutateAsync({
        provider,
        text,
        language,
        voice: selectedVoice,
        model: selectedModel,
        response_format: format,
        base_url: baseUrl || null,
        dry_run: dryRun,
        bridge,
        tone: provider === 'piper' ? tone : 'off',
        note: note || undefined,
      })
    } catch {
      // onError handler reports the failure
    }
  }

  async function onRefresh() {
    try {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.providers }),
        ...providers.map((item) =>
          queryClient.refetchQueries({ queryKey: queryKeys.catalog(item.name) }),
        ),
        queryClient.invalidateQueries({ queryKey: queryKeys.runs }),
        queryClient.invalidateQueries({ queryKey: queryKeys.recordings }),
      ])
      toast.success('Catalogs refreshed')
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : String(cause))
    }
  }

  async function onHistoryRefresh() {
    setHistoryRefreshing(true)
    try {
      await Promise.all([runsQuery.refetch(), recordingsQuery.refetch()])
      toast.success('History refreshed')
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setHistoryRefreshing(false)
    }
  }

  async function onUpload(file: File, noteText?: string) {
    const body = new FormData()
    body.append('file', file)
    body.append('provider', provider)
    body.append('model', customModel || model)
    body.append('voice', customVoice || voice)
    if (noteText) body.append('note', noteText)
    await uploadMutation.mutateAsync(body)
  }

  return (
    <div className="flex flex-col gap-6">
      {error ? (
        <Alert variant="destructive">
          <AlertTitle>Cannot reach the API</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <Card>
          <CardHeader>
            <CardTitle>Synthesize</CardTitle>
            <CardDescription>
              Dry run builds a safe request plan. Real synthesis needs a voice and, for
              hosted providers, an env API key.
            </CardDescription>
            <CardAction>
              <Button variant="outline" size="sm" onClick={() => void onRefresh()} disabled={busy}>
                Refresh all
              </Button>
            </CardAction>
          </CardHeader>
          <CardContent>
            <FieldGroup>
              <Field>
                <FieldLabel htmlFor="tts-text">Text</FieldLabel>
                <Textarea
                  id="tts-text"
                  value={text}
                  onChange={(event) => setText(event.target.value)}
                  placeholder="Enter Tedim/Zolai/Zomi or English text…"
                  rows={4}
                />
                <FieldDescription>Up to 8000 characters per request.</FieldDescription>
              </Field>
              <div className="grid gap-4 md:grid-cols-2">
                <Field>
                  <FieldLabel htmlFor="tts-provider">Provider</FieldLabel>
                  <Select value={provider} onValueChange={setProvider}>
                    <SelectTrigger id="tts-provider">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        {providers.map((item) => (
                          <SelectItem key={item.name} value={item.name}>
                            {item.label}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                </Field>
                <Field>
                  <FieldLabel htmlFor="tts-language">Language</FieldLabel>
                  <Select
                    value={languageOptions.some((item) => item.code === language) ? language : CUSTOM}
                    onValueChange={(v) => {
                      if (v) setLanguage(v === CUSTOM ? '' : v)
                    }}
                  >
                    <SelectTrigger id="tts-language">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        {languageOptions.map((item) => (
                          <SelectItem key={item.code} value={item.code}>
                            {item.label} ({item.code})
                          </SelectItem>
                        ))}
                        <SelectItem value={CUSTOM}>Custom…</SelectItem>
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                  {!languageOptions.some((item) => item.code === language) && (
                    <Input
                      placeholder="language code (e.g. ctd, my, en)"
                      value={language}
                      onChange={(e) => setLanguage(e.target.value)}
                    />
                  )}
                </Field>
              </div>

              <Field>
                <FieldLabel htmlFor="tts-model">Model</FieldLabel>
                <Select value={model || undefined} onValueChange={onModelChange}>
                  <SelectTrigger id="tts-model">
                    <SelectValue placeholder="Select a model" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {(catalog?.models ?? []).map((id) => (
                        <SelectItem key={id} value={id}>
                          {catalog?.model_infos.find((info) => info.id === id)?.name || id}
                        </SelectItem>
                      ))}
                      <SelectItem value={CUSTOM}>Custom model…</SelectItem>
                    </SelectGroup>
                  </SelectContent>
                </Select>
                {model === CUSTOM ? (
                  <Input
                    aria-label="Custom model id"
                    value={customModel}
                    onChange={(event) => setCustomModel(event.target.value)}
                    placeholder="author/model-id"
                  />
                ) : null}
                <FieldDescription>
                  <span className="flex flex-wrap items-center gap-2">
                    <span>{catalog?.source ? `Source: ${catalog.source}` : 'Waiting for catalog.'}</span>
                    {modelInfo?.tier ? <Badge variant={modelInfo.tier === 'free' ? 'secondary' : 'outline'}>{modelInfo.tier}</Badge> : null}
                    {modelInfo?.context_length ? <span className="text-muted-foreground">ctx {modelInfo.context_length.toLocaleString()}</span> : null}
                  </span>
                  {modelInfo?.pricing && Object.keys(modelInfo.pricing).length > 0 ? (
                    <span className="mt-1 block font-mono text-[11px] text-muted-foreground">
                      {Object.entries(modelInfo.pricing)
                        .filter(([, v]) => v !== null && v !== undefined && v !== '')
                        .map(([k, v]) => `${k}: ${v}`)
                        .join(' · ')}
                    </span>
                  ) : null}
                </FieldDescription>
              </Field>

              <Field>
                <FieldLabel htmlFor="tts-voice">
                  {activeProvider?.voice_kind === 'path' ? 'Voice model path (.onnx)' : 'Voice'}
                </FieldLabel>
                <div className="flex gap-2">
                  <Select
                    value={voice || undefined}
                    onValueChange={(value) => {
                      setVoice(value)
                      if (provider === 'piper' && value !== CUSTOM) {
                        setModel(value)
                      }
                    }}
                  >
                    <SelectTrigger id="tts-voice" className="flex-1">
                      <SelectValue placeholder="Select a voice" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        {voices.map((id) => (
                          <SelectItem key={id} value={id}>
                            {id}
                          </SelectItem>
                        ))}
                        <SelectItem value={CUSTOM}>Custom voice…</SelectItem>
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                  <Button
                    type="button"
                    variant="outline"
                    size="icon"
                    className="shrink-0"
                    title={previewingKey === `main:${provider}:${voice}` ? 'Stop preview' : 'Preview selected voice'}
                    disabled={!voice || voice === CUSTOM}
                    onClick={() => void previewVoice(`main:${provider}:${voice}`, voice)}
                  >
                    {previewingKey === `main:${provider}:${voice}` ? (
                      <Square className="size-4" />
                    ) : (
                      <Volume2 className="size-4" />
                    )}
                  </Button>
                </div>
                {voice === CUSTOM ? (
                  <Input
                    aria-label="Custom voice"
                    value={customVoice}
                    onChange={(event) => setCustomVoice(event.target.value)}
                    placeholder={
                      activeProvider?.voice_kind === 'path'
                        ? '/path/to/voice.onnx'
                        : 'voice id'
                    }
                  />
                ) : null}
              </Field>

              {provider === 'piper' ? (
                <Field>
                  <FieldLabel>Piper local voices</FieldLabel>
                  <PiperVoicesPanel
                    data={piperVoicesQuery.data}
                    isLoading={piperVoicesQuery.isLoading}
                    isFetching={piperVoicesQuery.isFetching}
                    fullLibrary={piperFullLibrary}
                    onToggleFullLibrary={setPiperFullLibrary}
                    onRefresh={() => void piperVoicesQuery.refetch()}
                    onRefreshInventory={() => refreshPiperInventory.mutate(piperFullLibrary)}
                    onDownload={(names) => void onPiperDownload(names)}
                    downloadingKey={downloadingPiper}
                    selectedVoice={voice}
                    onPickVoice={(name) => {
                      setVoice(name)
                      setModel(name)
                    }}
                    onPreview={(v) =>
                      void previewVoice(
                        `piper:${v.name}`,
                        v.installed_path ?? v.local?.path ?? v.name,
                        'piper',
                        language,
                      )
                    }
                    previewingKey={previewingKey}
                  />
                </Field>
              ) : null}

              <div className="grid gap-4 md:grid-cols-2">
                <Field>
                  <FieldLabel htmlFor="tts-format">Response format</FieldLabel>
                  <Select value={format || undefined} onValueChange={setFormat}>
                    <SelectTrigger id="tts-format">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        {formats.map((id) => (
                          <SelectItem key={id} value={id}>
                            {id}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                </Field>
                <Field>
                  <FieldLabel htmlFor="tts-bridge">Zolai bridge</FieldLabel>
                  <Select value={bridge} onValueChange={setBridge}>
                    <SelectTrigger id="tts-bridge">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        <SelectItem value="auto">
                          {provider === 'piper' ? 'Auto (IPA for English voices)' : 'Auto (verbatim)'}
                        </SelectItem>
                        {provider === 'piper' ? (
                          <>
                            <SelectItem value="on">IPA phonemes (on)</SelectItem>
                            <SelectItem value="off">Off (raw text)</SelectItem>
                          </>
                        ) : (
                          <>
                            <SelectItem value="respell">Respell (English-style)</SelectItem>
                            <SelectItem value="off">Off (verbatim)</SelectItem>
                          </>
                        )}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                </Field>
                {provider === 'piper' && bridge !== 'off' ? (
                  <Field>
                    <FieldLabel htmlFor="tts-tone" className="flex items-center gap-2 font-normal">
                      <Switch
                        id="tts-tone"
                        checked={tone === 'stress'}
                        onCheckedChange={(checked) => setTone(checked ? 'stress' : 'off')}
                      />
                      Tone ≈ stress
                    </FieldLabel>
                  </Field>
                ) : null}
                {activeProvider?.hosted && provider === 'openrouter' ? (
                  <Field>
                    <FieldLabel htmlFor="tts-base-url">Base URL</FieldLabel>
                    <Input
                      id="tts-base-url"
                      value={baseUrl}
                      onChange={(event) => setBaseUrl(event.target.value)}
                      placeholder="https://openrouter.ai/api/v1"
                    />
                  </Field>
                ) : null}
              </div>
            </FieldGroup>
          </CardContent>
          <CardFooter className="flex flex-wrap items-center gap-3">
            <Button onClick={() => void onSynthesize()} disabled={busy}>
              {busy ? <Spinner /> : null}
              {dryRun ? 'Build plan' : 'Synthesize'}
            </Button>
            <FieldLabel htmlFor="tts-dry-run" className="flex items-center gap-2 font-normal">
              <Switch
                id="tts-dry-run"
                checked={dryRun}
                onCheckedChange={(checked) => setDryRun(Boolean(checked))}
              />
              Dry run
            </FieldLabel>
            {activeProvider ? (
              <Badge variant={activeProvider.key_present ? 'secondary' : 'outline'}>
                {activeProvider.hosted
                  ? `Env key ${activeProvider.key_present ? 'set' : 'not set'}`
                  : 'Local provider'}
              </Badge>
            ) : null}
          </CardFooter>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Result</CardTitle>
            <CardDescription>
              {result?.dry_run ? 'Dry-run request plan (redacted).' : 'Latest synthesis output.'}
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            {result?.run?.audio_url ? (
              <AudioPlayer>
                <AudioPlayerElement src={result.run.audio_url} preload="metadata" />
                <AudioPlayerControlBar>
                  <AudioPlayerPlayButton />
                  <AudioPlayerTimeRange />
                  <AudioPlayerTimeDisplay />
                  <AudioPlayerDurationDisplay />
                </AudioPlayerControlBar>
              </AudioPlayer>
            ) : null}
            {result?.error ? (
              <Alert variant="destructive">
                <AlertTitle>Synthesis failed</AlertTitle>
                <AlertDescription>{result.error}</AlertDescription>
              </Alert>
            ) : null}
            {result?.reasons?.length ? (
              <Alert variant="destructive">
                <AlertTitle>Blocked before the call</AlertTitle>
                <AlertDescription>
                  <ul className="list-disc pl-4">
                    {result.reasons.map((reason) => (
                      <li key={reason}>{reason}</li>
                    ))}
                  </ul>
                </AlertDescription>
              </Alert>
            ) : null}
            {result?.run || result?.estimate ? (
              <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs sm:grid-cols-3">
                {result.run ? (
                  <Fact label="Provider">
                    {result.run.provider}
                    {result.run.model ? ` · ${result.run.model}` : ''}
                  </Fact>
                ) : null}
                {result.run ? (
                  <Fact label="Tier">
                    <Badge variant="outline">{result.run.tier ?? 'unknown'}</Badge>
                  </Fact>
                ) : null}
                {result.run ? <Fact label="Format">{result.run.format ?? '—'}</Fact> : null}
                {result.run && typeof result.run.metadata?.bridge === 'string' ? (
                  <Fact label="Bridge">{String(result.run.metadata.bridge)}</Fact>
                ) : null}
                {result.run ? (
                  <Fact label="Audio">{formatDuration(result.run.duration_seconds)}</Fact>
                ) : null}
                {result.run ? (
                  <Fact label="Stored">{result.run.storage_backend ?? 'local'}</Fact>
                ) : null}
                {result.estimate ? (
                  <Fact label="Estimated cost">
                    {result.estimate.estimated_usd === null
                      ? 'unknown'
                      : money(result.estimate.estimated_usd)}
                  </Fact>
                ) : null}
                {result.budget ? (
                  <Fact label="Budget">
                    {result.budget.allowed ? 'within limits' : 'over limit'}
                  </Fact>
                ) : null}
                {result.estimate ? (
                  <div className="col-span-2 text-muted-foreground sm:col-span-3">
                    {result.estimate.basis}
                  </div>
                ) : null}
              </dl>
            ) : null}
            <details className="text-xs">
              <summary className="cursor-pointer text-muted-foreground">Raw response</summary>
              <ScrollArea className="bg-muted mt-2 max-h-64 rounded-md p-3 text-xs">
                <pre className="whitespace-pre-wrap break-all">
                  {result ? JSON.stringify(result, null, 2) : 'No result yet.'}
                </pre>
              </ScrollArea>
            </details>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Provider catalog</CardTitle>
          <CardDescription>
            Live models, voices and formats per provider. Free-tier terms and quotas vary;
            nothing here is unlimited-free.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Provider</TableHead>
                <TableHead>Models</TableHead>
                <TableHead>Voices</TableHead>
                <TableHead>Formats</TableHead>
                <TableHead>Source</TableHead>
                <TableHead>Env key</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {providers.map((item) => {
                const entry = catalogs[item.name]
                return (
                  <TableRow key={item.name}>
                    <TableCell className="font-medium">{item.name}</TableCell>
                    <TableCell>{entry?.models.length ?? 0}</TableCell>
                    <TableCell>{entry?.voices.length ?? 0}</TableCell>
                    <TableCell>{entry?.formats.length ?? 0}</TableCell>
                    <TableCell className="text-muted-foreground text-xs">
                      {entry?.source ?? 'pending'}
                    </TableCell>
                    <TableCell>
                      {item.hosted ? (item.key_present ? 'set' : 'not set') : 'n/a'}
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
          {Object.values(catalogs).some((entry) => entry.error) ? (
            <Alert className="mt-4">
              <AlertTitle>Catalog warnings</AlertTitle>
              <AlertDescription>
                {Object.values(catalogs)
                  .filter((entry) => entry.error)
                  .map((entry) => `${entry.provider}: ${entry.error}`)
                  .join(' · ')}
              </AlertDescription>
            </Alert>
          ) : null}
        </CardContent>
      </Card>

      <HistoryPanel
        runs={runs}
        recordings={recordings}
        onUpload={onUpload}
        onRefresh={onHistoryRefresh}
        refreshing={historyRefreshing}
      />
    </div>
  )
}

const NAV = [
  { value: 'studio', label: 'Studio', icon: AudioLines },
  { value: 'playground', label: 'Playground', icon: Sparkles },
  { value: 'review', label: 'Sound check', icon: BadgeCheck },
  { value: 'contribute', label: 'Contribute', icon: Mic },
  { value: 'cost', label: 'Cost', icon: Wallet },
  { value: 'settings', label: 'Settings', icon: Settings },
] as const

type View = (typeof NAV)[number]['value']

export default function App() {
  const [view, setView] = useState<View>('studio')
  const meta = useMetaQuery()
  const health = useHealthQuery()
  const providers = meta.data?.providers ?? []

  return (
    <TooltipProvider>
      <SidebarProvider>
        <Sidebar collapsible="icon">
          <SidebarHeader className="gap-3 p-4 group-data-[collapsible=icon]:p-2 group-data-[collapsible=icon]:items-center">
            <div className="flex w-full items-center gap-2 overflow-hidden group-data-[collapsible=icon]:justify-center">
              <div className="bg-primary text-primary-foreground flex size-8 shrink-0 items-center justify-center rounded-lg group-data-[collapsible=icon]:size-9">
                <AudioLines className="size-4 group-data-[collapsible=icon]:size-5" />
              </div>
              <div className="flex min-w-0 flex-col group-data-[collapsible=icon]:hidden">
                <span className="truncate text-sm font-semibold">Zolai TTS</span>
                <span className="text-muted-foreground truncate text-xs">Studio</span>
              </div>
            </div>
          </SidebarHeader>
          <SidebarContent>
            <SidebarGroup>
              <SidebarGroupLabel>Workspace</SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu>
                  {NAV.map((item) => (
                    <SidebarMenuItem key={item.value}>
                      <SidebarMenuButton
                        isActive={view === item.value}
                        tooltip={item.label}
                        onClick={() => setView(item.value)}
                      >
                        <item.icon />
                        <span>{item.label}</span>
                      </SidebarMenuButton>
                    </SidebarMenuItem>
                  ))}
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          </SidebarContent>
          <SidebarSeparator />
          <SidebarFooter className="p-4 text-xs text-muted-foreground group-data-[collapsible=icon]:hidden">
            <p>db: {health.data?.database?.dialect ?? '—'}</p>
            <p>audio: {health.data?.storage?.active ?? '—'}</p>
            <p>{meta.data ? `${meta.data.counts?.runs ?? 0} runs` : ''}</p>
          </SidebarFooter>
        </Sidebar>
        <SidebarInset>
          <Toaster />
          <header className="flex flex-wrap items-center justify-between gap-3 border-b px-4 py-4 md:px-6">
            <div className="flex min-w-0 items-center gap-3">
              <SidebarTrigger className="-ml-1" />
              <div className="min-w-0 flex flex-col gap-0.5">
                <h1 className="truncate text-xl font-semibold tracking-tight md:text-2xl">Zolai TTS Studio</h1>
                <p className="text-muted-foreground hidden text-sm sm:block">
                  Local research studio for Tedim Zolai speech synthesis.
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={health.data?.ok ? 'secondary' : 'destructive'}>
                {health.data?.ok ? 'API online' : 'API offline'}
              </Badge>
              <Badge variant="outline">{health.isPending ? 'checking…' : `v${health.data?.version ?? ''}`}</Badge>
              <ThemeToggle />
            </div>
          </header>
          <div className="flex-1 p-4 md:p-6">
            <main className="mx-auto min-w-0 w-full max-w-7xl">
              {view === 'studio' ? <StudioView /> : null}
              {view === 'playground' ? <PlaygroundPanel providers={providers} /> : null}
              {view === 'review' ? <ReviewPanel /> : null}
              {view === 'contribute' ? (
                <ContributePanel languages={meta.data?.languages ?? []} />
              ) : null}
              {view === 'cost' ? <CostPanel /> : null}
              {view === 'settings' ? <SettingsPanel providers={providers} /> : null}
            </main>
          </div>
        </SidebarInset>
      </SidebarProvider>
    </TooltipProvider>
  )
}
