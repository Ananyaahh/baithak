/**
 * Event draft — local, in-memory state for Page 2 (Event setup).
 *
 * This is NOT a persisted event. Nothing here is sent to the backend; the
 * backend does not expose an event-creation endpoint yet. The draft lives in
 * React state for the current page session only (a reload clears it).
 *
 * Future backend mapping (see backend/app/models/event.py and venue.py):
 *   name               → Event.name            (String(200))
 *   date + startTime   → Event.starts_at       (+ Event.timezone, not collected yet)
 *   venueName          → Venue.name            (String(200))
 *   eventType, description, venueAddress, guestCount, atmosphere, notes
 *                      → no backend field yet; kept client-side until one exists.
 */

export const EVENT_TYPES = [
  { value: 'wedding', label: 'Wedding' },
  { value: 'birthday', label: 'Birthday' },
  { value: 'corporate', label: 'Corporate' },
  { value: 'family-gathering', label: 'Family gathering' },
  { value: 'celebration', label: 'Celebration' },
  { value: 'other', label: 'Other' },
] as const

export type EventType = (typeof EVENT_TYPES)[number]['value']

export const ATMOSPHERES = [
  { value: 'elegant', label: 'Elegant & formal', hint: 'Quiet grandeur, considered details' },
  { value: 'intimate', label: 'Warm & intimate', hint: 'Close conversation, soft light' },
  { value: 'festive', label: 'Lively & festive', hint: 'Music, movement, celebration' },
  { value: 'relaxed', label: 'Relaxed & casual', hint: 'Easygoing and unhurried' },
  { value: 'traditional', label: 'Traditional', hint: 'Customs and ceremony at the centre' },
] as const

export type Atmosphere = (typeof ATMOSPHERES)[number]['value']

export interface EventDraftFields {
  readonly name: string
  readonly eventType: EventType | null
  readonly description: string
  /** ISO calendar date, YYYY-MM-DD ('' when not set). */
  readonly date: string
  /** 24-hour HH:MM ('' when not set). */
  readonly startTime: string
  readonly venueName: string
  readonly venueAddress: string
  /** Raw text as typed; parsed with `parseGuestCount`. */
  readonly guestCount: string
  readonly atmosphere: Atmosphere | null
  readonly notes: string
}

export type FieldName = keyof EventDraftFields

export interface EventDraft {
  /** Discriminator: a draft is never a saved event. */
  readonly status: 'local-draft'
  readonly fields: EventDraftFields
  /** Epoch ms of the last edit, or null if untouched. */
  readonly updatedAt: number | null
}

export const LIMITS = {
  name: 200, // matches Event.name
  venueName: 200, // matches Venue.name
  description: 280,
  venueAddress: 300,
  notes: 1000,
} as const

export const EMPTY_DRAFT: EventDraft = {
  status: 'local-draft',
  updatedAt: null,
  fields: {
    name: '',
    eventType: null,
    description: '',
    date: '',
    startTime: '',
    venueName: '',
    venueAddress: '',
    guestCount: '',
    atmosphere: null,
    notes: '',
  },
}

/* ----------------------------------------------------------------------------
 * Steps
 * ------------------------------------------------------------------------- */

export interface SetupStep {
  readonly id: 'identity' | 'date-venue' | 'gathering'
  readonly numeral: string
  readonly label: string
  readonly fields: readonly FieldName[]
}

export const SETUP_STEPS: readonly SetupStep[] = [
  { id: 'identity', numeral: 'I', label: 'The occasion', fields: ['name', 'eventType', 'description'] },
  { id: 'date-venue', numeral: 'II', label: 'Date & venue', fields: ['date', 'startTime', 'venueName', 'venueAddress'] },
  { id: 'gathering', numeral: 'III', label: 'The gathering', fields: ['guestCount', 'atmosphere', 'notes'] },
]

/* ----------------------------------------------------------------------------
 * Validation (pure functions, no UI)
 * ------------------------------------------------------------------------- */

/** Parses a strictly positive whole number of guests, or returns null. */
export function parseGuestCount(raw: string): number | null {
  const s = raw.trim()
  if (!/^\d+$/.test(s)) return null
  const n = Number(s)
  return Number.isSafeInteger(n) && n > 0 ? n : null
}

function isRealDate(iso: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return false
  const [y, m, d] = iso.split('-').map(Number)
  const dt = new Date(Date.UTC(y, m - 1, d))
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d
}

function tooLong(value: string, max: number, label: string): string | null {
  return value.length > max ? `${label} must be ${max} characters or fewer.` : null
}

/** Returns an error message for one field, or null when it is valid. */
export function validateField(field: FieldName, f: EventDraftFields): string | null {
  switch (field) {
    case 'name':
      if (!f.name.trim()) return 'Please give your event a name.'
      return tooLong(f.name, LIMITS.name, 'The name')
    case 'eventType':
      return f.eventType ? null : 'Please choose the type of event.'
    case 'description':
      return tooLong(f.description, LIMITS.description, 'The description')
    case 'date':
      if (!f.date) return 'Please choose the date of your event.'
      return isRealDate(f.date) ? null : 'Please enter a valid date.'
    case 'startTime':
      return !f.startTime || /^\d{2}:\d{2}$/.test(f.startTime) ? null : 'Please enter a valid time.'
    case 'venueName':
      if (!f.venueName.trim()) return 'Please tell us where the event will be held.'
      return tooLong(f.venueName, LIMITS.venueName, 'The venue name')
    case 'venueAddress':
      return tooLong(f.venueAddress, LIMITS.venueAddress, 'The address')
    case 'guestCount':
      if (!f.guestCount.trim()) return 'Please estimate how many guests you expect.'
      return parseGuestCount(f.guestCount) === null
        ? 'Please enter a whole number greater than zero.'
        : null
    case 'atmosphere':
      return null
    case 'notes':
      return tooLong(f.notes, LIMITS.notes, 'Notes')
  }
}

export type StepErrors = Partial<Record<FieldName, string>>

export function validateStep(index: number, f: EventDraftFields): StepErrors {
  const errors: StepErrors = {}
  for (const field of SETUP_STEPS[index]?.fields ?? []) {
    const message = validateField(field, f)
    if (message) errors[field] = message
  }
  return errors
}

export function isStepValid(index: number, f: EventDraftFields): boolean {
  return Object.keys(validateStep(index, f)).length === 0
}

/** Highest step index the user may jump to (all earlier steps valid). */
export function furthestReachableStep(f: EventDraftFields): number {
  let i = 0
  while (i < SETUP_STEPS.length - 1 && isStepValid(i, f)) i++
  return i
}

/** True when a valid date lies before today (local time). Informational only. */
export function isPastDate(iso: string, today = new Date()): boolean {
  if (!isRealDate(iso)) return false
  const t = new Date(today.getFullYear(), today.getMonth(), today.getDate())
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d) < t
}

/* ----------------------------------------------------------------------------
 * Reducer
 * ------------------------------------------------------------------------- */

export type DraftAction =
  | { [K in FieldName]: { readonly type: 'set'; readonly field: K; readonly value: EventDraftFields[K] } }[FieldName]
  | { readonly type: 'reset' }

export function eventDraftReducer(state: EventDraft, action: DraftAction): EventDraft {
  switch (action.type) {
    case 'set':
      if (state.fields[action.field] === action.value) return state
      return {
        ...state,
        fields: { ...state.fields, [action.field]: action.value },
        updatedAt: Date.now(),
      }
    case 'reset':
      return EMPTY_DRAFT
  }
}

/* ----------------------------------------------------------------------------
 * Display helpers
 * ------------------------------------------------------------------------- */

export function eventTypeLabel(value: EventType | null): string | null {
  return EVENT_TYPES.find((t) => t.value === value)?.label ?? null
}

export function atmosphereLabel(value: Atmosphere | null): string | null {
  return ATMOSPHERES.find((a) => a.value === value)?.label ?? null
}

export function formatDraftDate(iso: string, time: string): string {
  if (!isRealDate(iso)) return ''
  const [y, m, d] = iso.split('-').map(Number)
  const date = new Date(y, m - 1, d)
  const day = date.toLocaleDateString(undefined, {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  })
  if (!time) return day
  const [hh, mm] = time.split(':').map(Number)
  const t = new Date(y, m - 1, d, hh, mm).toLocaleTimeString(undefined, {
    hour: 'numeric',
    minute: '2-digit',
  })
  return `${day} · ${t}`
}
