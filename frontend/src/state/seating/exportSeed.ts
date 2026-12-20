import type { EventDraft } from '../eventDraft'
import type { GuestUniverseData } from '../guests/model'
import type { VenueLayout } from '../venue/model'

/**
 * The current draft as a seed file for tools/seed_server_event.py.
 *
 * The backend has no endpoints to create events, guests or tables, so this
 * file is the bridge: the seed tool creates the event through the backend's
 * own service layer and writes a connection file mapping the server's UUIDs
 * back to the keys below (the local ids).
 */
export interface SeedFile {
  readonly format: 'baithak-seed/1'
  readonly event: { readonly name: string; readonly starts_at: string | null }
  readonly venue_name: string
  readonly zones: readonly { readonly key: string; readonly name: string }[]
  readonly tables: readonly {
    readonly key: string
    readonly name: string
    readonly capacity: number
    readonly zone_key: string | null
    readonly accessible: boolean
  }[]
  readonly guests: readonly {
    readonly key: string
    readonly name: string
    readonly attendance: 'CONFIRMED' | 'INVITED' | 'DECLINED'
    readonly requires_accessible_seating: boolean
    readonly preferred_zone_key: string | null
  }[]
  readonly households: readonly {
    readonly key: string
    readonly name: string
    readonly required: boolean
    readonly members: readonly string[]
  }[]
  readonly companions: readonly (readonly [string, string])[]
  readonly keep_apart: readonly (readonly [string, string])[]
}

export function buildSeed(draft: EventDraft, data: GuestUniverseData, layout: VenueLayout): SeedFile {
  const f = draft.fields
  const zoneByName = new Map(layout.zones.map((z) => [z.name.trim().toLowerCase(), z.id]))
  const startsAt = f.date ? `${f.date}T${f.startTime || '18:00'}:00` : null
  return {
    format: 'baithak-seed/1',
    event: { name: f.name.trim() || 'Baithak event', starts_at: startsAt },
    venue_name: f.venueName.trim() || 'Main hall',
    zones: layout.zones.map((z) => ({ key: z.id, name: z.name })),
    tables: layout.tables.map((t) => ({
      key: t.id,
      name: t.name.trim() || 'Table',
      capacity: t.seats,
      zone_key: t.zoneId,
      accessible: t.accessible,
    })),
    guests: data.guests.map((g) => ({
      key: g.id,
      name: g.fullName,
      attendance: g.rsvp === 'confirmed' ? 'CONFIRMED' : g.rsvp === 'declined' ? 'DECLINED' : 'INVITED',
      requires_accessible_seating: g.requiresAccessibleSeating,
      preferred_zone_key: zoneByName.get(g.preferredZone.trim().toLowerCase()) ?? null,
    })),
    households: data.households.map((h) => ({
      key: h.id,
      name: h.name,
      required: h.seatTogether,
      members: data.guests.filter((g) => g.householdId === h.id).map((g) => g.id),
    })),
    companions: data.companions.map((c) => [c.guestId, c.companionId] as const),
    keep_apart: data.keepApart.map((k) => [k.a, k.b] as const),
  }
}

/** Offer a JSON or CSV string to the browser as a download. */
export function downloadText(filename: string, text: string, type = 'application/json') {
  const url = URL.createObjectURL(new Blob([text], { type }))
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
