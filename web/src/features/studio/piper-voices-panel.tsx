import { useMemo, useState } from 'react'
import { Check, Download, ListChecks, Play, RefreshCw, Search, Square, Globe2 } from 'lucide-react'

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { FieldDescription, FieldLabel } from '@/components/ui/field'
import { formatBytes } from '@/lib/api'
import type { PiperVoice, PiperVoicesStatus } from '@/lib/types'

const ALL = '__all__'

/** Human language name from a BCP-ish code (falls back to the raw code). */
function languageLabel(code: string): string {
  try {
    const names = new Intl.DisplayNames(['en'], { type: 'language' })
    return names.of(code.split('_')[0]!) ?? code
  } catch {
    return code
  }
}

interface PiperVoicesPanelProps {
  data: PiperVoicesStatus | undefined
  isLoading: boolean
  isFetching: boolean
  fullLibrary: boolean
  onToggleFullLibrary: (value: boolean) => void
  onRefresh: () => void
  onRefreshInventory: () => void
  onDownload: (names: string[]) => void
  downloadingKey: string | null
  selectedVoice: string
  onPickVoice: (name: string) => void
  onPreview: (voice: PiperVoice) => void
  previewingKey: string | null
}

export function PiperVoicesPanel({
  data,
  isLoading,
  isFetching,
  fullLibrary,
  onToggleFullLibrary,
  onRefresh,
  onRefreshInventory,
  onDownload,
  downloadingKey,
  selectedVoice,
  onPickVoice,
  onPreview,
  previewingKey,
}: PiperVoicesPanelProps) {
  const [search, setSearch] = useState('')
  const [language, setLanguage] = useState<string>(ALL)
  const [quality, setQuality] = useState<string>(ALL)
  const [installedOnly, setInstalledOnly] = useState(false)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [expanded, setExpanded] = useState<string | null>(null)

  const voices = data?.voices ?? []

  const languages = useMemo(() => {
    const codes = new Set<string>()
    for (const v of voices) codes.add(v.lang || v.locale.split('_')[0] || 'und')
    return [...codes].sort()
  }, [voices])

  const languageNames = useMemo(() => {
    const map = new Map<string, string>()
    for (const code of languages) map.set(code, languageLabel(code).toLowerCase())
    return map
  }, [languages])

  const qualities = useMemo(() => {
    const qs = new Set<string>()
    for (const v of voices) qs.add(v.quality)
    return [...qs].sort()
  }, [voices])

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    return voices.filter((v) => {
      if (language !== ALL && (v.lang || v.locale.split('_')[0]) !== language) return false
      if (quality !== ALL && v.quality !== quality) return false
      if (installedOnly && !v.installed) return false
      if (q) {
        const langCode = v.lang || v.locale.split('_')[0] || 'und'
        const hay = `${v.name} ${v.locale} ${v.speaker} ${langCode} ${languageNames.get(langCode) ?? ''}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [voices, search, language, quality, installedOnly, languageNames])

  const groups = useMemo(() => {
    const map = new Map<string, PiperVoice[]>()
    for (const v of filtered) {
      const key = v.lang || v.locale.split('_')[0] || 'und'
      const list = map.get(key)
      if (list) list.push(v)
      else map.set(key, [v])
    }
    return [...map.entries()].sort(([a], [b]) => a.localeCompare(b))
  }, [filtered])

  const selectableFiltered = filtered.filter((v) => !v.installed)
  const selectedInFiltered = selectableFiltered.filter((v) => selected.has(v.name))
  const pendingBytes = selectedInFiltered.reduce((sum, v) => sum + (v.approx_bytes || 0), 0)

  const toggleOne = (name: string, checked: boolean) => {
    setSelected((prev) => {
      const next = new Set(prev)
      if (checked) next.add(name)
      else next.delete(name)
      return next
    })
  }

  const toggleGroup = (groupVoices: PiperVoice[], checked: boolean) => {
    setSelected((prev) => {
      const next = new Set(prev)
      for (const v of groupVoices) {
        if (v.installed) continue
        if (checked) next.add(v.name)
        else next.delete(v.name)
      }
      return next
    })
  }

  const downloadSelected = () => {
    const names = [...selected]
    if (!names.length) return
    onDownload(names)
    setSelected(new Set())
  }

  const downloadAllFiltered = () => {
    const names = selectableFiltered.map((v) => v.name)
    if (!names.length) return
    if (!window.confirm(`Download ${names.length} voices (~${formatBytes(names.reduce((s, n) => s + (voices.find((v) => v.name === n)?.approx_bytes ?? 0), 0))})?`)) return
    onDownload(names)
    setSelected(new Set())
  }

  const busy = downloadingKey !== null

  return (
    <div className="space-y-3 rounded-lg border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant={data?.installed_count ? 'secondary' : 'outline'}>
          {data?.installed_count ?? 0} / {data?.total_count ?? 0} installed
        </Badge>
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={busy}
          onClick={() => onDownload([])}
        >
          {downloadingKey === '__default__' ? <Spinner className="size-4" /> : <Download className="size-4" />}
          Download recommended
        </Button>
        <Button type="button" size="sm" variant="outline" onClick={onRefresh} disabled={isFetching}>
          {isFetching ? <Spinner className="size-4" /> : <RefreshCw className="size-4" />}
          Refresh
        </Button>
        <div className="ml-auto flex items-center gap-2">
          <FieldLabel htmlFor="piper-full-library" className="text-muted-foreground text-xs">
            Full library (all languages)
          </FieldLabel>
          <Switch
            id="piper-full-library"
            checked={fullLibrary}
            disabled={isFetching}
            onCheckedChange={onToggleFullLibrary}
          />
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-40 flex-1">
          <Search className="text-muted-foreground pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2" />
          <Input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Filter by name, language, locale or speaker…"
            className="h-8 pl-7 text-sm"
            aria-label="Filter voices"
          />
        </div>
        <Select value={language} onValueChange={setLanguage}>
          <SelectTrigger size="sm" className="w-40" aria-label="Language filter">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              <SelectItem value={ALL}>All languages</SelectItem>
              {languages.map((code) => (
                <SelectItem key={code} value={code}>
                  {languageLabel(code)} ({code})
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>
        <Select value={quality} onValueChange={setQuality}>
          <SelectTrigger size="sm" className="w-32" aria-label="Quality filter">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              <SelectItem value={ALL}>All qualities</SelectItem>
              {qualities.map((q) => (
                <SelectItem key={q} value={q}>
                  {q}
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>
        <Button
          type="button"
          size="sm"
          variant={installedOnly ? 'secondary' : 'outline'}
          onClick={() => setInstalledOnly((v) => !v)}
        >
          Installed only
        </Button>
      </div>

      <Alert>
        <AlertTitle className="flex items-center gap-2">
          <Globe2 className="size-4" />
          {fullLibrary ? 'Full upstream library' : 'Official English set'}
        </AlertTitle>
        <AlertDescription>
          {data?.tedim_note ??
            'There is no official Tedim/Zolai Piper voice model yet. You can still download and preview other Piper voices, or use hosted providers for Tedim/Zolai output.'}
          {fullLibrary && data?.inventory_source ? (
            <span className="text-muted-foreground mt-1 block text-xs">
              Inventory: {data.inventory_source} · {data.total_count} voices · {languages.length} languages
            </span>
          ) : null}
        </AlertDescription>
      </Alert>

      {selected.size > 0 ? (
        <div className="bg-muted/50 flex flex-wrap items-center gap-2 rounded-md border p-2">
          <Badge variant="default">
            <ListChecks className="mr-1 inline size-3" />
            {selected.size} selected
          </Badge>
          <span className="text-muted-foreground text-xs">~{formatBytes(pendingBytes)}</span>
          <Button type="button" size="sm" disabled={busy} onClick={downloadSelected}>
            {busy ? <Spinner className="size-4" /> : <Download className="size-4" />}
            Download selected
          </Button>
          <Button type="button" size="sm" variant="ghost" onClick={() => setSelected(new Set())}>
            Clear
          </Button>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={busy || selectableFiltered.length === 0}
          onClick={() => toggleGroup(filtered, true)}
        >
          Select all ({selectableFiltered.length})
        </Button>
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={busy || selectableFiltered.length === 0}
          onClick={downloadAllFiltered}
        >
          <Download className="size-4" />
          Download all shown
        </Button>
        {fullLibrary ? (
          <Button type="button" size="sm" variant="ghost" onClick={onRefreshInventory} disabled={isFetching}>
            <RefreshCw className={isFetching ? 'size-3.5 animate-spin' : 'size-3.5'} />
            Refresh inventory
          </Button>
        ) : null}
        <span className="text-muted-foreground ml-auto text-xs">
          Showing {filtered.length} of {voices.length}
        </span>
      </div>

      <div className="max-h-72 space-y-2 overflow-auto pr-1">
        {isLoading ? (
          <div className="text-muted-foreground flex items-center gap-2 p-2 text-sm">
            <Spinner className="size-4" /> Loading Piper voices…
          </div>
        ) : null}
        {!isLoading && groups.length === 0 ? (
          <p className="text-muted-foreground p-2 text-sm">No voices match the current filters.</p>
        ) : null}
        {groups.map(([langCode, groupVoices]) => {
          const groupPending = groupVoices.filter((v) => !v.installed)
          const groupSelectedAll = groupPending.length > 0 && groupPending.every((v) => selected.has(v.name))
          return (
            <div key={langCode}>
              <div className="bg-muted/40 sticky top-0 z-10 flex items-center gap-2 rounded-md px-2 py-1 text-xs font-semibold">
                <Checkbox
                  checked={groupSelectedAll}
                  disabled={groupPending.length === 0}
                  onCheckedChange={(checked) => toggleGroup(groupVoices, checked === true)}
                  aria-label={`Select all ${languageLabel(langCode)} voices`}
                />
                {languageLabel(langCode)} ({langCode})
                <span className="text-muted-foreground font-normal">
                  {groupVoices.filter((v) => v.installed).length}/{groupVoices.length} installed
                </span>
              </div>
              <div className="space-y-1">
                {groupVoices.map((v) => {
                  const isBusy = downloadingKey === v.name
                  const isSelected = selected.has(v.name)
                  const isExpanded = expanded === v.name
                  return (
                    <div
                      key={v.name}
                      className={`rounded-md px-2 py-1 text-sm hover:bg-muted/40 ${
                        selectedVoice === v.name ? 'bg-muted/60 ring-primary/40 ring-1' : ''
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-2">
                          {!v.installed ? (
                            <Checkbox
                              checked={isSelected}
                              disabled={busy}
                              onCheckedChange={(checked) => toggleOne(v.name, checked === true)}
                              aria-label={`Select ${v.name}`}
                            />
                          ) : (
                            <span className="inline-flex size-4 items-center justify-center">
                              <Check className="text-primary size-3.5" />
                            </span>
                          )}
                          <button
                            type="button"
                            className="min-w-0 text-left"
                            onClick={() => setExpanded(isExpanded ? null : v.name)}
                            title="Show details"
                          >
                            <div className="truncate font-medium">{v.name}</div>
                            <div className="text-muted-foreground text-xs">
                              {v.locale} · {v.quality} · {formatBytes(v.approx_bytes)}
                            </div>
                          </button>
                        </div>
                        {v.installed ? (
                          <div className="flex items-center gap-1">
                            {selectedVoice === v.name ? <Badge>Selected</Badge> : null}
                            <Button
                              type="button"
                              size="icon"
                              variant="ghost"
                              className="size-8"
                              title={previewingKey === `piper:${v.name}` ? 'Stop preview' : `Preview ${v.name}`}
                              onClick={() => onPreview(v)}
                            >
                              {previewingKey === `piper:${v.name}` ? <Square className="size-3.5" /> : <Play className="size-3.5" />}
                            </Button>
                            <Button
                              type="button"
                              size="sm"
                              variant={selectedVoice === v.name ? 'secondary' : 'ghost'}
                              onClick={() => onPickVoice(v.name)}
                            >
                              Use
                            </Button>
                            <Badge variant="secondary">Installed</Badge>
                          </div>
                        ) : (
                          <Button
                            type="button"
                            size="sm"
                            variant="ghost"
                            disabled={busy}
                            onClick={() => onDownload([v.name])}
                          >
                            {isBusy ? <Spinner className="size-4" /> : <Download className="size-4" />}
                            Download
                          </Button>
                        )}
                      </div>
                      {isExpanded ? (
                        <div className="text-muted-foreground mt-1 grid grid-cols-2 gap-x-4 gap-y-0.5 pl-6 text-xs sm:grid-cols-3">
                          <span>Speaker: {v.speaker}</span>
                          <span>Locale: {v.locale}</span>
                          <span>Quality: {v.quality}</span>
                          <span>Size: ~{formatBytes(v.approx_bytes)}</span>
                          <span>Tier: {v.tier}</span>
                          <span>Upstream: {v.upstream}</span>
                          {v.local?.path ? (
                            <span className="col-span-2 truncate sm:col-span-3" title={v.local.path}>
                              Path: {v.local.path}
                            </span>
                          ) : null}
                          <span className="col-span-2 sm:col-span-3">{v.limit_note}</span>
                        </div>
                      ) : null}
                    </div>
                  )
                })}
              </div>
            </div>
          )
        })}
      </div>
      {data?.voices_dir ? (
        <FieldDescription className="truncate">Voices dir: {data.voices_dir}</FieldDescription>
      ) : null}
    </div>
  )
}
