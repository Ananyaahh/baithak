import { useSyncExternalStore } from 'react'

import { GUEST_BY_ID, relationTo, type TableId } from '../data/sampleVenue'

/**
 * Tiny external store for venue selection state.
 *
 * Components subscribe through `useVenue(selector)` and only re-render when
 * their selected (primitive) value changes. The 3D render loop reads the
 * current state directly via `venueStore.getState()` without re-rendering.
 */

export interface VenueState {
  readonly hoveredTableId: TableId | null
  readonly selectedTableId: TableId | null
  readonly hoveredGuestId: string | null
  readonly selectedGuestId: string | null
}

type Listener = () => void

const INITIAL: VenueState = {
  hoveredTableId: null,
  selectedTableId: null,
  hoveredGuestId: null,
  selectedGuestId: null,
}

let state: VenueState = INITIAL
const listeners = new Set<Listener>()

function setState(patch: Partial<VenueState>): void {
  const next = { ...state, ...patch }
  const changed = (Object.keys(patch) as (keyof VenueState)[]).some(
    (k) => next[k] !== state[k],
  )
  if (!changed) return
  state = next
  for (const l of listeners) l()
}

export const venueStore = {
  getState: (): VenueState => state,
  subscribe(listener: Listener): () => void {
    listeners.add(listener)
    return () => listeners.delete(listener)
  },

  hoverTable(id: TableId | null): void {
    setState({ hoveredTableId: id })
  },
  hoverGuest(id: string | null): void {
    setState({ hoveredGuestId: id })
  },

  /** Select a table (or toggle it off). Clears a guest from another table. */
  selectTable(id: TableId | null): void {
    const guest = state.selectedGuestId
      ? GUEST_BY_ID.get(state.selectedGuestId)
      : undefined
    const keepGuest = id !== null && guest?.tableId === id
    setState({
      selectedTableId: id,
      selectedGuestId: keepGuest ? state.selectedGuestId : null,
    })
  },
  toggleTable(id: TableId): void {
    venueStore.selectTable(state.selectedTableId === id ? null : id)
  },

  /** Select a guest (or toggle off). Also selects the guest's table. */
  selectGuest(id: string | null): void {
    if (id === null) {
      setState({ selectedGuestId: null })
      return
    }
    const guest = GUEST_BY_ID.get(id)
    if (!guest) return
    setState({ selectedGuestId: id, selectedTableId: guest.tableId })
  },
  toggleGuest(id: string): void {
    venueStore.selectGuest(state.selectedGuestId === id ? null : id)
  },

  clear(): void {
    setState({ selectedTableId: null, selectedGuestId: null })
  },
}

export function useVenue<T>(selector: (s: VenueState) => T): T {
  return useSyncExternalStore(
    venueStore.subscribe,
    () => selector(state),
    () => selector(INITIAL),
  )
}

/** Guest that relationship lines and highlights currently revolve around. */
export function focusGuestId(s: VenueState): string | null {
  return s.selectedGuestId ?? s.hoveredGuestId
}

export type MarkerMode =
  | 'idle'
  | 'dim'
  | 'hover'
  | 'focus'
  | 'companion'
  | 'conflict'
  | 'table'

/** Visual mode of a guest marker, derived from the store. */
export function markerMode(s: VenueState, guestId: string): MarkerMode {
  const focus = focusGuestId(s)
  if (focus) {
    if (focus === guestId) return s.selectedGuestId === guestId ? 'focus' : 'hover'
    const rel = relationTo(focus, guestId)
    if (rel === 'companion') return 'companion'
    if (rel === 'keep-apart') return 'conflict'
    if (s.hoveredGuestId === guestId) return 'hover'
    return 'dim'
  }
  if (s.hoveredGuestId === guestId) return 'hover'
  if (s.selectedTableId) {
    return GUEST_BY_ID.get(guestId)?.tableId === s.selectedTableId
      ? 'table'
      : 'dim'
  }
  return 'idle'
}
