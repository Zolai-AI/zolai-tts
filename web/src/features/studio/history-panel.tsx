import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AudioPlayer,
  AudioPlayerControlBar,
  AudioPlayerDurationDisplay,
  AudioPlayerElement,
  AudioPlayerPlayButton,
  AudioPlayerTimeDisplay,
  AudioPlayerTimeRange,
} from '@/components/ai-elements/audio-player'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Field, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Separator } from '@/components/ui/separator'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { api, formatBytes, formatDuration, money } from '@/lib/api'
import type { Recording, Run } from '@/lib/types'
import { ChevronLeft, ChevronRight, Loader2, Pause, Play, PlayCircle, RefreshCw, Upload } from 'lucide-react'

type HistoryTab = 'runs' | 'recordings'

interface Props {
  runs: Run[]
  recordings: Recording[]
  onUpload: (file: File, note?: string) => void | Promise<void>
  onRefresh?: () => void | Promise<void>
  refreshing?: boolean
}

const PAGE_SIZE = 10

function paginate<T>(items: T[], page: number, size = PAGE_SIZE) {
  const totalPages = Math.max(1, Math.ceil(items.length / size))
  const safePage = Math.min(Math.max(1, page), totalPages)
  const start = (safePage - 1) * size
  return {
    page: safePage,
    totalPages,
    start,
    end: Math.min(start + size, items.length),
    items: items.slice(start, start + size),
  }
}

function Pagination({
  page,
  totalPages,
  total,
  start,
  end,
  onPageChange,
}: {
  page: number
  totalPages: number
  total: number
  start: number
  end: number
  onPageChange: (page: number) => void
}) {
  if (total === 0) return null
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 pt-3 text-sm">
      <p className="text-muted-foreground">
        Showing {start + 1}-{end} of {total}
      </p>
      <div className="flex items-center gap-1">
        <Button
          variant="outline"
          size="icon-sm"
          onClick={() => onPageChange(page - 1)}
          disabled={page <= 1}
          aria-label="Previous page"
        >
          <ChevronLeft className="size-4" />
        </Button>
        {Array.from({ length: totalPages }, (_, i) => i + 1)
          .filter((n) => n === 1 || n === totalPages || Math.abs(n - page) <= 1)
          .reduce<(number | '…')[]>((acc, n, idx, arr) => {
            if (idx > 0 && n - (arr[idx - 1] as number) > 1) acc.push('…')
            acc.push(n)
            return acc
          }, [])
          .map((n, idx) =>
            n === '…' ? (
              <span key={`gap-${idx}`} className="text-muted-foreground px-1">
                …
              </span>
            ) : (
              <Button
                key={n}
                variant={n === page ? 'secondary' : 'outline'}
                size="sm"
                className="min-w-8"
                onClick={() => onPageChange(n)}
              >
                {n}
              </Button>
            ),
          )}
        <Button
          variant="outline"
          size="icon-sm"
          onClick={() => onPageChange(page + 1)}
          disabled={page >= totalPages}
          aria-label="Next page"
        >
          <ChevronRight className="size-4" />
        </Button>
      </div>
    </div>
  )
}

function DetailField({ label, value }: { label: string; value: React.ReactNode }) {
  if (value === null || value === undefined || value === '' || value === '—') return null
  return (
    <div className="flex flex-col gap-1">
      <dt className="text-muted-foreground text-xs">{label}</dt>
      <dd className="text-sm break-all whitespace-pre-wrap">{value}</dd>
    </div>
  )
}

function RunDetailDialog({
  runId,
  open,
  onOpenChange,
}: {
  runId: string | null
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const [run, setRun] = useState<Run | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!open || !runId) return
    let cancelled = false
    setLoading(true)
    setError('')
    api
      .run(runId)
      .then((data) => {
        if (!cancelled) setRun(data.run)
      })
      .catch((cause) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : String(cause))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [open, runId])

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Run details</DialogTitle>
          <DialogDescription>{runId ?? ''}</DialogDescription>
        </DialogHeader>
        {loading ? <p className="text-muted-foreground text-sm">Loading…</p> : null}
        {error ? (
          <Alert variant="destructive">
            <AlertTitle>Could not load run</AlertTitle>
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        ) : null}
        {run ? (
          <div className="flex flex-col gap-4">
            {run.audio_url ? (
              <div className="rounded-md border p-3">
                <AudioPlayer>
                  <AudioPlayerElement src={run.audio_url} preload="metadata" />
                  <AudioPlayerControlBar>
                    <AudioPlayerPlayButton />
                    <AudioPlayerTimeRange />
                    <AudioPlayerTimeDisplay />
                    <AudioPlayerDurationDisplay />
                  </AudioPlayerControlBar>
                </AudioPlayer>
              </div>
            ) : (
              <p className="text-muted-foreground text-sm">No audio for this run.</p>
            )}
            <dl className="grid gap-3 sm:grid-cols-2">
              <DetailField label="Status" value={run.ok ? 'ok' : `failed${run.error ? `: ${run.error}` : ''}`} />
              <DetailField label="Provider" value={run.provider} />
              <DetailField label="Model" value={run.model ?? '—'} />
              <DetailField label="Voice" value={run.voice} />
              <DetailField label="Language" value={run.language} />
              <DetailField label="Tier" value={run.tier ?? '—'} />
              <DetailField label="Format" value={run.format ?? '—'} />
              <DetailField label="Duration" value={formatDuration(run.duration_seconds)} />
              <DetailField label="Characters" value={run.characters ?? '—'} />
              <DetailField label="Cost" value={money(run.cost_usd)} />
              <DetailField label="Bytes" value={formatBytes(run.bytes)} />
              <DetailField label="Storage" value={run.storage_backend ?? '—'} />
              <DetailField label="Elapsed" value={run.elapsed_seconds != null ? `${run.elapsed_seconds.toFixed(3)} s` : '—'} />
              <DetailField label="Created" value={run.created_at} />
              <DetailField label="Object key" value={run.object_key ?? '—'} />
              <DetailField label="Output path" value={run.out_path ?? '—'} />
            </dl>
            {run.text ? (
              <div className="flex flex-col gap-1">
                <dt className="text-muted-foreground text-xs">Text</dt>
                <dd className="bg-muted rounded-md p-3 text-sm whitespace-pre-wrap">{run.text}</dd>
              </div>
            ) : null}
            {run.metadata && Object.keys(run.metadata).length > 0 ? (
              <details className="text-xs">
                <summary className="text-muted-foreground cursor-pointer">Metadata</summary>
                <pre className="bg-muted mt-2 max-h-48 overflow-auto rounded-md p-3 whitespace-pre-wrap break-all">
                  {JSON.stringify(run.metadata, null, 2)}
                </pre>
              </details>
            ) : null}
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

function RecordingDetailDialog({
  recording,
  open,
  onOpenChange,
}: {
  recording: Recording | null
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Recording details</DialogTitle>
          <DialogDescription>{recording?.id ?? ''}</DialogDescription>
        </DialogHeader>
        {recording ? (
          <div className="flex flex-col gap-4">
            {recording.audio_url ? (
              <div className="rounded-md border p-3">
                <AudioPlayer>
                  <AudioPlayerElement src={recording.audio_url} preload="metadata" />
                  <AudioPlayerControlBar>
                    <AudioPlayerPlayButton />
                    <AudioPlayerTimeRange />
                    <AudioPlayerTimeDisplay />
                    <AudioPlayerDurationDisplay />
                  </AudioPlayerControlBar>
                </AudioPlayer>
              </div>
            ) : (
              <p className="text-muted-foreground text-sm">No audio for this recording.</p>
            )}
            <dl className="grid gap-3 sm:grid-cols-2">
              <DetailField label="Source" value={recording.source} />
              <DetailField label="Provider" value={recording.provider} />
              <DetailField label="Model" value={recording.model} />
              <DetailField label="Voice" value={recording.voice} />
              <DetailField label="Format" value={recording.format} />
              <DetailField label="MIME" value={recording.mime} />
              <DetailField label="Bytes" value={formatBytes(recording.bytes)} />
              <DetailField label="Duration" value={formatDuration(recording.duration_seconds)} />
              <DetailField label="Storage" value={recording.storage_backend} />
              <DetailField label="Object key" value={recording.object_key} />
              <DetailField label="Created" value={recording.created_at} />
              <DetailField label="Note" value={recording.note} />
            </dl>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

export function HistoryPanel({ runs, recordings, onUpload, onRefresh, refreshing }: Props) {
  const [tab, setTab] = useState<HistoryTab>('runs')
  const [runPage, setRunPage] = useState(1)
  const [recPage, setRecPage] = useState(1)
  const [note, setNote] = useState('')
  const fileRef = useRef<HTMLInputElement | null>(null)
  const [uploading, setUploading] = useState(false)
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null)
  const [runDialogOpen, setRunDialogOpen] = useState(false)
  const [selectedRecording, setSelectedRecording] = useState<Recording | null>(null)
  const [recDialogOpen, setRecDialogOpen] = useState(false)
  const [playAll, setPlayAll] = useState(false)
  const [playIndex, setPlayIndex] = useState(0)
  const audioRef = useRef<HTMLAudioElement | null>(null)

  const runPagination = useMemo(() => paginate(runs, runPage), [runs, runPage])
  const recPagination = useMemo(() => paginate(recordings, recPage), [recordings, recPage])

  // Reset page when data shrinks.
  useEffect(() => {
    if (runPage > runPagination.totalPages) setRunPage(runPagination.totalPages)
  }, [runPage, runPagination.totalPages])
  useEffect(() => {
    if (recPage > recPagination.totalPages) setRecPage(recPagination.totalPages)
  }, [recPage, recPagination.totalPages])

  const openRun = useCallback((id: string) => {
    setSelectedRunId(id)
    setRunDialogOpen(true)
  }, [])

  const openRecording = useCallback((recording: Recording) => {
    setSelectedRecording(recording)
    setRecDialogOpen(true)
  }, [])

  // Play-all queue for the current tab.
  const queue = tab === 'runs' ? runs : recordings
  const queueUrls = queue
    .map((item) => (item as Run | Recording).audio_url)
    .filter((url): url is string => Boolean(url))

  useEffect(() => {
    if (!playAll) return
    const el = audioRef.current
    if (!el) return
    const url = queueUrls[playIndex]
    if (!url) {
      setPlayAll(false)
      return
    }
    el.src = url
    void el.play().catch(() => {})
  }, [playAll, playIndex, queueUrls])

  const handleEnded = () => {
    if (!playAll) return
    if (playIndex + 1 < queueUrls.length) {
      setPlayIndex((i) => i + 1)
    } else {
      setPlayAll(false)
      setPlayIndex(0)
    }
  }

  const togglePlayAll = () => {
    if (playAll) {
      setPlayAll(false)
      audioRef.current?.pause()
    } else {
      setPlayIndex(0)
      setPlayAll(true)
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Capture &amp; history</CardTitle>
        <CardDescription>
          Mic/upload files stay in local storage with a metadata sidecar. Nothing is transmitted by
          this UI.
        </CardDescription>
        {onRefresh ? (
          <CardAction>
            <Button
              variant="outline"
              size="sm"
              onClick={() => void onRefresh()}
              disabled={refreshing}
              title="Refetch runs and recordings"
            >
              <RefreshCw className={refreshing ? 'size-4 animate-spin' : 'size-4'} />
              Refresh
            </Button>
          </CardAction>
        ) : null}
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
          <Field className="min-w-0 flex-1">
            <FieldLabel htmlFor="rec-note">Recording note</FieldLabel>
            <Input
              id="rec-note"
              value={note}
              onChange={(event) => setNote(event.target.value)}
              placeholder="Optional consent / context note"
              className="w-full"
            />
          </Field>
          <div className="flex w-full flex-row items-end gap-2 sm:w-auto sm:shrink-0">
            <Field className="min-w-0 flex-1 sm:w-auto sm:flex-none">
              <FieldLabel htmlFor="rec-upload-btn">Upload audio</FieldLabel>
              <input
                ref={fileRef}
                aria-label="Upload audio file"
                className="sr-only"
                tabIndex={-1}
                type="file"
                accept="audio/*"
                onChange={(event) => {
                  const file = event.target.files?.[0]
                  event.currentTarget.value = ''
                  if (!file) return
                  setUploading(true)
                  void Promise.resolve(onUpload(file, note.trim() || undefined))
                    .then(() => setNote(''))
                    .finally(() => setUploading(false))
                }}
              />
              <Button
                id="rec-upload-btn"
                variant="outline"
                size="sm"
                className="w-full sm:w-auto"
                disabled={uploading}
                onClick={() => fileRef.current?.click()}
              >
                {uploading ? <Loader2 className="size-4 animate-spin" /> : <Upload className="size-4" />}
                {uploading ? 'Uploading…' : 'Choose file'}
              </Button>
            </Field>
            <Field className="min-w-0 flex-1 sm:w-auto sm:flex-none">
              <FieldLabel htmlFor="rec-play-all-btn">Playback</FieldLabel>
              <Button
                id="rec-play-all-btn"
                variant={playAll ? 'secondary' : 'outline'}
                size="sm"
                className="w-full sm:w-auto"
                onClick={togglePlayAll}
                disabled={queueUrls.length === 0}
              >
                {playAll ? <Pause className="size-4" /> : <Play className="size-4" />}
                {playAll ? 'Stop' : 'Play all'}
              </Button>
            </Field>
          </div>
        </div>
        <audio ref={audioRef} onEnded={handleEnded} className="hidden" />
        <Separator />
        <Tabs value={tab} onValueChange={(value) => setTab(value as HistoryTab)}>
          <TabsList>
            <TabsTrigger value="runs">Runs ({runs.length})</TabsTrigger>
            <TabsTrigger value="recordings">Recordings ({recordings.length})</TabsTrigger>
          </TabsList>
          <TabsContent value="runs">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>ID</TableHead>
                  <TableHead>Provider</TableHead>
                  <TableHead>Voice</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Created</TableHead>
                  <TableHead className="w-24">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {runPagination.items.map((item) => (
                  <TableRow key={item.id}>
                    <TableCell className="font-medium">{item.id}</TableCell>
                    <TableCell>{item.provider}</TableCell>
                    <TableCell className="max-w-48 truncate">{item.voice}</TableCell>
                    <TableCell>
                      <Badge variant={item.ok ? 'secondary' : 'destructive'}>
                        {item.ok ? 'ok' : 'failed'}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-muted-foreground text-xs">{item.created_at}</TableCell>
                    <TableCell>
                      <div className="flex items-center gap-1">
                        {item.audio_url ? (
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            onClick={() => {
                              const el = audioRef.current
                              if (!el) return
                              el.src = item.audio_url!
                              void el.play().catch(() => {})
                            }}
                            aria-label="Play run audio"
                          >
                            <PlayCircle className="size-4" />
                          </Button>
                        ) : null}
                        <Button variant="ghost" size="sm" onClick={() => openRun(item.id)}>
                          Details
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                ))}
                {runs.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={6} className="text-muted-foreground">
                      No synthesis runs yet.
                    </TableCell>
                  </TableRow>
                ) : null}
              </TableBody>
            </Table>
            <Pagination
              page={runPagination.page}
              totalPages={runPagination.totalPages}
              total={runs.length}
              start={runPagination.start}
              end={runPagination.end}
              onPageChange={setRunPage}
            />
          </TabsContent>
          <TabsContent value="recordings">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>ID</TableHead>
                  <TableHead>Source</TableHead>
                  <TableHead>Note</TableHead>
                  <TableHead>Format</TableHead>
                  <TableHead>Bytes</TableHead>
                  <TableHead>Created</TableHead>
                  <TableHead className="w-24">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {recPagination.items.map((item) => (
                  <TableRow key={item.id}>
                    <TableCell className="font-medium">{item.id}</TableCell>
                    <TableCell className="max-w-48 truncate">{item.source}</TableCell>
                    <TableCell className="max-w-48 truncate">{item.note}</TableCell>
                    <TableCell>{item.format}</TableCell>
                    <TableCell>{formatBytes(item.bytes)}</TableCell>
                    <TableCell className="text-muted-foreground text-xs">{item.created_at}</TableCell>
                    <TableCell>
                      <div className="flex items-center gap-1">
                        {item.audio_url ? (
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            onClick={() => {
                              const el = audioRef.current
                              if (!el) return
                              el.src = item.audio_url
                              void el.play().catch(() => {})
                            }}
                            aria-label="Play recording audio"
                          >
                            <PlayCircle className="size-4" />
                          </Button>
                        ) : null}
                        <Button variant="ghost" size="sm" onClick={() => openRecording(item)}>
                          Details
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                ))}
                {recordings.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={7} className="text-muted-foreground">
                      No recordings yet.
                    </TableCell>
                  </TableRow>
                ) : null}
              </TableBody>
            </Table>
            <Pagination
              page={recPagination.page}
              totalPages={recPagination.totalPages}
              total={recordings.length}
              start={recPagination.start}
              end={recPagination.end}
              onPageChange={setRecPage}
            />
          </TabsContent>
        </Tabs>
      </CardContent>
      <RunDetailDialog runId={selectedRunId} open={runDialogOpen} onOpenChange={setRunDialogOpen} />
      <RecordingDetailDialog
        recording={selectedRecording}
        open={recDialogOpen}
        onOpenChange={setRecDialogOpen}
      />
    </Card>
  )
}
