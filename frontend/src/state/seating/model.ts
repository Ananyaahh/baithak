import type { GuestId, GuestUniverseData } from '../guests/model'
import type { TableId, VenueLayout } from '../venue/model'
import type { OptimizationRunOut, PublicationOut, ServerConnection } from './api'

/**
 * A seating arrangement shown on Pages 5 and 6.
 *
 * Two kinds exist and are never mixed:
 * - `preview`: computed in this browser by a simple deterministic arranger
 *   (see arrange.ts). It is NOT the Baithak CP-SAT solver, carries no solver
 *   status and makes no optimality claim.
 * - `server`: assignments returned by the backend's optimization run, mapped
 *   back to local guests and tables through the connection file.
 */
export type SeatingKind = 'preview' | 'server'

export interface ServerResult {
  readonly connection: ServerConnection
  readonly run: OptimizationRunOut
  /** The candidate plan whose assignments are shown (null when the run returned none). */
  readonly planId: string | null
  readonly publication: PublicationOut | null
  /** Server assignments whose guest or table could not be matched locally. */
  readonly unmatched: number
}

export interface SeatingResult {
  readonly kind: SeatingKind
  readonly assignments: ReadonlyMap<GuestId, TableId>
  readonly includeInvited: boolean
  readonly createdAt: number
  /** True once the organizer has moved someone by hand (no longer the computed result). */
  readonly adjusted: boolean
  readonly server: ServerResult | null
  /** inputSignature() of the guests and venue it was computed from. */
  readonly inputKey: string
}

/** Everything an arrangement depends on; when it changes, the arrangement is out of date. */
export function inputSignature(data: GuestUniverseData, layout: VenueLayout): string {
  return JSON.stringify([
    data.guests.map((g) => [g.id, g.rsvp, g.householdId, g.requiresAccessibleSeating, g.preferredZone]),
    data.households.map((h) => [h.id, h.seatTogether]),
    data.companions.map((c) => [c.guestId, c.companionId]),
    data.keepApart.map((k) => [k.a, k.b]),
    layout.tables.map((t) => [t.id, t.seats, t.zoneId, t.accessible]),
    layout.zones.map((z) => [z.id, z.name]),
  ])
}

/** Objective weights; mirror the backend defaults (solver/domain.py ObjectiveWeights). */
export const DEFAULT_WEIGHTS = { preferred_zone: 10, companion: 10 } as const

export function includedGuests(data: GuestUniverseData, includeInvited: boolean) {
  return data.guests.filter((g) => g.rsvp === 'confirmed' || (includeInvited && g.rsvp === 'invited'))
}

export type ViolationRule = 'HC-1' | 'HC-2' | 'HC-3' | 'HC-4' | 'HC-5'

export interface Violation {
  readonly rule: ViolationRule
  readonly message: string
  readonly guestIds: readonly GuestId[]
  readonly tableId: TableId | null
}

export interface SoftTerm {
  readonly evaluated: number
  readonly satisfied: number
  readonly weight: number
  readonly contribution: number
}

export interface SeatingCheck {
  readonly violations: readonly Violation[]
  readonly companion: SoftTerm
  readonly preferredZone: SoftTerm
  readonly occupancy: ReadonlyMap<TableId, number>
  readonly seated: number
  readonly included: number
}

const RULE_TEXT: Record<ViolationRule, string> = {
  'HC-1': 'Every included guest sits at exactly one table',
  'HC-2': 'No table holds more guests than it has seats',
  'HC-3': 'Households marked “must sit together” share one table',
  'HC-4': 'Guests kept apart never share a table',
  'HC-5': 'Guests needing accessible seating sit at an accessible table',
}

export function ruleText(rule: ViolationRule): string {
  return RULE_TEXT[rule]
}

export function zoneMatches(layout: VenueLayout, tableId: TableId | undefined, preferred: string): boolean {
  if (!tableId || !preferred.trim()) return false
  const table = layout.tables.find((t) => t.id === tableId)
  const zone = table?.zoneId ? layout.zones.find((z) => z.id === table.zoneId) : undefined
  return !!zone && zone.name.trim().toLowerCase() === preferred.trim().toLowerCase()
}

/**
 * Check an arrangement against the hard rules the backend enforces (HC-1..HC-5;
 * pins and locks, HC-6/HC-7, are not used by this frontend) and score the two
 * soft terms the way docs/solver-objective.md defines them.
 */
export function checkSeating(
  data: GuestUniverseData,
  layout: VenueLayout,
  assignments: ReadonlyMap<GuestId, TableId>,
  includeInvited: boolean,
): SeatingCheck {
  const included = includedGuests(data, includeInvited)
  const includedIds = new Set(included.map((g) => g.id))
  const tables = new Map(layout.tables.map((t) => [t.id, t]))
  const violations: Violation[] = []
  const occupancy = new Map<TableId, number>()
  const name = (id: GuestId) => data.guests.find((g) => g.id === id)?.fullName ?? 'Unknown guest'

  for (const g of included) {
    const t = assignments.get(g.id)
    if (!t || !tables.has(t)) {
      violations.push({ rule: 'HC-1', message: `${g.fullName} has no seat.`, guestIds: [g.id], tableId: null })
      continue
    }
    occupancy.set(t, (occupancy.get(t) ?? 0) + 1)
    if (g.requiresAccessibleSeating && !tables.get(t)?.accessible)
      violations.push({
        rule: 'HC-5',
        message: `${g.fullName} needs accessible seating, but ${tables.get(t)?.name} is not accessible.`,
        guestIds: [g.id],
        tableId: t,
      })
  }
  for (const [t, n] of occupancy) {
    const table = tables.get(t)
    if (table && n > table.seats)
      violations.push({
        rule: 'HC-2',
        message: `${table.name} holds ${n} guests but has ${table.seats} seats.`,
        guestIds: [],
        tableId: t,
      })
  }
  for (const h of data.households) {
    if (!h.seatTogether) continue
    const members = included.filter((g) => g.householdId === h.id)
    const at = new Set(members.map((m) => assignments.get(m.id)).filter(Boolean))
    if (at.size > 1)
      violations.push({
        rule: 'HC-3',
        message: `The ${h.name} is split across ${at.size} tables.`,
        guestIds: members.map((m) => m.id),
        tableId: null,
      })
  }
  for (const k of data.keepApart) {
    if (!includedIds.has(k.a) || !includedIds.has(k.b)) continue
    const ta = assignments.get(k.a)
    if (ta && ta === assignments.get(k.b))
      violations.push({
        rule: 'HC-4',
        message: `${name(k.a)} and ${name(k.b)} are kept apart but share ${tables.get(ta)?.name}.`,
        guestIds: [k.a, k.b],
        tableId: ta,
      })
  }

  // Companion: one unit per unordered pair with at least one wish (both included).
  const pairs = new Set<string>()
  let together = 0
  for (const c of data.companions) {
    if (!includedIds.has(c.guestId) || !includedIds.has(c.companionId)) continue
    const key = [c.guestId, c.companionId].sort().join('|')
    if (pairs.has(key)) continue
    pairs.add(key)
    const ta = assignments.get(c.guestId)
    if (ta && ta === assignments.get(c.companionId)) together++
  }
  let zoneEval = 0
  let zoneSat = 0
  for (const g of included) {
    if (!g.preferredZone.trim()) continue
    // A preference naming a zone the venue does not have cannot be evaluated.
    if (!layout.zones.some((z) => z.name.trim().toLowerCase() === g.preferredZone.trim().toLowerCase())) continue
    zoneEval++
    if (zoneMatches(layout, assignments.get(g.id), g.preferredZone)) zoneSat++
  }

  return {
    violations,
    companion: {
      evaluated: pairs.size,
      satisfied: together,
      weight: DEFAULT_WEIGHTS.companion,
      contribution: together * DEFAULT_WEIGHTS.companion,
    },
    preferredZone: {
      evaluated: zoneEval,
      satisfied: zoneSat,
      weight: DEFAULT_WEIGHTS.preferred_zone,
      contribution: zoneSat * DEFAULT_WEIGHTS.preferred_zone,
    },
    occupancy,
    seated: included.filter((g) => assignments.has(g.id)).length,
    included: included.length,
  }
}

/** Order guests at each table for drawing: households and companions sit side by side. */
export function seatOrder(
  data: GuestUniverseData,
  assignments: ReadonlyMap<GuestId, TableId>,
): Map<TableId, GuestId[]> {
  const byTable = new Map<TableId, GuestId[]>()
  const order = [...data.guests].sort((a, b) =>
    (a.householdId ?? a.id).localeCompare(b.householdId ?? b.id) || a.fullName.localeCompare(b.fullName),
  )
  for (const g of order) {
    const t = assignments.get(g.id)
    if (!t) continue
    const list = byTable.get(t) ?? []
    list.push(g.id)
    byTable.set(t, list)
  }
  return byTable
}
