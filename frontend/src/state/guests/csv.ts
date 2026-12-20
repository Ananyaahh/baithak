import { GUEST_LIMITS, cleanText, nameKey, newId, type GuestId, type GuestUniverseData, type Rsvp } from './model'
import type { NewGuest } from './reducer'
import { EMPTY_GUEST_INPUT, findDuplicate } from './rules'
import { XLSX_MAX_BYTES, XlsxError, readXlsxRows } from './xlsx'

/**
 * CSV guest-list import. Parsing happens entirely in the browser; the file is
 * never uploaded anywhere.
 *
 * Recognised columns (header names are case- and punctuation-insensitive):
 *   name / full name (required), household, rsvp / status, dietary,
 *   accessible seating, accessibility notes, preferred zone, notes,
 *   prefers to sit with, keep apart from
 * Multiple values in one cell (dietary, relationships) are separated by ";".
 *
 * An "address" or "invitation" column is supporting information only: guests
 * who share one are offered as a *suggested* household for the organizer to
 * confirm or dismiss. Surnames are never used, nothing is grouped without
 * confirmation, and the column itself is not kept.
 */

export const CSV_MAX_BYTES = 1024 * 1024

export const CSV_TEMPLATE = [
  'Full name,Household,RSVP,Dietary,Accessible seating,Accessibility notes,Preferred zone,Notes,Prefers to sit with,Keep apart from',
  'Ada Example,Example household,Confirmed,Vegetarian,No,,Near the garden,,Ben Example,',
  'Ben Example,Example household,Invited,Gluten-free; Nut allergy,Yes,Step-free route,,,Ada Example,',
].join('\r\n')

type Column =
  | 'name'
  | 'household'
  | 'rsvp'
  | 'dietary'
  | 'accessible'
  | 'accessNotes'
  | 'zone'
  | 'notes'
  | 'prefers'
  | 'apart'
  | 'address'
  | 'invitation'

const ALIASES: Record<string, Column> = {
  name: 'name',
  fullname: 'name',
  guest: 'name',
  guestname: 'name',
  household: 'household',
  party: 'household',
  family: 'household',
  rsvp: 'rsvp',
  status: 'rsvp',
  attendance: 'rsvp',
  dietary: 'dietary',
  diet: 'dietary',
  dietaryrequirements: 'dietary',
  accessibleseating: 'accessible',
  requiresaccessibleseating: 'accessible',
  accessible: 'accessible',
  accessibility: 'accessNotes',
  accessibilitynotes: 'accessNotes',
  accessibilityrequirements: 'accessNotes',
  preferredzone: 'zone',
  zone: 'zone',
  seatingzone: 'zone',
  notes: 'notes',
  note: 'notes',
  preferstositwith: 'prefers',
  prefers: 'prefers',
  companions: 'prefers',
  sitwith: 'prefers',
  keepapart: 'apart',
  keepapartfrom: 'apart',
  address: 'address',
  homeaddress: 'address',
  mailingaddress: 'address',
  postaladdress: 'address',
  invitation: 'invitation',
  invitationgroup: 'invitation',
  invitationid: 'invitation',
  invitedtogether: 'invitation',
  invitegroup: 'invitation',
}

export interface CsvIssue {
  readonly line: number
  readonly name: string
  readonly message: string
}

/**
 * Guests in the file who share an address or an invitation and have no
 * household given. Only a suggestion: it changes nothing until confirmed.
 */
export interface HouseholdSuggestion {
  readonly id: string
  readonly guestIds: readonly GuestId[]
  readonly basis: 'address' | 'invitation'
  /** The shared value, as written in the file. */
  readonly evidence: string
  /** A neutral name the organizer can change later. */
  readonly name: string
}

export interface CsvImportPlan {
  readonly guests: readonly NewGuest[]
  readonly companions: readonly (readonly [GuestId, GuestId])[]
  readonly keepApart: readonly (readonly [GuestId, GuestId])[]
  /** Rows that will not be imported. */
  readonly skipped: readonly CsvIssue[]
  /** Rows imported with an adjustment (e.g. unknown RSVP treated as Invited). */
  readonly warnings: readonly CsvIssue[]
  readonly ignoredColumns: readonly string[]
  readonly suggestions: readonly HouseholdSuggestion[]
}

export type CsvResult =
  | { readonly ok: true; readonly fileName: string; readonly plan: CsvImportPlan }
  | { readonly ok: false; readonly fileName: string; readonly error: string }

/** RFC 4180-style parser: quoted fields, escaped quotes, CRLF/LF, comma or semicolon. */
export function parseCsv(text: string): string[][] {
  const source = text.replace(/^\uFEFF/, '')
  const firstLine = source.split(/\r?\n/, 1)[0] ?? ''
  const delimiter =
    (firstLine.match(/;/g)?.length ?? 0) > (firstLine.match(/,/g)?.length ?? 0) ? ';' : ','
  const rows: string[][] = []
  let row: string[] = []
  let field = ''
  let quoted = false
  for (let i = 0; i < source.length; i++) {
    const ch = source[i]
    if (quoted) {
      if (ch === '"') {
        if (source[i + 1] === '"') {
          field += '"'
          i++
        } else quoted = false
      } else field += ch
      continue
    }
    if (ch === '"' && field === '') quoted = true
    else if (ch === delimiter) {
      row.push(field)
      field = ''
    } else if (ch === '\n' || ch === '\r') {
      if (ch === '\r' && source[i + 1] === '\n') i++
      row.push(field)
      rows.push(row)
      row = []
      field = ''
    } else field += ch
  }
  if (field !== '' || row.length > 0) {
    row.push(field)
    rows.push(row)
  }
  return rows
}

function headerKey(value: string): string {
  return value.toLowerCase().replace(/[^a-z]/g, '')
}

function parseRsvp(value: string): Rsvp | null {
  const v = value.trim().toLowerCase()
  if (['', 'invited', 'pending', 'awaiting', 'no reply'].includes(v)) return 'invited'
  if (['confirmed', 'yes', 'attending', 'accepted', 'coming'].includes(v)) return 'confirmed'
  if (['declined', 'no', 'regrets', 'not attending', 'not coming'].includes(v)) return 'declined'
  return null
}

function parseBool(value: string): boolean | null {
  const v = value.trim().toLowerCase()
  if (['yes', 'y', 'true', '1', 'x', 'required'].includes(v)) return true
  if (['', 'no', 'n', 'false', '0'].includes(v)) return false
  return null
}

function splitList(value: string): string[] {
  return value
    .split(/[;|]/)
    .map(cleanText)
    .filter(Boolean)
}

/** Turn parsed rows into an import plan against the current guest list. */
export function planImport(
  data: GuestUniverseData,
  rows: readonly string[][],
): { ok: true; plan: CsvImportPlan } | { ok: false; error: string } {
  const nonEmpty = rows.filter((r) => r.some((c) => c.trim() !== ''))
  if (nonEmpty.length === 0) return { ok: false, error: 'This file is empty.' }
  const header = rows[0].map(headerKey)
  const columns = new Map<Column, number>()
  const ignoredColumns: string[] = []
  header.forEach((key, index) => {
    const column = ALIASES[key]
    if (column && !columns.has(column)) columns.set(column, index)
    else if (rows[0][index].trim()) ignoredColumns.push(rows[0][index].trim())
  })
  const nameIndex = columns.get('name')
  if (nameIndex === undefined)
    return {
      ok: false,
      error: 'No “Full name” column was found. The first row must contain column headings.',
    }

  const cell = (row: readonly string[], column: Column) => {
    const index = columns.get(column)
    return index === undefined ? '' : (row[index] ?? '')
  }

  const guests: NewGuest[] = []
  const skipped: CsvIssue[] = []
  const warnings: CsvIssue[] = []
  const seen = new Map<string, number>()
  const pending: { id: GuestId; line: number; name: string; prefers: string[]; apart: string[] }[] = []
  const evidence = { address: new Map<string, { text: string; ids: GuestId[] }>(), invitation: new Map<string, { text: string; ids: GuestId[] }>() }
  let capacity = GUEST_LIMITS.guests - data.guests.length

  for (let r = 1; r < rows.length; r++) {
    const row = rows[r]
    const line = r + 1
    if (!row.some((c) => c.trim() !== '')) continue
    const name = cleanText(row[nameIndex] ?? '')
    if (!name) {
      skipped.push({ line, name: '(no name)', message: 'Missing full name.' })
      continue
    }
    if (name.length > GUEST_LIMITS.fullName) {
      skipped.push({ line, name: `${name.slice(0, 40)}…`, message: 'Name is longer than 200 characters.' })
      continue
    }
    const key = nameKey(name)
    const existing = findDuplicate(data, name)
    if (existing) {
      skipped.push({ line, name, message: 'Already on the guest list.' })
      continue
    }
    const earlier = seen.get(key)
    if (earlier !== undefined) {
      skipped.push({ line, name, message: `Repeats line ${earlier}.` })
      continue
    }
    if (capacity <= 0) {
      skipped.push({ line, name, message: `The ${GUEST_LIMITS.guests}-guest limit has been reached.` })
      continue
    }

    const rawRsvp = cell(row, 'rsvp')
    let rsvp = parseRsvp(rawRsvp)
    if (rsvp === null) {
      warnings.push({ line, name, message: `RSVP “${cleanText(rawRsvp)}” not recognised; set to Invited.` })
      rsvp = 'invited'
    }
    const rawAccessible = cell(row, 'accessible')
    let accessible = parseBool(rawAccessible)
    if (accessible === null) {
      warnings.push({
        line,
        name,
        message: `Accessible seating “${cleanText(rawAccessible)}” not recognised; set to No.`,
      })
      accessible = false
    }
    const trimTo = (value: string, max: number, label: string) => {
      if (value.length <= max) return value
      warnings.push({ line, name, message: `${label} shortened to ${max} characters.` })
      return value.slice(0, max)
    }

    const id = newId('guest')
    guests.push({
      ...EMPTY_GUEST_INPUT,
      id,
      fullName: name,
      householdName: trimTo(cleanText(cell(row, 'household')), GUEST_LIMITS.householdName, 'Household'),
      rsvp,
      dietary: splitList(cell(row, 'dietary')).map((d) => d.slice(0, GUEST_LIMITS.dietaryItem)),
      requiresAccessibleSeating: accessible,
      accessibilityNotes: trimTo(cell(row, 'accessNotes').trim(), GUEST_LIMITS.accessibilityNotes, 'Accessibility notes'),
      preferredZone: trimTo(cleanText(cell(row, 'zone')), GUEST_LIMITS.preferredZone, 'Preferred zone'),
      notes: trimTo(cell(row, 'notes').trim(), GUEST_LIMITS.notes, 'Notes'),
    })
    seen.set(key, line)
    capacity -= 1
    // Only guests without a stated household are candidates for a suggestion.
    if (!cleanText(cell(row, 'household'))) {
      for (const basis of ['address', 'invitation'] as const) {
        const text = cleanText(cell(row, basis))
        if (!text) continue
        const k = nameKey(text).replace(/[.,#]/g, '')
        const entry = evidence[basis].get(k) ?? { text, ids: [] }
        entry.ids.push(id)
        evidence[basis].set(k, entry)
      }
    }
    pending.push({ id, line, name, prefers: splitList(cell(row, 'prefers')), apart: splitList(cell(row, 'apart')) })
  }

  // Resolve relationship names against this file and the existing guest list.
  const byName = new Map<string, GuestId>()
  for (const g of data.guests) byName.set(nameKey(g.fullName), g.id)
  for (const g of guests) byName.set(nameKey(g.fullName), g.id)
  const companions: [GuestId, GuestId][] = []
  const keepApart: [GuestId, GuestId][] = []
  for (const p of pending) {
    for (const [list, target, label] of [
      [p.prefers, companions, 'Prefers to sit with'],
      [p.apart, keepApart, 'Keep apart from'],
    ] as const) {
      for (const other of list) {
        const otherId = byName.get(nameKey(other))
        if (!otherId) warnings.push({ line: p.line, name: p.name, message: `${label}: “${other}” is not on the guest list.` })
        else if (otherId === p.id) warnings.push({ line: p.line, name: p.name, message: `${label}: a guest cannot be connected to themselves.` })
        else target.push([p.id, otherId])
      }
    }
  }

  // Invitations are the stronger signal; an address group repeating one is not offered twice.
  const suggestions: HouseholdSuggestion[] = []
  const claimed = new Set<GuestId>()
  for (const basis of ['invitation', 'address'] as const) {
    for (const { text, ids } of evidence[basis].values()) {
      const free = ids.filter((id) => !claimed.has(id))
      if (free.length < 2 || free.length > 12) continue
      free.forEach((id) => claimed.add(id))
      suggestions.push({
        id: `suggestion-${suggestions.length}`,
        guestIds: free,
        basis,
        evidence: text,
        name: (basis === 'invitation' ? `Invitation ${text}` : `Household at ${text}`).slice(0, GUEST_LIMITS.householdName),
      })
    }
  }

  return { ok: true, plan: { guests, companions, keepApart, skipped, warnings, ignoredColumns, suggestions } }
}

/** Read and validate a user-chosen file: CSV, or the first sheet of an .xlsx workbook. */
export async function readCsvFile(data: GuestUniverseData, file: File): Promise<CsvResult> {
  const fileName = file.name
  if (/\.xlsx$/i.test(file.name) || file.type === 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet') {
    if (file.size === 0) return { ok: false, fileName, error: 'This file is empty.' }
    if (file.size > XLSX_MAX_BYTES)
      return { ok: false, fileName, error: 'This workbook is larger than 2 MB. Export the guest sheet as CSV instead.' }
    let rows: string[][]
    try {
      rows = await readXlsxRows(file)
    } catch (e) {
      return { ok: false, fileName, error: e instanceof XlsxError ? e.message : 'This .xlsx file could not be read.' }
    }
    const result = planImport(data, rows)
    return result.ok ? { ok: true, fileName, plan: result.plan } : { ok: false, fileName, error: result.error }
  }
  if (/\.(xls|numbers|ods)$/i.test(file.name))
    return { ok: false, fileName, error: 'This spreadsheet format cannot be read here. Save it as .xlsx or CSV.' }
  const looksCsv = /\.(csv|txt)$/i.test(file.name) || /csv|plain/.test(file.type)
  if (!looksCsv)
    return { ok: false, fileName, error: 'Choose a .csv or .xlsx file.' }
  if (file.size === 0) return { ok: false, fileName, error: 'This file is empty.' }
  if (file.size > CSV_MAX_BYTES)
    return { ok: false, fileName, error: 'This file is larger than 1 MB. Split it into smaller lists.' }
  let text: string
  try {
    text = await file.text()
  } catch {
    return { ok: false, fileName, error: 'This file could not be read.' }
  }
  if (text.includes('\u0000') || /\uFFFD{3,}/.test(text))
    return { ok: false, fileName, error: 'This does not look like a text CSV file.' }
  const result = planImport(data, parseCsv(text))
  return result.ok ? { ok: true, fileName, plan: result.plan } : { ok: false, fileName, error: result.error }
}
