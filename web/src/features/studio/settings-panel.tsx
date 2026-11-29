import { useEffect, useState } from 'react'
import { KeyRound, Link2, RefreshCw, ShieldCheck, Trash2 } from 'lucide-react'

import {
  useClearSecretMutation,
  useCoreProvidersQuery,
  useCoreSettingsMutation,
  useCoreStatusQuery,
  useCoreSyncMutation,
  useRefreshCatalogsMutation,
  useSaveSettingsMutation,
  useSecretsQuery,
  useSettingsQuery,
  useSetSecretsMutation,
} from '@/hooks/use-api'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Separator } from '@/components/ui/separator'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'

/** Env names the studio accepts as session keys. Values are write-only. */
const KEY_GROUPS = [
  {
    label: 'Provider keys',
    fields: [
      { name: 'GEMINI_API_KEY', label: 'Gemini API key', hint: 'ZOLAI_TTS_GEMINI_API_KEY also works', secret: true },
      { name: 'OPENROUTER_API_KEY', label: 'OpenRouter API key', hint: 'Used for hosted TTS catalogs and calls', secret: true },
    ],
  },
  {
    label: 'Cloudflare R2 / S3-compatible',
    fields: [
      { name: 'ZOLAI_TTS_R2_BUCKET', label: 'R2 bucket', hint: 'Bucket name', secret: false },
      { name: 'ZOLAI_TTS_R2_ACCOUNT_ID', label: 'R2 account ID', hint: 'Cloudflare account id', secret: false },
      { name: 'ZOLAI_TTS_R2_ACCESS_KEY_ID', label: 'R2 access key ID', hint: 'S3-compatible access key', secret: true },
      { name: 'ZOLAI_TTS_R2_SECRET_ACCESS_KEY', label: 'R2 secret access key', hint: 'S3-compatible secret key', secret: true },
      { name: 'ZOLAI_TTS_R2_ENDPOINT_URL', label: 'R2 endpoint URL', hint: 'Optional custom endpoint', secret: false },
    ],
  },
  {
    label: 'AWS S3',
    fields: [
      { name: 'ZOLAI_TTS_S3_BUCKET', label: 'S3 bucket', hint: 'Bucket name', secret: false },
      { name: 'ZOLAI_TTS_S3_REGION', label: 'S3 region', hint: 'e.g. us-east-1', secret: false },
      { name: 'ZOLAI_TTS_S3_ACCESS_KEY_ID', label: 'S3 access key ID', hint: 'AWS access key', secret: true },
      { name: 'ZOLAI_TTS_S3_SECRET_ACCESS_KEY', label: 'S3 secret access key', hint: 'AWS secret key', secret: true },
      { name: 'ZOLAI_TTS_S3_ENDPOINT_URL', label: 'S3 endpoint URL', hint: 'Optional for S3-compatible services', secret: false },
    ],
  },
] as const

const TIER_OPTIONS = [
  { value: 'any', label: 'Any' },
  { value: 'free', label: 'Free only' },
  { value: 'paid', label: 'Paid only' },
]

const PRICE_OPTIONS = [
  { value: 'any', label: 'Any price' },
  { value: 'has_price', label: 'Has price' },
  { value: 'no_price', label: 'No price' },
] as const

export function SettingsPanel({ providers }: { providers: { name: string; label: string }[] }) {
  const settings = useSettingsQuery()
  const secrets = useSecretsQuery()
  const saveSettings = useSaveSettingsMutation()
  const setSecrets = useSetSecretsMutation()
  const clearSecret = useClearSecretMutation()
  const refreshCatalogs = useRefreshCatalogsMutation()

  const [tierPolicy, setTierPolicy] = useState<Record<string, string>>({})
  const [priceFilter, setPriceFilter] = useState<Record<string, string>>({})
  const [budget, setBudget] = useState({ daily_usd: '', monthly_usd: '', free_only: false })
  const [storage, setStorage] = useState<'local' | 'r2' | 's3' | 'auto'>('local')
  const [keyValues, setKeyValues] = useState<Record<string, string>>({})
  const [initialized, setInitialized] = useState(false)
  const [saved, setSaved] = useState<string | null>(null)

  // Seed local form state once the first settings response lands.
  useEffect(() => {
    if (!initialized && settings.data) {
      setTierPolicy(settings.data.tier_policy ?? {})
      setPriceFilter(settings.data.price_filter ?? {})
      setBudget({
        daily_usd: settings.data.budget?.daily_usd ? String(settings.data.budget.daily_usd) : '',
        monthly_usd: settings.data.budget?.monthly_usd ? String(settings.data.budget.monthly_usd) : '',
        free_only: Boolean(settings.data.budget?.free_only),
      })
      setStorage((settings.data.storage?.preferred as 'local' | 'r2' | 's3' | 'auto') ?? 'local')
      setInitialized(true)
    }
  }, [initialized, settings.data])

  const persist = () => {
    saveSettings.mutate(
      {
        tier_policy: tierPolicy,
        price_filter: priceFilter,
        budget: {
          daily_usd: Number(budget.daily_usd || 0),
          monthly_usd: Number(budget.monthly_usd || 0),
          free_only: budget.free_only,
        },
        storage: { preferred: storage },
      },
      { onSuccess: () => setSaved('Settings saved.') },
    )
  }

  const commitKey = (name: string) => {
    const value = keyValues[name]?.trim()
    if (!value) return
    setSecrets.mutate({ [name]: value }, { onSuccess: () => setKeyValues((prev) => ({ ...prev, [name]: '' })) })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ShieldCheck className="size-4" /> Settings
        </CardTitle>
        <CardDescription>
          Keys live in memory for this session only. Tier policy, budget and storage are stored in the
          studio database.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Tabs defaultValue="keys">
          <TabsList className="mb-4 flex h-auto w-full flex-wrap justify-start gap-1">
            <TabsTrigger value="keys">Keys</TabsTrigger>
            <TabsTrigger value="tiers">Tiers</TabsTrigger>
            <TabsTrigger value="budget">Budget</TabsTrigger>
            <TabsTrigger value="storage">Storage</TabsTrigger>
            <TabsTrigger value="core">Core</TabsTrigger>
          </TabsList>

          <TabsContent value="keys" className="space-y-4">
            {KEY_GROUPS.map((group) => (
              <div key={group.label} className="space-y-3">
                <p className="text-muted-foreground text-xs font-medium uppercase tracking-wide">{group.label}</p>
                {group.fields.map((field) => {
                  const state = secrets.data?.secrets?.[field.name]
                  return (
                    <Field key={field.name}>
                      <FieldLabel htmlFor={`key-${field.name}`}>
                        <span className="flex items-center gap-2">
                          <KeyRound className="size-3.5" /> {field.label}
                          {state?.present ? (
                            <Badge variant={state.source === 'session' ? 'default' : 'secondary'}>
                              {state.source === 'session' ? 'session' : 'environment'} · {state.hint}
                            </Badge>
                          ) : (
                            <Badge variant="outline">not set</Badge>
                          )}
                        </span>
                      </FieldLabel>
                      <div className="flex gap-2">
                        <Input
                          id={`key-${field.name}`}
                          type={field.secret ? 'password' : 'text'}
                          autoComplete="off"
                          placeholder={state?.present ? 'Present — type to replace' : field.hint}
                          value={keyValues[field.name] ?? ''}
                          onChange={(event) =>
                            setKeyValues((prev) => ({ ...prev, [field.name]: event.target.value }))
                          }
                        />
                        <Button
                          onClick={() => commitKey(field.name)}
                          disabled={!keyValues[field.name]?.trim() || setSecrets.isPending}
                        >
                          {setSecrets.isPending ? 'Saving…' : 'Save'}
                        </Button>
                        {state?.present && state.source === 'session' && (
                          <Button
                            variant="outline"
                            size="icon"
                            aria-label={`Clear ${field.label}`}
                            onClick={() => clearSecret.mutate(field.name)}
                          >
                            <Trash2 className="size-4" />
                          </Button>
                        )}
                      </div>
                      <FieldDescription>
                        {field.secret
                          ? 'Write-only secret. Stored in server memory for this session only; never written to DB, logs, or responses.'
                          : 'Stored in server memory for this session only; never written to DB or logs.'}
                      </FieldDescription>
                    </Field>
                  )
                })}
              </div>
            ))}
            <Separator />
            <Field>
              <FieldLabel>Catalog discovery</FieldLabel>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  onClick={() => refreshCatalogs.mutate(undefined)}
                  disabled={refreshCatalogs.isPending}
                >
                  <RefreshCw className={refreshCatalogs.isPending ? 'size-4 animate-spin' : 'size-4'} />
                  Refresh all providers
                </Button>
                {refreshCatalogs.data && (
                  <FieldDescription>
                    {Object.entries(refreshCatalogs.data.refreshed as Record<string, { models?: number }>)
                      .map(([name, value]) => `${name}: ${value.models ?? 0}`)
                      .join(' · ')}
                  </FieldDescription>
                )}
              </div>
              <FieldDescription>
                Models, voices and formats come from each provider's live API and are persisted to the
                database.
              </FieldDescription>
            </Field>
          </TabsContent>

          <TabsContent value="tiers" className="space-y-4">
            <p className="text-sm text-muted-foreground">
              Default model filters per provider. "Free only" and "Paid only" filter by tier; price filters let you
              limit to models with known published pricing or exclude them.
            </p>
            {providers.map((provider) => (
              <Field key={provider.name}>
                <FieldLabel>{provider.label}</FieldLabel>
                <div className="space-y-2">
                  <div className="flex flex-wrap gap-2" id={`tier-${provider.name}`}>
                    {TIER_OPTIONS.map((option) => (
                      <Button
                        key={option.value}
                        size="sm"
                        variant={(tierPolicy[provider.name] ?? 'any') === option.value ? 'default' : 'outline'}
                        onClick={() =>
                          setTierPolicy((prev) => ({ ...prev, [provider.name]: option.value }))
                        }
                      >
                        {option.label}
                      </Button>
                    ))}
                  </div>
                  <div className="flex flex-wrap gap-2" id={`price-${provider.name}`}>
                    {PRICE_OPTIONS.map((option) => (
                      <Button
                        key={option.value}
                        size="sm"
                        variant={(priceFilter[provider.name] ?? 'any') === option.value ? 'default' : 'outline'}
                        onClick={() =>
                          setPriceFilter((prev) => ({ ...prev, [provider.name]: option.value }))
                        }
                      >
                        {option.label}
                      </Button>
                    ))}
                  </div>
                </div>
              </Field>
            ))}
          </TabsContent>

          <TabsContent value="budget" className="space-y-4">
            <Field>
              <FieldLabel htmlFor="budget-daily">Daily limit (USD)</FieldLabel>
              <Input
                id="budget-daily"
                type="number"
                min="0"
                step="0.01"
                placeholder="0 = unlimited"
                value={budget.daily_usd}
                onChange={(event) => setBudget((prev) => ({ ...prev, daily_usd: event.target.value }))}
              />
              <FieldDescription>Checked before each paid call, using recorded usage.</FieldDescription>
            </Field>
            <Field>
              <FieldLabel htmlFor="budget-monthly">Monthly limit (USD)</FieldLabel>
              <Input
                id="budget-monthly"
                type="number"
                min="0"
                step="0.01"
                placeholder="0 = unlimited"
                value={budget.monthly_usd}
                onChange={(event) => setBudget((prev) => ({ ...prev, monthly_usd: event.target.value }))}
              />
            </Field>
            <Field orientation="horizontal">
              <Switch
                id="budget-free-only"
                checked={budget.free_only}
                onCheckedChange={(checked) => setBudget((prev) => ({ ...prev, free_only: checked }))}
              />
              <FieldLabel htmlFor="budget-free-only">Free-only mode</FieldLabel>
              <FieldDescription>
                Blocks billed calls and calls whose price is not published.
              </FieldDescription>
            </Field>
          </TabsContent>

          <TabsContent value="storage" className="space-y-4">
            <Field>
              <FieldLabel>Audio backend</FieldLabel>
              <div className="flex flex-wrap gap-2">
                {(['local', 'r2', 's3', 'auto'] as const).map((option) => (
                  <Button
                    key={option}
                    size="sm"
                    variant={storage === option ? 'default' : 'outline'}
                    onClick={() => setStorage(option)}
                  >
                    {option.toUpperCase()}
                  </Button>
                ))}
              </div>
              <FieldDescription>
                Configure credentials in the Keys tab. R2 uses ZOLAI_TTS_R2_*; S3 uses ZOLAI_TTS_S3_* or AWS_*.
                A local mirror is kept when a remote backend is active so playback works offline.
              </FieldDescription>
            </Field>
            <Card>
              <CardHeader>
                <CardTitle className="text-sm">Current backend</CardTitle>
              </CardHeader>
              <CardContent className="space-y-1 text-sm">
                <p>
                  Active: <Badge variant="secondary">{settings.data?.storage?.active ?? '—'}</Badge>
                </p>
                <p className="font-mono text-xs text-muted-foreground">
                  local root: {settings.data?.storage?.local?.root ?? '—'}
                </p>
                <p className="font-mono text-xs text-muted-foreground">
                  r2 bucket: {settings.data?.storage?.r2?.bucket || 'not configured'}
                </p>
                <p className="font-mono text-xs text-muted-foreground">
                  r2 endpoint: {settings.data?.storage?.r2?.endpoint || '—'}
                </p>
                <p className="font-mono text-xs text-muted-foreground">
                  db: {settings.data?.database?.dialect ?? '—'} · {settings.data?.database?.url ?? ''}
                </p>
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="core" className="space-y-4">
            <CoreConnection />
          </TabsContent>
        </Tabs>

        <Separator className="my-4" />
        <div className="flex items-center gap-3">
          <Button onClick={persist} disabled={saveSettings.isPending}>
            {saveSettings.isPending ? 'Saving…' : 'Save settings'}
          </Button>
          {saved && <span className="text-sm text-muted-foreground">{saved}</span>}
          {saveSettings.isError && (
            <span className="text-sm text-destructive">{(saveSettings.error as Error).message}</span>
          )}
        </div>
      </CardContent>
    </Card>
  )
}


/** zolai-core connection card: base URL, session key, status, provider sync. */
function CoreConnection() {
  const status = useCoreStatusQuery()
  const providers = useCoreProvidersQuery(status.data?.core.reachable ?? false)
  const saveCore = useCoreSettingsMutation()
  const syncCore = useCoreSyncMutation()
  const [baseUrl, setBaseUrl] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [savedNote, setSavedNote] = useState<string | null>(null)

  useEffect(() => {
    if (status.data && !baseUrl) setBaseUrl(status.data.core.base_url || '')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status.data])

  const core = status.data?.core
  const registry = status.data?.registry

  const save = () => {
    const payload: { base_url?: string; api_key?: string } = {}
    if (baseUrl.trim()) payload.base_url = baseUrl.trim()
    if (apiKey.trim()) payload.api_key = apiKey.trim()
    if (!Object.keys(payload).length) return
    saveCore.mutate(payload, {
      onSuccess: () => {
        setApiKey('')
        setSavedNote('Core connection saved.')
      },
    })
  }

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        zolai-core is the platform brain: provider settings (base URLs, models, tiers) come from its
        admin surface, and curated voices/batches publish to its TTS registry
        (tts_voices / tts_generations). The studio keeps its own run history either way.
      </p>

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge variant={core?.reachable ? 'secondary' : 'destructive'}>
          core {core?.reachable ? 'reachable' : 'offline'}
        </Badge>
        <Badge variant={core?.key_present ? 'secondary' : 'outline'}>
          key {core?.key_present ? 'set' : 'not set'}
        </Badge>
        <Badge variant={registry?.ok ? 'secondary' : 'outline'}>
          registry {registry?.ok ? `${registry.voices?.total ?? 0} voices` : 'unavailable'}
        </Badge>
        {Object.keys(status.data?.overrides ?? {}).length > 0 && (
          <Badge variant="default">{Object.keys(status.data?.overrides ?? {}).length} override(s) synced</Badge>
        )}
      </div>

      <Field>
        <FieldLabel htmlFor="core-base-url">
          <span className="flex items-center gap-2">
            <Link2 className="size-3.5" /> API base URL
          </span>
        </FieldLabel>
        <Input
          id="core-base-url"
          value={baseUrl}
          onChange={(event) => setBaseUrl(event.target.value)}
          placeholder="http://127.0.0.1:8000"
        />
        <FieldDescription>ZOLAI_API_BASE — where zolai-core's FastAPI app listens.</FieldDescription>
      </Field>

      <Field>
        <FieldLabel htmlFor="core-api-key">Platform API key</FieldLabel>
        <div className="flex gap-2">
          <Input
            id="core-api-key"
            type="password"
            autoComplete="off"
            placeholder={core?.key_present ? 'Present — type to replace' : 'ZOLAI_API_KEY (member scope)'}
            value={apiKey}
            onChange={(event) => setApiKey(event.target.value)}
          />
          <Button onClick={save} disabled={saveCore.isPending || (!baseUrl.trim() && !apiKey.trim())}>
            {saveCore.isPending ? 'Saving…' : 'Save'}
          </Button>
        </div>
        <FieldDescription>
          Write-only session secret (member scope for the TTS registry, settings:read for provider
          sync). Never persisted to disk; clearing the session or restarting wipes it.
        </FieldDescription>
      </Field>

      <Separator />

      <Field>
        <FieldLabel>Provider settings sync</FieldLabel>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            onClick={() => syncCore.mutate()}
            disabled={syncCore.isPending || !core?.reachable}
          >
            <RefreshCw className={syncCore.isPending ? 'size-4 animate-spin' : 'size-4'} />
            Pull from core
          </Button>
          {syncCore.data && (
            <FieldDescription>
              synced: {Object.entries(syncCore.data.overrides)
                .map(([name, entry]) => `${name}(${Object.keys(entry).join(',')})`)
                .join(' · ') || 'no overrides'}
            </FieldDescription>
          )}
        </div>
        <FieldDescription>
          Reads /api/v1/admin/ai-providers (masked) so Gemini/OpenRouter base URLs, selected models and
          tiers match what admins set in core. Precedence: CLI &gt; config &gt; env &gt; core &gt; defaults.
        </FieldDescription>
      </Field>

      {providers.data?.providers?.length ? (
        <table className="w-full text-xs">
          <thead>
            <tr className="text-muted-foreground text-left">
              <th className="py-1 pr-2 font-medium">Provider</th>
              <th className="py-1 pr-2 font-medium">Core row</th>
              <th className="py-1 pr-2 font-medium">Model</th>
              <th className="py-1 font-medium">Tier</th>
            </tr>
          </thead>
          <tbody>
            {providers.data.providers.map((row) => (
              <tr key={row.provider} className="border-t">
                <td className="py-1 pr-2 font-medium">{row.provider}</td>
                <td className="py-1 pr-2 font-mono">
                  {row.core_managed ? row.catalog_id : <span className="text-muted-foreground">local-only</span>}
                </td>
                <td className="py-1 pr-2 font-mono">{row.selected_model || '—'}</td>
                <td className="py-1">{row.tier || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}

      <Field>
        <FieldLabel>Shared registry store</FieldLabel>
        <p className="font-mono text-xs text-muted-foreground">{registry?.path ?? 'none (ZOLAI_DB_PATH unset)'}</p>
        {registry?.ok ? (
          <FieldDescription>
            voices: {registry.voices?.total ?? 0} ({registry.voices?.verified ?? 0} verified) ·
            generations: {registry.generations?.total ?? 0} ({registry.generations?.batches ?? 0} batches)
          </FieldDescription>
        ) : (
          <FieldDescription>{registry?.error ?? 'unavailable'}</FieldDescription>
        )}
      </Field>

      {savedNote && <span className="block text-sm text-muted-foreground">{savedNote}</span>}
      {(saveCore.isError || syncCore.isError) && (
        <span className="block text-sm text-destructive">
          {((saveCore.error ?? syncCore.error) as Error)?.message}
        </span>
      )}
    </div>
  )
}
