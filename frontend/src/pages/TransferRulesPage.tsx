/**
 * TransferRulesPage — cluster transfer policy (ARKM_config ServerRules.*).
 *
 * ARKM-TransferManager matches every transfer on the server types of the two
 * maps (ARKM_servers.server_type): the most specific rule wins, and a pair
 * with no rule gets the default level. The plugin reads both keys when a
 * server starts, so a change applies after that map's next restart.
 *
 * Every change rewrites the whole policy (PUT is require_operator server
 * side); viewers see it read-only. The level select replaces the cell of the
 * row being edited, Enter saves and Escape cancels.
 */
import { useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { arkTransferRulesApi, type TransferPolicy, type TransferTypeRule } from '../services/api'
import { extractError } from '../utils/errors'
import type { AuthUser } from '../types'
import {
  ArrowRight, ArrowRightLeft, Edit2, Plus, RefreshCw, RotateCw, Save,
  Shield, ShieldAlert, ShieldBan, ShieldCheck, Trash2, X,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import {
  Alert, Badge, Button, Card, EmptyState, Field, IconButton, PageHeader,
  Select, Spinner, StatTile, Table, TableMessageRow, useConfirm, useToast,
  type BadgeTone,
} from '../components/ui'
import { usePending } from '../hooks/usePending'

/**
 * Levels are a severity ramp, not a category: allowed -> blocked. Each one
 * carries its own icon and its written label, so the tone is never the only
 * thing telling them apart. `value` is the string the plugin parses.
 */
const TRANSFER_LEVEL_META: { value: string; tone: BadgeTone; icon: LucideIcon; tkey: string }[] = [
  { value: 'full', tone: 'success', icon: ShieldCheck, tkey: 'full' },
  { value: 'survivor_inventory', tone: 'info', icon: Shield, tkey: 'survivorInv' },
  { value: 'survivor_only', tone: 'warning', icon: ShieldAlert, tkey: 'survivorOnly' },
  { value: 'blocked', tone: 'danger', icon: ShieldBan, tkey: 'blocked' },
]

const EMPTY_POLICY: TransferPolicy = {
  rules: [], default_level: 'full', levels: [], server_types: [], overridden_on: [],
}

interface Props {
  currentUser?: AuthUser | null
}

export default function TransferRulesPage({ currentUser }: Props) {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  // Saving the policy is require_operator server side.
  const canOperate = currentUser?.role === 'admin' || currentUser?.role === 'operator'
  // Keyed by row index; -1 is the default-level select.
  const pending = usePending<number>()

  const TRANSFER_LEVELS = useMemo(() => TRANSFER_LEVEL_META.map(m => ({
    ...m,
    label: t(`transferRules.levels.${m.tkey}.label`),
    desc: t(`transferRules.levels.${m.tkey}.desc`),
  })), [t])

  const [policy, setPolicy] = useState<TransferPolicy>(EMPTY_POLICY)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [showAdd, setShowAdd] = useState(false)
  const [addError, setAddError] = useState('')
  // Per-picker rejections: the form is noValidate, so nothing else stops an
  // empty or duplicate rule before the PUT.
  const [addFieldErrors, setAddFieldErrors] = useState<{ source?: string; dest?: string }>({})
  const [adding, setAdding] = useState(false)
  const sourceRef = useRef<HTMLSelectElement>(null)
  const destRef = useRef<HTMLSelectElement>(null)
  const [editingIndex, setEditingIndex] = useState<number | null>(null)
  const [editLevel, setEditLevel] = useState('full')
  const [newRule, setNewRule] = useState<TransferTypeRule>({ source: '', dest: '', level: 'blocked' })

  const rules = policy.rules

  async function loadData() {
    setLoading(true)
    try {
      const res = await arkTransferRulesApi.get()
      setPolicy(res.data)
      setLoadError('')
    } catch (e: unknown) {
      setLoadError(extractError(e, t('transferRules.loadFailed')))
    } finally { setLoading(false) }
  }

  useEffect(() => { loadData() }, [])

  /** Rewrites both keys; the caller shows its own toast. */
  async function savePolicy(nextRules: TransferTypeRule[], defaultLevel: string) {
    await arkTransferRulesApi.save({ rules: nextRules, default_level: defaultLevel })
    await loadData()
  }

  // '*' first, then every type a server uses or a rule names.
  const typeOptions = [...new Set(['*', ...policy.server_types, ...rules.flatMap(r => [r.source, r.dest])])]

  function typeLabel(type: string): string {
    return type === '*' ? t('transferRules.anyType') : t('transferRules.serverTypePrefix', { type })
  }

  function getLevelInfo(level: string) {
    return TRANSFER_LEVELS.find(l => l.value === level) || TRANSFER_LEVELS[0]
  }

  async function handleAdd(e: FormEvent) {
    e.preventDefault()
    const errors: { source?: string; dest?: string } = {}
    if (!newRule.source) errors.source = t('transferRules.form.errorRequired')
    if (!newRule.dest) errors.dest = t('transferRules.form.errorRequired')
    // The plugin takes the first matching rule, so a second one would be dead.
    if (!errors.source && !errors.dest
        && rules.some(r => r.source === newRule.source && r.dest === newRule.dest)) {
      errors.dest = t('transferRules.form.errorDuplicate')
    }
    setAddFieldErrors(errors)
    if (errors.source) { sourceRef.current?.focus(); return }
    if (errors.dest) { destRef.current?.focus(); return }
    setAddError('')
    setAdding(true)
    try {
      await savePolicy([...rules, newRule], policy.default_level)
      setShowAdd(false)
      setNewRule({ source: '', dest: '', level: 'blocked' })
      setAddFieldErrors({})
      toast.success(t('transferRules.success.created'))
    } catch (e: unknown) {
      setAddError(extractError(e, t('transferRules.form.createFailed')))
    } finally {
      setAdding(false)
    }
  }

  function startEdit(index: number) {
    setEditingIndex(index)
    setEditLevel(rules[index].level)
  }

  async function saveEdit() {
    if (editingIndex == null) return
    const index = editingIndex
    try {
      await pending.run(index, () => savePolicy(
        rules.map((r, i) => (i === index ? { ...r, level: editLevel } : r)), policy.default_level))
      setEditingIndex(null)
      toast.success(t('transferRules.success.updated'))
    } catch (e: unknown) {
      toast.error(extractError(e, t('transferRules.updateFailed')))
    }
  }

  async function handleDelete(index: number) {
    const rule = rules[index]
    const ok = await confirm({
      title: t('transferRules.confirmDelete'),
      description: t('transferRules.confirmDeletePair', {
        source: typeLabel(rule.source),
        dest: typeLabel(rule.dest),
      }),
      confirmLabel: t('transferRules.confirmDeleteAction'),
      tone: 'danger',
    })
    if (!ok) return
    try {
      await pending.run(index, () => savePolicy(rules.filter((_, i) => i !== index), policy.default_level))
      toast.success(t('transferRules.success.deleted'))
    } catch (e: unknown) {
      toast.error(extractError(e, t('transferRules.deleteFailed')))
    }
  }

  async function handleDefaultChange(level: string) {
    try {
      await pending.run(-1, () => savePolicy(rules, level))
      toast.success(t('transferRules.defaultSaved'))
    } catch (e: unknown) {
      toast.error(extractError(e, t('transferRules.updateFailed')))
    }
  }

  /** Enter commits the inline edit, Escape abandons it. */
  function onEditKeyDown(e: KeyboardEvent<HTMLElement>) {
    if (e.key === 'Enter') { e.preventDefault(); void saveEdit() }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); setEditingIndex(null) }
  }

  const levelCounts = TRANSFER_LEVELS.map(l => ({
    ...l,
    count: rules.filter(r => r.level === l.value).length,
  }))

  return (
    <div className="l-page">
      <PageHeader
        title={t('transferRules.heading')}
        icon={ArrowRightLeft}
        description={t('transferRules.subtitle', { count: rules.length })}
        actions={
          <>
            {canOperate && (
              <Button
                variant="primary"
                icon={Plus}
                aria-expanded={showAdd}
                onClick={() => { setShowAdd(v => !v); setAddError(''); setAddFieldErrors({}) }}
              >
                {t('transferRules.newButton')}
              </Button>
            )}
            <IconButton icon={RefreshCw} label={t('common.refresh')} loading={loading} onClick={loadData} />
          </>
        }
      />

      {loadError && (
        <Alert
          tone="danger"
          title={t('transferRules.loadFailed')}
          actions={<Button size="sm" icon={RotateCw} onClick={loadData}>{t('common.retry')}</Button>}
          onDismiss={() => setLoadError('')}
        >
          {loadError}
        </Alert>
      )}

      <Alert tone="info">{t('transferRules.restartNote')}</Alert>

      {policy.overridden_on.length > 0 && (
        <Alert tone="warning">
          {t('transferRules.overriddenOn', { servers: policy.overridden_on.join(', ') })}
        </Alert>
      )}

      <div className="l-grid--stats">
        {levelCounts.map(l => (
          <StatTile key={l.value} label={l.label} value={l.count} icon={l.icon} meta={l.desc} loading={loading} />
        ))}
      </div>

      <Card title={t('transferRules.defaultTitle')}>
        <Field label={t('transferRules.form.levelLabel')} hint={t('transferRules.defaultHint')}>
          <Select
            value={policy.default_level}
            disabled={!canOperate || loading || pending.isPending(-1)}
            onChange={e => void handleDefaultChange(e.target.value)}
          >
            {TRANSFER_LEVELS.map(l => (
              <option key={l.value} value={l.value}>{l.label} — {l.desc}</option>
            ))}
          </Select>
        </Field>
      </Card>

      {showAdd && canOperate && (
        <Card title={t('transferRules.form.heading')} icon={Plus}>
          <form className="l-stack" onSubmit={handleAdd} noValidate>
            {addError && <Alert tone="danger">{addError}</Alert>}
            <div className="l-grid--form">
              <Field label={t('transferRules.form.sourceLabel')} error={addFieldErrors.source} required>
                <Select
                  ref={sourceRef}
                  required
                  value={newRule.source}
                  onChange={e => {
                    setNewRule({ ...newRule, source: e.target.value })
                    setAddFieldErrors({})
                  }}
                >
                  <option value="">{t('transferRules.form.selectPlaceholder')}</option>
                  {typeOptions.map(o => <option key={o} value={o}>{typeLabel(o)}</option>)}
                </Select>
              </Field>
              <Field label={t('transferRules.form.destLabel')} error={addFieldErrors.dest} required>
                <Select
                  ref={destRef}
                  required
                  value={newRule.dest}
                  onChange={e => {
                    setNewRule({ ...newRule, dest: e.target.value })
                    setAddFieldErrors({})
                  }}
                >
                  <option value="">{t('transferRules.form.selectPlaceholder')}</option>
                  {typeOptions.map(o => <option key={o} value={o}>{typeLabel(o)}</option>)}
                </Select>
              </Field>
              <Field label={t('transferRules.form.levelLabel')}>
                <Select
                  value={newRule.level}
                  onChange={e => setNewRule({ ...newRule, level: e.target.value })}
                >
                  {TRANSFER_LEVELS.map(l => (
                    <option key={l.value} value={l.value}>{l.label} — {l.desc}</option>
                  ))}
                </Select>
              </Field>
            </div>
            <div className="l-cluster l-cluster--end">
              <Button variant="ghost" onClick={() => { setShowAdd(false); setAddFieldErrors({}) }}>
                {t('transferRules.form.cancel')}
              </Button>
              <Button type="submit" variant="primary" loading={adding} loadingLabel={t('transferRules.form.creating')}>
                {t('transferRules.form.create')}
              </Button>
            </div>
          </form>
        </Card>
      )}

      <Card title={t('transferRules.listTitle')} flush>
        <Table label={t('transferRules.listTitle')} minWidth={720}>
          <thead>
            <tr>
              <th scope="col">{t('transferRules.table.source')}</th>
              <th scope="col">{t('transferRules.table.dest')}</th>
              <th scope="col">{t('transferRules.table.level')}</th>
              <th scope="col" className="u-text-end">{t('transferRules.table.actions')}</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <TableMessageRow colSpan={4}><Spinner block label={t('transferRules.loading')} /></TableMessageRow>
            ) : rules.length === 0 ? (
              <TableMessageRow colSpan={4}>
                <EmptyState
                  icon={ArrowRightLeft}
                  title={t('transferRules.empty.title')}
                  description={t('transferRules.empty.hint')}
                />
              </TableMessageRow>
            ) : rules.map((rule, index) => {
              const isEditing = editingIndex === index
              const lvl = getLevelInfo(rule.level)
              const pair = { source: typeLabel(rule.source), dest: typeLabel(rule.dest) }
              return (
                <tr key={`${rule.source}->${rule.dest}`}>
                  <td>{pair.source}</td>
                  <td>
                    <ArrowRight size={16} strokeWidth={1.75} aria-hidden="true" className="u-muted" />
                    {' '}
                    {pair.dest}
                  </td>
                  <td>
                    {isEditing ? (
                      <Select
                        size="sm"
                        aria-label={t('transferRules.table.level')}
                        value={editLevel}
                        onChange={e => setEditLevel(e.target.value)}
                        onKeyDown={onEditKeyDown}
                      >
                        {TRANSFER_LEVELS.map(l => <option key={l.value} value={l.value}>{l.label}</option>)}
                      </Select>
                    ) : (
                      <Badge tone={lvl.tone} icon={lvl.icon}>{lvl.label}</Badge>
                    )}
                  </td>
                  <td>
                    <div className="ui-row-actions">
                      {isEditing ? (
                        <>
                          <IconButton
                            size="sm"
                            icon={Save}
                            label={t('transferRules.tooltip.save')}
                            loading={pending.isPending(index)}
                            onClick={saveEdit}
                          />
                          <IconButton
                            size="sm"
                            icon={X}
                            label={t('transferRules.tooltip.cancel')}
                            onClick={() => setEditingIndex(null)}
                          />
                        </>
                      ) : canOperate ? (
                        <>
                          <IconButton
                            size="sm"
                            icon={Edit2}
                            label={t('transferRules.tooltip.editPair', pair)}
                            disabled={editingIndex !== null}
                            onClick={() => startEdit(index)}
                          />
                          <IconButton
                            size="sm"
                            icon={Trash2}
                            tone="danger"
                            label={t('transferRules.tooltip.deletePair', pair)}
                            loading={pending.isPending(index)}
                            onClick={() => handleDelete(index)}
                          />
                        </>
                      ) : null}
                    </div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </Table>
      </Card>
    </div>
  )
}
