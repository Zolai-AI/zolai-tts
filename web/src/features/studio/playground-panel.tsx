import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import {
  AudioLines,
  Beaker,
  BookOpen,
  ChevronDown,
  ChevronRight,
  CircleCheck,
  Clock,
  Database,
  Languages,
  ListPlus,
  Loader2,
  Pause,
  Play,
  Search,
  Plus,
  RotateCcw,
  Save,
  Sparkles,
  Trash2,
  Users,
  Wand2,
  X,
} from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '@/components/ui/collapsible'
import { Field, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'

import {
  useCatalogsQueries,
  useClearPreviewsMutation,
  useCoreLexiconSearchQuery,
  useCoreSentencesQuery,
  usePreviewMutation,
  useStylesQuery,
  useSynthesizeMutation,
} from '@/hooks/use-api'
import { api } from '@/lib/api'
import type { AnalyzeResponse, Catalog, ParamRange, ProviderInfo, StylePreset } from '@/lib/types'

/* ------------------------------------------------------------------ model --

The Playground is the "listen without producing a file" surface: every line is
an ephemeral preview (`POST /api/preview`), which writes no run row, no dataset
artifact and no usage record. Only "Save to dataset" creates real data.
*/

const STORAGE_KEY = 'zolai-tts-playground-v1'
const MAX_LINES = 24

interface Speaker {
  id: string
  label: string
  voice: string
  style: string
  customStyle: string
  params: Record<string, number | string>
}

interface Line {
  id: string
  speakerId: string
  text: string
}

interface PlaygroundState {
  provider: string
  model: string
  language: string
  bridge: string
  speakers: Speaker[]
  lines: Line[]
}

const uid = (prefix: string) => `${prefix}_${Math.random().toString(36).slice(2, 9)}`

function defaultSpeaker(index: number, voice = ''): Speaker {
  return {
    id: uid('spk'),
    label: `Speaker ${index + 1}`,
    voice,
    style: 'neutral',
    customStyle: '',
    params: {},
  }
}

function defaultState(provider: string): PlaygroundState {
  return {
    provider,
    model: '',
    language: 'ted',
    bridge: 'auto',
    speakers: [defaultSpeaker(0), defaultSpeaker(1)],
    lines: [
      { id: uid('ln'), speakerId: '', text: 'Lungdam. Ka thawn khempe ahi hi.' },
      { id: uid('ln'), speakerId: '', text: 'Khop thiam, aeng thu tam thlan.' },
    ],
  }
}

function loadState(): PlaygroundState | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<PlaygroundState>
    if (!Array.isArray(parsed.speakers) || !Array.isArray(parsed.lines)) return null
    // Migrate old speakers that lack customStyle
    const speakers = parsed.speakers.map((s: any) => ({
      customStyle: '',
      ...s,
    }))
    return { ...defaultState(String(parsed.provider || '')), ...parsed, speakers } as PlaygroundState
  } catch {
    return null
  }
}

const STYLE_EMOJI: Record<string, string> = {
  neutral: '🎙️',
  warm: '☀️',
  cheerful: '😊',
  excited: '⚡',
  calm: '🌊',
  serious: '📰',
  professional: '💼',
  empathetic: '🤝',
  storytelling: '📖',
  news: '🎤',
  whisper: '🤫',
  sad: '🌧️',
  angry: '🔥',
  fearful: '😨',
  hopeful: '🌱',
}

/* ------------------------------------------------------ core data browser -- */

function CoreDataBrowser({
  onUseText,
}: {
  onUseText: (text: string) => void
}) {
  const [tab, setTab] = useState<'words' | 'sentences'>('words')
  const [wordQuery, setWordQuery] = useState('')
  const [sentenceQuery, setSentenceQuery] = useState('')
  const [submittedWord, setSubmittedWord] = useState('')
  const [submittedSentence, setSubmittedSentence] = useState('')

  const words = useCoreLexiconSearchQuery(submittedWord, submittedWord.trim().length > 0)
  const sentences = useCoreSentencesQuery(
    { q: submittedSentence || undefined, limit: 20 },
    true,
  )

  const wordItems = (words.data?.items ?? []) as Array<{
    headword?: string
    word?: string
    definition?: string
    gloss?: string
    english?: string
    pos?: string
    part_of_speech?: string
  }>
  const sentenceItems = (sentences.data?.items ?? []) as Array<{
    id?: string | number
    text: string
    translation?: string | null
    source?: string | null
  }>

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <Database className="size-4" /> Core words &amp; sentences
        </CardTitle>
        <CardDescription>
          Pull words and sentences from Zolai Core, then send them straight into the playground for TTS testing.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex gap-2">
          <Button
            size="sm"
            variant={tab === 'words' ? 'default' : 'outline'}
            onClick={() => setTab('words')}
          >
            <BookOpen className="size-4" /> Words
          </Button>
          <Button
            size="sm"
            variant={tab === 'sentences' ? 'default' : 'outline'}
            onClick={() => setTab('sentences')}
          >
            <Languages className="size-4" /> Sentences
          </Button>
        </div>

        {tab === 'words' ? (
          <div className="space-y-2">
            <div className="flex gap-2">
              <Input
                value={wordQuery}
                onChange={(e) => setWordQuery(e.target.value)}
                placeholder="Search Zolai word… (e.g. lungdam, inn)"
                onKeyDown={(e) => {
                  if (e.key === 'Enter') setSubmittedWord(wordQuery.trim())
                }}
              />
              <Button
                size="sm"
                variant="outline"
                onClick={() => setSubmittedWord(wordQuery.trim())}
                disabled={!wordQuery.trim() || words.isFetching}
              >
                {words.isFetching ? <Loader2 className="size-4 animate-spin" /> : <Search className="size-4" />}
              </Button>
            </div>
            {words.isError ? (
              <p className="text-destructive text-xs">Could not load from core: {words.error.message}</p>
            ) : null}
            <div className="max-h-56 space-y-1 overflow-y-auto rounded-md border p-1">
              {wordItems.length === 0 ? (
                <p className="text-muted-foreground px-2 py-3 text-xs">
                  {submittedWord ? 'No words found.' : 'Search a word to load it from core.'}
                </p>
              ) : (
                wordItems.map((item, idx) => {
                  const headword = String(item.headword || item.word || '').trim()
                  const gloss = String(item.definition || item.gloss || item.english || '').trim()
                  const pos = String(item.pos || item.part_of_speech || '').trim()
                  if (!headword) return null
                  return (
                    <div
                      key={`${headword}-${idx}`}
                      className="hover:bg-muted/60 flex items-start justify-between gap-2 rounded px-2 py-1.5"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="font-medium text-sm">{headword}</span>
                          {pos ? <Badge variant="outline" className="text-[10px]">{pos}</Badge> : null}
                        </div>
                        {gloss ? <p className="text-muted-foreground truncate text-xs">{gloss}</p> : null}
                      </div>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="shrink-0"
                        onClick={() => onUseText(headword)}
                        title="Use in playground"
                      >
                        <ListPlus className="size-4" />
                      </Button>
                    </div>
                  )
                })
              )}
            </div>
          </div>
        ) : (
          <div className="space-y-2">
            <div className="flex gap-2">
              <Input
                value={sentenceQuery}
                onChange={(e) => setSentenceQuery(e.target.value)}
                placeholder="Filter sentences (optional)…"
                onKeyDown={(e) => {
                  if (e.key === 'Enter') setSubmittedSentence(sentenceQuery.trim())
                }}
              />
              <Button
                size="sm"
                variant="outline"
                onClick={() => setSubmittedSentence(sentenceQuery.trim())}
                disabled={sentences.isFetching}
              >
                {sentences.isFetching ? <Loader2 className="size-4 animate-spin" /> : <Search className="size-4" />}
              </Button>
            </div>
            {sentences.isError ? (
              <p className="text-destructive text-xs">Could not load sentences: {sentences.error.message}</p>
            ) : null}
            <div className="max-h-56 space-y-1 overflow-y-auto rounded-md border p-1">
              {sentenceItems.length === 0 ? (
                <p className="text-muted-foreground px-2 py-3 text-xs">
                  {sentences.isLoading ? 'Loading sentences…' : 'No sentences available from core.'}
                </p>
              ) : (
                sentenceItems.map((item, idx) => (
                  <div
                    key={`${item.id ?? idx}`}
                    className="hover:bg-muted/60 flex items-start justify-between gap-2 rounded px-2 py-1.5"
                  >
                    <div className="min-w-0">
                      <p className="text-sm">{item.text}</p>
                      {item.translation ? (
                        <p className="text-muted-foreground truncate text-xs">{item.translation}</p>
                      ) : null}
                    </div>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="shrink-0"
                      onClick={() => onUseText(item.text)}
                      title="Use in playground"
                    >
                      <ListPlus className="size-4" />
                    </Button>
                  </div>
                ))
              )}
            </div>
            {sentences.data?.source === 'unavailable' ? (
              <p className="text-muted-foreground text-xs">
                Core sentence endpoint unavailable; showing empty list. You can still type text manually.
              </p>
            ) : null}
          </div>
        )}
      </CardContent>
    </Card>
  )
}

/* ---------------------------------------------------------------- panel -- */

export function PlaygroundPanel({ providers }: { providers: ProviderInfo[] }) {
  const orderedNames = useMemo(() => providers.map((p) => String(p.name)), [providers])
  const catalogs = useCatalogsQueries(orderedNames)
  const catalogByProvider = useMemo(() => {
    const map: Record<string, Catalog> = {}
    orderedNames.forEach((name, index) => {
      const data = catalogs[index]?.data?.catalog
      if (data) map[name] = data
    })
    return map
  }, [orderedNames, catalogs])

  const initialProvider = orderedNames.includes('piper') ? 'piper' : (orderedNames[0] ?? '')
  const [state, setState] = useState<PlaygroundState>(() => loadState() ?? defaultState(initialProvider))

  // Seed voices/speaker ids from catalog when provider changes or first load.
  useEffect(() => {
    const voices = catalogByProvider[state.provider]?.voices ?? []
    if (!voices.length) return
    setState((current) => {
      const valid = new Set(voices)
      const speakers = current.speakers.map((speaker) =>
        speaker.voice && valid.has(speaker.voice) ? speaker : { ...speaker, voice: voices[0] },
      )
      const firstSpeakerId = speakers[0]?.id ?? ''
      const lines = current.lines.map((line) => {
        const hasValidSpeaker = speakers.some((s) => s.id === line.speakerId)
        return hasValidSpeaker ? line : { ...line, speakerId: firstSpeakerId }
      })
      const changed =
        speakers.some((s, i) => s.voice !== current.speakers[i]?.voice) ||
        lines.some((l, i) => l.speakerId !== current.lines[i]?.speakerId)
      return changed ? { ...current, speakers, lines } : current
    })
  }, [catalogByProvider, state.provider])

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state))
  }, [state])

  const styles = useStylesQuery(state.provider)
  const presets = styles.data?.presets ?? []
  const capabilities = styles.data?.capabilities

  const preview = usePreviewMutation()
  const persist = useSynthesizeMutation()
  const clearCache = useClearPreviewsMutation()

  const [playingId, setPlayingId] = useState<string | null>(null)
  const queueStopRef = useRef(false)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const [heard, setHeard] = useState<Record<string, { ms: number; cached: boolean }>>({})
  const [analyzeText, setAnalyzeText] = useState('')
  const [analyzeResult, setAnalyzeResult] = useState<AnalyzeResponse | null>(null)
  const [analyzing, setAnalyzing] = useState(false)
  const [analyzeOpen, setAnalyzeOpen] = useState(false)

  const stopAudio = useCallback(() => {
    queueStopRef.current = true
    audioRef.current?.pause()
    audioRef.current = null
    setPlayingId(null)
  }, [])

  useEffect(() => () => stopAudio(), [stopAudio])

  const playUrl = useCallback(
    (url: string, id: string) =>
      new Promise<void>((resolve) => {
        const audio = new Audio(url)
        audioRef.current = audio
        setPlayingId(id)
        const done = () => {
          setPlayingId((current) => (current === id ? null : current))
          resolve()
        }
        audio.onended = done
        audio.onerror = done
        void audio.play().catch(done)
      }),
    [],
  )

  const requestPreview = useCallback(
    async (line: Line, speaker: Speaker | undefined) => {
      if (!line.text.trim()) throw new Error('Line is empty')
      if (!speaker?.voice) throw new Error(`${speaker?.label ?? 'Speaker'} has no voice`)
      const effectiveStyle =
        speaker.style === 'custom' ? (speaker.customStyle.trim() || null) : (speaker.style || null)
      const response = await preview.mutateAsync({
        text: line.text,
        provider: state.provider,
        voice: speaker.voice,
        model: state.model || null,
        language: state.language,
        style: effectiveStyle,
        params: {
          ...speaker.params,
          ...(speaker.style === 'custom' && speaker.customStyle.trim()
            ? { style: speaker.customStyle.trim() }
            : {}),
        },
        bridge: state.bridge,
      })
      if (!response.ok || !response.audio_url) {
        throw new Error(response.error || 'Preview failed')
      }
      setHeard((current) => ({
        ...current,
        [line.id]: {
          ms: Math.round((response.elapsed_seconds ?? 0) * 1000),
          cached: Boolean(response.cached),
        },
      }))
      return response
    },
    [preview, state.bridge, state.language, state.model, state.provider],
  )

  const playLine = useCallback(
    async (line: Line) => {
      try {
        queueStopRef.current = false
        const speaker = state.speakers.find((s) => s.id === line.speakerId)
        const response = await requestPreview(line, speaker)
        if (queueStopRef.current) return
        await playUrl(response.audio_url!, line.id)
      } catch (error) {
        toast.error(error instanceof Error ? error.message : 'Preview failed')
      }
    },
    [playUrl, requestPreview, state.speakers],
  )

  const playAll = useCallback(async () => {
    queueStopRef.current = false
    const lines = state.lines.filter((line) => line.text.trim())
    for (const line of lines) {
      if (queueStopRef.current) break
      try {
        const speaker = state.speakers.find((s) => s.id === line.speakerId)
        const response = await requestPreview(line, speaker)
        if (queueStopRef.current) break
        await playUrl(response.audio_url!, line.id)
      } catch (error) {
        toast.error(error instanceof Error ? error.message : 'Preview failed')
        break
      }
    }
    setPlayingId(null)
  }, [playUrl, requestPreview, state.lines, state.speakers])

  const saveLine = useCallback(
    async (line: Line) => {
      const speaker = state.speakers.find((s) => s.id === line.speakerId)
      if (!speaker?.voice) {
        toast.error('Pick a voice for this speaker first')
        return
      }
      try {
        const response = await persist.mutateAsync({
          text: line.text,
          provider: state.provider,
          model: state.model || null,
          voice: speaker.voice,
          language: state.language,
          bridge: state.bridge,
          dry_run: false,
          response_format: 'wav',
          note: `playground: ${speaker.label} / ${speaker.style}`,
        })
        if (!response.run?.ok) throw new Error(response.run?.error ?? 'Save failed')
        toast.success('Saved to dataset (a real run was recorded)')
      } catch (error) {
        toast.error(error instanceof Error ? error.message : 'Save failed')
      }
    },
    [persist, state.bridge, state.language, state.model, state.provider, state.speakers],
  )

  const doAnalyze = useCallback(async () => {
    const text = analyzeText.trim()
    if (!text) {
      toast.warning('Enter text to analyze')
      return
    }
    setAnalyzing(true)
    try {
      const result = await api.analyze({ text, language: state.language })
      setAnalyzeResult(result)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Analysis failed')
    } finally {
      setAnalyzing(false)
    }
  }, [analyzeText, state.language])

  const addTextFromCore = useCallback((text: string) => {
    const clean = text.trim()
    if (!clean) return
    setState((current) => {
      const speakerId = current.speakers[0]?.id ?? ''
      if (current.lines.length === 1 && !current.lines[0].text.trim()) {
        return {
          ...current,
          lines: [
            {
              ...current.lines[0],
              text: clean,
              speakerId: current.lines[0].speakerId || speakerId,
            },
          ],
        }
      }
      if (current.lines.length >= MAX_LINES) return current
      return {
        ...current,
        lines: [
          ...current.lines,
          { id: uid('ln'), speakerId, text: clean },
        ],
      }
    })
    setAnalyzeText(clean)
    toast.success('Added to playground')
  }, [])

  const catalog = catalogByProvider[state.provider]
  const busy = preview.isPending
  const activeSpeaker = state.speakers[0]

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader className="pb-3">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <CardTitle className="flex items-center gap-2">
                <Sparkles className="size-4" /> Playground
              </CardTitle>
              <CardDescription className="mt-1">
                Live test without generating files. Previews are ephemeral — only <strong>Save to dataset</strong> creates a real run.
              </CardDescription>
            </div>
            <div className="flex items-center gap-2">
              <Badge variant="secondary" className="gap-1">
                <Beaker className="size-3" /> Live test
              </Badge>
              <Badge variant="outline">{state.provider || 'no provider'}</Badge>
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Field>
              <FieldLabel>Provider</FieldLabel>
              <Select
                value={state.provider}
                onValueChange={(value) => setState((c) => ({ ...c, provider: value, model: '' }))}
              >
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {providers.map((provider) => (
                    <SelectItem key={String(provider.name)} value={String(provider.name)}>
                      {String(provider.label ?? provider.name)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field>
              <FieldLabel>Model</FieldLabel>
              <Select
                value={state.model || '__default__'}
                onValueChange={(value) => setState((c) => ({ ...c, model: value === '__default__' ? '' : value }))}
              >
                <SelectTrigger className="w-full">
                  <SelectValue placeholder="Provider default" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="__default__">Provider default</SelectItem>
                  {(catalog?.models ?? []).map((model) => (
                    <SelectItem key={model} value={model}>
                      {model}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field>
              <FieldLabel>Language</FieldLabel>
              <Select
                value={state.language}
                onValueChange={(value) => setState((c) => ({ ...c, language: value }))}
              >
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="ted">Tedim Zolai (ted)</SelectItem>
                  <SelectItem value="ctd">Chin Tedim (ctd)</SelectItem>
                  <SelectItem value="en">English (en)</SelectItem>
                  <SelectItem value="my">Myanmar (my)</SelectItem>
                </SelectContent>
              </Select>
            </Field>
            <Field>
              <FieldLabel>Zolai bridge</FieldLabel>
              <Select
                value={state.bridge}
                onValueChange={(value) => setState((c) => ({ ...c, bridge: value }))}
              >
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="auto">Auto</SelectItem>
                  <SelectItem value="on">IPA phonemes (on)</SelectItem>
                  <SelectItem value="off">Off (verbatim)</SelectItem>
                  <SelectItem value="respell">Respell (English-style)</SelectItem>
                </SelectContent>
              </Select>
            </Field>
          </div>

          {/* Style chips - Gemini AI Studio style */}
          {presets.length > 0 && (
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <Label className="text-sm font-medium flex items-center gap-2">
                  <Wand2 className="size-4 text-muted-foreground" /> Style & emotion
                </Label>
                {activeSpeaker && (
                  <span className="text-muted-foreground text-xs">
                    Applied to {activeSpeaker.label}
                  </span>
                )}
              </div>
              <div className="flex flex-wrap gap-2">
                {presets.map((preset) => {
                  const selected = activeSpeaker?.style === preset.id
                  const emoji = STYLE_EMOJI[preset.id] ?? '🎨'
                  return (
                    <Button
                      key={preset.id}
                      type="button"
                      size="sm"
                      variant={selected ? 'default' : 'outline'}
                      className="h-8 gap-1.5 rounded-full px-3"
                      onClick={() => {
                        if (!activeSpeaker) return
                        setState((c) => ({
                          ...c,
                          speakers: c.speakers.map((s) =>
                            s.id === activeSpeaker.id ? { ...s, style: preset.id } : s,
                          ),
                        }))
                      }}
                      title={preset.description}
                    >
                      <span aria-hidden>{emoji}</span>
                      {preset.label}
                    </Button>
                  )
                })}
                <Button
                  type="button"
                  size="sm"
                  variant={activeSpeaker?.style === 'custom' ? 'default' : 'outline'}
                  className="h-8 gap-1.5 rounded-full px-3"
                  onClick={() => {
                    if (!activeSpeaker) return
                    setState((c) => ({
                      ...c,
                      speakers: c.speakers.map((s) =>
                        s.id === activeSpeaker.id ? { ...s, style: 'custom' } : s,
                      ),
                    }))
                  }}
                >
                  ✏️ Custom
                </Button>
              </div>
              {activeSpeaker?.style === 'custom' && (
                <Input
                  value={activeSpeaker.customStyle}
                  onChange={(e) =>
                    setState((c) => ({
                      ...c,
                      speakers: c.speakers.map((s) =>
                        s.id === activeSpeaker.id ? { ...s, customStyle: e.target.value } : s,
                      ),
                    }))
                  }
                  placeholder="Describe the style, e.g. warm, slow, storytelling with gentle pauses"
                  className="max-w-xl"
                />
              )}
            </div>
          )}

          <SpeakersSection
            speakers={state.speakers}
            presets={presets}
            paramRanges={capabilities?.params ?? {}}
            voices={catalog?.voices ?? []}
            onChange={(speakers) => setState((c) => ({ ...c, speakers }))}
          />

          {/* IPA / Vowels / Analysis tool */}
          <Collapsible open={analyzeOpen} onOpenChange={setAnalyzeOpen}>
            <div className="rounded-lg border border-foreground/10 bg-muted/20">
              <CollapsibleTrigger asChild>
                <button
                  type="button"
                  className="flex w-full items-center justify-between gap-2 p-3 text-left text-sm font-medium hover:bg-muted/40"
                >
                  <span className="flex items-center gap-2">
                    <Languages className="size-4 text-muted-foreground" />
                    IPA, vowels & text analysis
                  </span>
                  {analyzeOpen ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
                </button>
              </CollapsibleTrigger>
              <CollapsibleContent className="border-t border-foreground/10 p-3 space-y-3">
                <div className="flex flex-col gap-2 sm:flex-row">
                  <Textarea
                    value={analyzeText}
                    onChange={(e) => setAnalyzeText(e.target.value)}
                    placeholder="Type or paste text to analyze normalization, graphemes, phonemes, vowels..."
                    rows={2}
                    className="flex-1"
                  />
                  <div className="flex sm:flex-col gap-2">
                    <Button size="sm" onClick={() => void doAnalyze()} disabled={analyzing || !analyzeText.trim()}>
                      {analyzing ? <Loader2 className="size-4 animate-spin" /> : <BookOpen className="size-4" />}
                      Analyze
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        const first = state.lines.find((l) => l.text.trim())
                        if (first) setAnalyzeText(first.text)
                      }}
                    >
                      Use first line
                    </Button>
                  </div>
                </div>
                {analyzeResult && (
                  <div className="grid gap-3 sm:grid-cols-2 text-sm">
                    <div className="space-y-1">
                      <div className="text-muted-foreground text-xs font-medium uppercase tracking-wide">Normalized</div>
                      <div className="rounded bg-background p-2 font-mono text-xs break-words">{analyzeResult.normalized}</div>
                      {analyzeResult.changed && (
                        <div className="text-xs text-muted-foreground">Changed from original</div>
                      )}
                    </div>
                    <div className="space-y-1">
                      <div className="text-muted-foreground text-xs font-medium uppercase tracking-wide">Graphemes / G2P</div>
                      <div className="rounded bg-background p-2 font-mono text-xs break-words">{analyzeResult.graphemes || '—'}</div>
                    </div>
                    <div className="space-y-1">
                      <div className="text-muted-foreground text-xs font-medium uppercase tracking-wide">Phonemes</div>
                      <div className="rounded bg-background p-2 font-mono text-xs break-words">
                        {analyzeResult.phonemes || analyzeResult.phoneme_error || '—'}
                      </div>
                    </div>
                    <div className="space-y-1">
                      <div className="text-muted-foreground text-xs font-medium uppercase tracking-wide">Vowels & digraphs</div>
                      <div className="flex flex-wrap gap-1">
                        {analyzeResult.vowels_found.map((v) => (
                          <Badge key={v} variant="secondary" className="font-mono text-xs">
                            {v} {analyzeResult.vowel_reference[v] ? `(${analyzeResult.vowel_reference[v].name})` : ''}
                          </Badge>
                        ))}
                        {analyzeResult.digraphs_found.map((d) => (
                          <Badge key={d} variant="outline" className="font-mono text-xs">{d}</Badge>
                        ))}
                        {analyzeResult.vowels_found.length === 0 && analyzeResult.digraphs_found.length === 0 && (
                          <span className="text-muted-foreground text-xs">None detected</span>
                        )}
                      </div>
                    </div>
                    {analyzeResult.tone_marks_found.length > 0 && (
                      <div className="space-y-1 sm:col-span-2">
                        <div className="text-muted-foreground text-xs font-medium uppercase tracking-wide">Tone marks</div>
                        <div className="flex flex-wrap gap-1">
                          {analyzeResult.tone_marks_found.map((t, i) => (
                            <Badge key={`${t}-${i}`} variant="outline" className="font-mono text-xs">{t}</Badge>
                          ))}
                        </div>
                      </div>
                    )}
                    <div className="text-muted-foreground text-xs sm:col-span-2">
                      {analyzeResult.char_count} chars · {analyzeResult.word_count} words · {analyzeResult.language}
                    </div>
                  </div>
                )}
              </CollapsibleContent>
            </div>
          </Collapsible>
        </CardContent>
      </Card>

      <CoreDataBrowser onUseText={addTextFromCore} />

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2">
            <AudioLines className="size-4" /> Script
          </CardTitle>
          <CardDescription>
            Each line previews on demand with no file written. Editing a line only re-synthesizes that line.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" onClick={() => void playAll()} disabled={busy || state.lines.length === 0}>
              {playingId ? <Pause className="size-4" /> : <Play className="size-4" />}
              Play all
            </Button>
            {playingId ? (
              <Button size="sm" variant="outline" onClick={stopAudio}>
                <X className="size-4" /> Stop
              </Button>
            ) : null}
            <Button
              size="sm"
              variant="outline"
              onClick={() =>
                setState((c) =>
                  c.lines.length >= MAX_LINES
                    ? c
                    : {
                        ...c,
                        lines: [
                          ...c.lines,
                          { id: uid('ln'), speakerId: c.speakers[0]?.id ?? '', text: '' },
                        ],
                      },
                )
              }
              disabled={state.lines.length >= MAX_LINES}
            >
              <Plus className="size-4" /> Add line
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() =>
                clearCache.mutate(0, {
                  onSuccess: (data) => {
                    setHeard({})
                    toast.success(`Cleared ${data.removed} cached preview${data.removed === 1 ? '' : 's'}`)
                  },
                })
              }
            >
              <RotateCcw className="size-4" /> Clear preview cache
            </Button>
            <span className="text-muted-foreground ml-auto text-xs">
              {state.lines.filter((line) => line.text.trim()).length} line(s)
            </span>
          </div>

          <div className="flex flex-col gap-2">
            {state.lines.map((line, index) => (
              <LineRow
                key={line.id}
                line={line}
                index={index}
                speakers={state.speakers}
                presets={presets}
                playing={playingId === line.id}
                busy={busy}
                heard={heard[line.id]}
                onText={(text) =>
                  setState((c) => ({
                    ...c,
                    lines: c.lines.map((item) => (item.id === line.id ? { ...item, text } : item)),
                  }))
                }
                onSpeaker={(speakerId) =>
                  setState((c) => ({
                    ...c,
                    lines: c.lines.map((item) =>
                      item.id === line.id ? { ...item, speakerId } : item,
                    ),
                  }))
                }
                onPlay={() => void playLine(line)}
                onSave={() => void saveLine(line)}
                onRemove={() =>
                  setState((c) => ({ ...c, lines: c.lines.filter((item) => item.id !== line.id) }))
                }
              />
            ))}
            {state.lines.length === 0 ? (
              <p className="text-muted-foreground py-6 text-center text-sm">
                No lines yet — add one to start listening.
              </p>
            ) : null}
          </div>
        </CardContent>
      </Card>
    </div>
  )
}

/* -------------------------------------------------------------- speakers -- */

function SpeakersSection({
  speakers,
  presets,
  paramRanges,
  voices,
  onChange,
}: {
  speakers: Speaker[]
  presets: StylePreset[]
  paramRanges: Record<string, ParamRange>
  voices: string[]
  onChange: (speakers: Speaker[]) => void
}) {
  const update = (id: string, patch: Partial<Speaker>) =>
    onChange(speakers.map((speaker) => (speaker.id === id ? { ...speaker, ...patch } : speaker)))

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2 text-sm font-medium">
          <Users className="text-muted-foreground size-4" /> Speakers
        </div>
        <Button
          size="sm"
          variant="outline"
          disabled={speakers.length >= 4}
          onClick={() => onChange([...speakers, defaultSpeaker(speakers.length, voices[0] ?? '')])}
        >
          <Plus className="size-4" /> Add speaker
        </Button>
      </div>
      <div className="grid gap-3 xl:grid-cols-2">
        {speakers.map((speaker, index) => (
          <div key={speaker.id} className="rounded-lg border border-foreground/10 bg-muted/30 p-3">
            <div className="mb-2 flex items-center gap-2">
              <Input
                value={speaker.label}
                onChange={(event) => update(speaker.id, { label: event.target.value })}
                className="h-8 flex-1 font-medium"
                aria-label={`Speaker ${index + 1} name`}
              />
              {speakers.length > 1 ? (
                <Button
                  size="icon"
                  variant="ghost"
                  className="size-8"
                  aria-label="Remove speaker"
                  onClick={() => onChange(speakers.filter((item) => item.id !== speaker.id))}
                >
                  <Trash2 className="size-4" />
                </Button>
              ) : null}
            </div>
            <div className="grid gap-2 sm:grid-cols-2">
              <div>
                <Label className="text-muted-foreground mb-1 block text-xs">Voice</Label>
                <Select
                  value={speaker.voice || undefined}
                  onValueChange={(value) => update(speaker.id, { voice: value })}
                >
                  <SelectTrigger className="w-full">
                    <SelectValue placeholder="Pick a voice" />
                  </SelectTrigger>
                  <SelectContent>
                    {voices.map((voice) => (
                      <SelectItem key={voice} value={voice}>
                        {voice}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div>
                <Label className="text-muted-foreground mb-1 block text-xs">Style</Label>
                <Select
                  value={speaker.style || 'neutral'}
                  onValueChange={(value) => update(speaker.id, { style: value || 'neutral' })}
                >
                  <SelectTrigger className="w-full">
                    <SelectValue placeholder="Neutral" />
                  </SelectTrigger>
                  <SelectContent>
                    {presets.map((preset) => (
                      <SelectItem key={preset.id} value={preset.id}>
                        {STYLE_EMOJI[preset.id] ? `${STYLE_EMOJI[preset.id]} ` : ''}{preset.label}
                      </SelectItem>
                    ))}
                    <SelectItem value="custom">✏️ Custom style</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
            {speaker.style === 'custom' && (
              <div className="mt-2">
                <Label className="text-muted-foreground mb-1 block text-xs">Custom style prompt</Label>
                <Input
                  value={speaker.customStyle}
                  onChange={(e) => update(speaker.id, { customStyle: e.target.value })}
                  placeholder="e.g. warm, calm, like a storyteller"
                />
              </div>
            )}
            <StyleParams
              ranges={paramRanges}
              values={speaker.params}
              onChange={(params) => update(speaker.id, { params })}
            />
          </div>
        ))}
      </div>
    </div>
  )
}

function StyleParams({
  ranges,
  values,
  onChange,
}: {
  ranges: Record<string, ParamRange>
  values: Record<string, number | string>
  onChange: (params: Record<string, number | string>) => void
}) {
  const keys = Object.keys(ranges)
  if (keys.length === 0) {
    return (
      <p className="text-muted-foreground mt-2 text-xs">
        No runtime sliders for this provider. Use style presets or custom style text.
      </p>
    )
  }
  return (
    <div className="mt-3 space-y-2">
      {keys.map((key) => {
        const range = ranges[key]
        const value = typeof values[key] === 'number' ? (values[key] as number) : range.default
        return (
          <div key={key} className="flex items-center gap-2">
            <span className="text-muted-foreground w-28 shrink-0 text-xs">{key}</span>
            <input
              type="range"
              min={range.min}
              max={range.max}
              step={range.step}
              value={value}
              onChange={(event) => onChange({ ...values, [key]: Number(event.target.value) })}
              className="accent-primary h-1 flex-1"
              aria-label={key}
            />
            <span className="text-muted-foreground w-12 shrink-0 text-right text-xs tabular-nums">
              {value.toFixed(2)}
            </span>
            {value !== range.default ? (
              <Button
                size="icon"
                variant="ghost"
                className="size-6"
                aria-label={`Reset ${key}`}
                onClick={() => {
                  const next = { ...values }
                  delete next[key]
                  onChange(next)
                }}
              >
                <X className="size-3" />
              </Button>
            ) : (
              <div className="size-6" />
            )}
          </div>
        )
      })}
    </div>
  )
}

/* ------------------------------------------------------------------ line -- */

function LineRow({
  line,
  index,
  speakers,
  presets,
  playing,
  busy,
  heard,
  onText,
  onSpeaker,
  onPlay,
  onSave,
  onRemove,
}: {
  line: Line
  index: number
  speakers: Speaker[]
  presets: StylePreset[]
  playing: boolean
  busy: boolean
  heard?: { ms: number; cached: boolean }
  onText: (text: string) => void
  onSpeaker: (id: string) => void
  onPlay: () => void
  onSave: () => void
  onRemove: () => void
}) {
  const speaker = speakers.find((item) => item.id === line.speakerId) ?? speakers[0]
  const presetLabel = presets.find((p) => p.id === speaker?.style)?.label ?? speaker?.style ?? 'neutral'

  return (
    <div className="rounded-lg border border-foreground/10 p-3 transition-colors hover:border-foreground/20">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <span className="text-muted-foreground w-6 text-xs tabular-nums">{index + 1}</span>
        <Select value={speaker?.id} onValueChange={onSpeaker}>
          <SelectTrigger className="h-8 w-36">
            <SelectValue placeholder="Speaker" />
          </SelectTrigger>
          <SelectContent>
            {speakers.map((item) => (
              <SelectItem key={item.id} value={item.id}>
                {item.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {speaker ? (
          <Badge variant="outline" className="max-w-56 truncate text-xs">
            {speaker.voice || 'no voice'} · {presetLabel}
          </Badge>
        ) : null}
        {heard ? (
          <Tooltip>
            <TooltipTrigger asChild>
              <Badge variant={heard.cached ? 'secondary' : 'outline'} className="gap-1 text-xs">
                {heard.cached ? <CircleCheck className="size-3" /> : <Clock className="size-3" />}
                {heard.cached ? 'cached' : `${heard.ms} ms`}
              </Badge>
            </TooltipTrigger>
            <TooltipContent>
              {heard.cached
                ? 'Replayed from preview cache — no synthesis ran.'
                : `Synthesized in ${heard.ms} ms (not saved to dataset).`}
            </TooltipContent>
          </Tooltip>
        ) : null}
        <div className="ml-auto flex items-center gap-1">
          <Button size="sm" className="h-8 gap-1.5" onClick={onPlay} disabled={busy || !line.text.trim()}>
            {playing ? <Loader2 className="size-4 animate-spin" /> : <Play className="size-4" />}
            Play
          </Button>
          <Tooltip>
            <TooltipTrigger asChild>
              <Button size="icon" variant="ghost" className="size-8" onClick={onSave} disabled={!line.text.trim()}>
                <Save className="size-4" />
              </Button>
            </TooltipTrigger>
            <TooltipContent>Save to dataset (creates a real run)</TooltipContent>
          </Tooltip>
          <Button size="icon" variant="ghost" className="size-8" onClick={onRemove} aria-label="Remove line">
            <Trash2 className="size-4" />
          </Button>
        </div>
      </div>
      <Textarea
        value={line.text}
        onChange={(event) => onText(event.target.value)}
        rows={2}
        placeholder="Type a line, then press Play to hear it live..."
        className="resize-y min-h-[60px]"
      />
      <div className="text-muted-foreground mt-1 flex items-center justify-between text-xs">
        <span>{line.text.length} chars</span>
        <span>{line.text.trim().split(/\s+/).filter(Boolean).length} words</span>
      </div>
    </div>
  )
}
