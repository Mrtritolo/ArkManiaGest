/**
 * DecayMapsCard — what DecayManager does on each map.
 *
 * One row per server the plugin knows (ARKM_servers), not per panel instance:
 * a map the panel has no instance for still shows up, flagged, because the
 * per-map commands above need one.
 */
import { useTranslation } from 'react-i18next'
import { CircleCheck, CircleMinus, Map as MapIcon, TriangleAlert } from 'lucide-react'
import type { DecayMapRow, DecayRules } from '../../../services/api'
import type { ServerInstance } from '../../../types'
import { Badge, Card, EmptyState, Spinner, Table, TableMessageRow } from '../../../components/ui'

interface Props {
  maps: DecayMapRow[]
  rules: DecayRules | null
  instances: ServerInstance[]
  loading: boolean
}

/** Instances and plugin servers only share the map name, spelled either way. */
const mapKey = (m: string | null | undefined) => (m ?? '').toLowerCase().replace(/_wp$/, '')

export function DecayMapsCard({ maps, rules, instances, loading }: Props) {
  const { t } = useTranslation()
  const withInstance = new Set(instances.map(i => mapKey(i.map_name)))

  const onOff = (on: boolean, label?: string) => on
    ? <Badge tone="success" icon={CircleCheck}>{label ?? t('decay.maps.on')}</Badge>
    : <Badge icon={CircleMinus}>{t('decay.maps.off')}</Badge>

  const footer = rules && (
    <div className="l-stack l-stack--sm u-text-sm">
      <p>
        {t('decay.maps.rules', { days: rules.default_days })}
        {rules.groups.map(g => ` · ${t('decay.maps.groupRule', { group: g.group, days: g.days })}`).join('')}
        {rules.protect_online && ` · ${t('decay.maps.protectOnline')}`}
      </p>
      <p className="u-muted">{t('decay.maps.legend')}</p>
    </div>
  )

  return (
    <Card
      title={t('decay.maps.title')}
      icon={MapIcon}
      flush
      actions={loading && maps.length > 0 ? <Spinner /> : undefined}
      footer={footer}
    >
      <Table label={t('decay.maps.title')} minWidth={1040}>
        <thead>
          <tr>
            <th scope="col">{t('decay.maps.table.map')}</th>
            <th scope="col">{t('decay.maps.table.status')}</th>
            <th scope="col">{t('decay.maps.table.decay')}</th>
            <th scope="col">{t('decay.maps.table.autoPurge')}</th>
            <th scope="col">{t('decay.maps.table.tierDecay')}</th>
            <th scope="col">{t('decay.maps.table.unclaimed')}</th>
            <th scope="col" className="u-text-end">{t('decay.maps.table.pending')}</th>
            <th scope="col" className="u-text-end">{t('decay.maps.table.purged')}</th>
            <th scope="col">{t('decay.maps.table.commands')}</th>
          </tr>
        </thead>
        <tbody>
          {loading && maps.length === 0 ? (
            <TableMessageRow colSpan={9}><Spinner block label={t('decay.loading')} /></TableMessageRow>
          ) : maps.length === 0 ? (
            <TableMessageRow colSpan={9}>
              <EmptyState icon={MapIcon} title={t('decay.maps.empty')} />
            </TableMessageRow>
          ) : maps.map(m => (
            <tr key={m.server_key}>
              <td>
                <div className="l-cluster">
                  <span>{m.display_name}</span>
                  <span className="u-text-sm u-muted">{m.map_name.replace(/_WP$/, '')}</span>
                  {m.has_override && <Badge tone="accent">{t('decay.maps.override')}</Badge>}
                </div>
              </td>
              <td>
                {m.online
                  ? <Badge tone="success" dot>{t('decay.maps.online')}</Badge>
                  : <Badge dot>{t('decay.maps.offline')}</Badge>}
              </td>
              <td>{onOff(m.enabled)}</td>
              <td>{onOff(m.auto_purge)}</td>
              <td>{onOff(m.tier_decay)}</td>
              <td>{onOff(m.unclaimed_dinos, t('decay.maps.afterHours', { hours: m.unclaimed_dino_hours }))}</td>
              <td className="u-num u-text-end">{m.pending}</td>
              <td className="u-num u-text-end">{m.purged_last_7d}</td>
              <td>
                {withInstance.has(mapKey(m.map_name))
                  ? <Badge tone="success" icon={CircleCheck}>{t('decay.maps.instanceOk')}</Badge>
                  : <Badge tone="warning" icon={TriangleAlert}>{t('decay.maps.instanceMissing')}</Badge>}
              </td>
            </tr>
          ))}
        </tbody>
      </Table>
    </Card>
  )
}
