import type { GuestId, GuestUniverseData } from '../state/guests/model'
import { hasCompanion, relationshipError, type RelationKind } from '../state/guests/rules'
import type { LayoutPoint } from './layout'
import type {
  EmphasisState,
  LinkKind,
  NodeState,
  Position2,
  UniverseCluster,
  UniverseLink,
  UniverseNode,
  UniverseView,
} from './types'

export interface ConnectDraft {
  readonly kind: RelationKind
  readonly mutual: boolean
  readonly targetId: GuestId | null
}

export interface FocusInput {
  readonly selectedId: GuestId | null
  /** Relationship being composed from the selected guest. */
  readonly connect: ConnectDraft | null
  /** Guests matching search and filters; null when no filter is active. */
  readonly matches: ReadonlySet<GuestId> | null
}

const PREVIEW_KIND: Record<RelationKind, LinkKind> = {
  prefer: 'preview-prefer',
  apart: 'preview-apart',
  household: 'preview-household',
  together: 'preview-household',
}

/** Combine data, layout and focus into what the renderers draw. */
export function buildView(
  data: GuestUniverseData,
  layout: ReadonlyMap<GuestId, LayoutPoint>,
  overrides: Readonly<Record<GuestId, Position2>>,
  focus: FocusInput,
): UniverseView {
  const { selectedId, connect, matches } = focus
  const selected = selectedId ? data.guests.find((g) => g.id === selectedId) : undefined

  // Relations of the selected guest.
  const related = new Map<GuestId, NodeState>()
  if (selected) {
    if (selected.householdId)
      for (const g of data.guests)
        if (g.householdId === selected.householdId && g.id !== selected.id) related.set(g.id, 'household')
    for (const c of data.companions) {
      if (c.guestId === selected.id) related.set(c.companionId, 'prefer')
      if (c.companionId === selected.id) related.set(c.guestId, 'prefer')
    }
    for (const k of data.keepApart) {
      if (k.a === selected.id) related.set(k.b, 'apart')
      if (k.b === selected.id) related.set(k.a, 'apart')
    }
  }

  const nodeState = (id: GuestId): NodeState => {
    if (id === selectedId) return 'selected'
    if (selected && connect) {
      if (id === connect.targetId) return 'target'
      return relationshipError(data, connect.kind, selected.id, id, { mutual: connect.mutual })
        ? 'invalid'
        : 'candidate'
    }
    if (selected) return related.get(id) ?? 'dim'
    if (matches && !matches.has(id)) return 'muted'
    return 'idle'
  }

  let radius = 4
  const nodes: UniverseNode[] = data.guests.map((g) => {
    const p = layout.get(g.id) ?? { x: 0, y: 0, z: 0 }
    const o = overrides[g.id]
    const x = o?.x ?? p.x
    const z = o?.z ?? p.z
    radius = Math.max(radius, Math.hypot(x, z) + 1.5)
    return { id: g.id, label: g.fullName, rsvp: g.rsvp, x, y: p.y, z, state: nodeState(g.id) }
  })

  const clusters: UniverseCluster[] = data.households
    .map((h) => {
      const memberIds = data.guests.filter((g) => g.householdId === h.id).map((g) => g.id)
      let state: EmphasisState = 'idle'
      if (selected) state = selected.householdId === h.id ? 'active' : 'dim'
      else if (matches && !memberIds.some((id) => matches.has(id))) state = 'dim'
      return { id: h.id, name: h.name, seatTogether: h.seatTogether, memberIds, state }
    })
    .filter((c) => c.memberIds.length > 0)

  const linkState = (a: GuestId, b: GuestId): EmphasisState => {
    if (selected) return a === selected.id || b === selected.id ? 'active' : 'dim'
    if (matches && !(matches.has(a) || matches.has(b))) return 'dim'
    return 'idle'
  }

  const links: UniverseLink[] = []
  for (const c of data.companions) {
    const mutual = hasCompanion(data, c.companionId, c.guestId)
    if (mutual && c.guestId > c.companionId) continue // draw a mutual pair once
    links.push({
      id: c.id,
      kind: mutual ? 'mutual' : 'prefer',
      from: c.guestId,
      to: c.companionId,
      state: linkState(c.guestId, c.companionId),
    })
  }
  for (const k of data.keepApart)
    links.push({ id: k.id, kind: 'apart', from: k.a, to: k.b, state: linkState(k.a, k.b) })

  if (selected && connect?.targetId)
    links.push({
      id: 'preview',
      kind: PREVIEW_KIND[connect.kind],
      from: selected.id,
      to: connect.targetId,
      state: 'active',
    })

  return { nodes, clusters, links, radius }
}
