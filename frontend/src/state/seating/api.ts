/**
 * Client for the documented Baithak backend endpoints (docs/api.md):
 *
 *   GET  /health/ready
 *   POST /api/v1/events/{event_id}/optimization-runs
 *   POST /api/v1/events/{event_id}/publications
 *
 * Nothing else is called. The backend sends no CORS headers, so requests go
 * through the same-origin proxy configured in vite.config.ts (/api and
 * /health → the backend). The backend has no endpoints to create events or
 * guests; a connection file (produced by tools/seed_server_event.py from an
 * exported draft) supplies the event, organizer and revision, plus the map
 * from server UUIDs back to the local guests and tables.
 */

export type RunStatus = 'RUNNING' | 'SUCCEEDED' | 'FAILED'
export type SolverStatus = 'OPTIMAL' | 'FEASIBLE' | 'INFEASIBLE' | 'UNKNOWN'

export interface MetricOut {
  readonly key: string
  readonly value: number
  readonly details: Record<string, unknown> | null
}

export interface CandidatePlanOut {
  readonly id: string
  readonly version_number: number
  readonly alternative_rank: number | null
  readonly solver_status: SolverStatus | null
  readonly objective_value: number | null
  readonly assignments: readonly { readonly guest_id: string; readonly table_id: string }[]
  readonly metrics: readonly MetricOut[]
}

export interface OptimizationRunOut {
  readonly id: string
  readonly event_id: string
  readonly mode: 'INITIAL' | 'REPLAN'
  readonly status: RunStatus
  readonly solver_status: SolverStatus | null
  readonly failure_code: string | null
  readonly input_revision: number
  readonly solver_version: string
  readonly parameters: {
    readonly time_limit_seconds: number
    readonly num_workers: number
    readonly random_seed: number
    readonly objective_weights: Record<string, unknown>
    readonly include_invited: boolean
  }
  readonly best_objective: number | null
  readonly best_bound: number | null
  readonly wall_time_seconds: number | null
  readonly started_at: string
  readonly finished_at: string | null
  readonly plans: readonly CandidatePlanOut[]
}

export interface PublicationOut {
  readonly publication: {
    readonly id: string
    readonly plan_id: string
    readonly sequence_number: number
    readonly published_at: string
    readonly event_revision: number
    readonly plan_was_stale: boolean
  }
  readonly plan: { readonly id: string; readonly is_stale: boolean; readonly solver_status: SolverStatus | null }
}

/** Produced by tools/seed_server_event.py; links a server event to this draft. */
export interface ServerConnection {
  readonly format: 'baithak-connection/1'
  readonly organizer_id: string
  readonly event_id: string
  readonly event_name: string
  /** The event revision when the file was written; the server may have moved on. */
  readonly revision: number
  /** server guest UUID → local guest id */
  readonly guests: Readonly<Record<string, string>>
  /** server table UUID → local table id */
  readonly tables: Readonly<Record<string, string>>
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: Record<string, unknown>
  constructor(status: number, code: string, message: string, details: Record<string, unknown>) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/** Validate an uploaded connection file. Returns an error message or the parsed connection. */
export function parseConnection(text: string): ServerConnection | string {
  let raw: unknown
  try {
    raw = JSON.parse(text)
  } catch {
    return 'This file is not valid JSON.'
  }
  const c = raw as Partial<ServerConnection>
  if (!c || c.format !== 'baithak-connection/1') return 'This is not a Baithak connection file.'
  if (!UUID.test(c.organizer_id ?? '') || !UUID.test(c.event_id ?? '')) return 'The organizer or event ID is missing or malformed.'
  if (!Number.isInteger(c.revision)) return 'The event revision is missing.'
  if (typeof c.guests !== 'object' || typeof c.tables !== 'object' || !c.guests || !c.tables)
    return 'The guest and table maps are missing.'
  return c as ServerConnection
}

async function request<T>(conn: ServerConnection | null, method: 'GET' | 'POST', path: string, body?: unknown): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, {
      method,
      headers: {
        Accept: 'application/json',
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        ...(conn ? { 'X-Baithak-Organizer-Id': conn.organizer_id } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new ApiError(0, 'unreachable', 'The Baithak server could not be reached.', {})
  }
  const text = await res.text()
  let json: unknown = null
  try {
    json = text ? JSON.parse(text) : null
  } catch {
    json = null
  }
  if (!res.ok) {
    const err = (json as { error?: { code?: string; message?: string; details?: Record<string, unknown> } } | null)?.error
    // The dev proxy answers 502/504 (with HTML) when the backend is not running.
    if (!err && (res.status === 502 || res.status === 504 || res.status === 500))
      throw new ApiError(res.status, 'unreachable', 'The Baithak server is not running or not reachable through the proxy.', {})
    throw new ApiError(res.status, err?.code ?? 'http_error', err?.message ?? `The server answered ${res.status}.`, err?.details ?? {})
  }
  if (json === null) throw new ApiError(res.status, 'bad_response', 'The server returned an empty or non-JSON response.', {})
  return json as T
}

export async function checkServer(): Promise<{ ready: boolean; database: string }> {
  try {
    const r = await request<{ status: string; database: string }>(null, 'GET', '/health/ready')
    return { ready: r.status === 'ready', database: r.database }
  } catch (e) {
    if (e instanceof ApiError && e.status === 503) return { ready: false, database: 'unavailable' }
    throw e
  }
}

export function createRun(conn: ServerConnection, revision: number, includeInvited: boolean) {
  return request<OptimizationRunOut>(conn, 'POST', `/api/v1/events/${conn.event_id}/optimization-runs`, {
    expected_revision: revision,
    mode: 'INITIAL',
    random_seed: 7,
    include_invited: includeInvited,
  })
}

export function publishPlan(conn: ServerConnection, revision: number, planId: string, acknowledgeStale: boolean) {
  return request<PublicationOut>(conn, 'POST', `/api/v1/events/${conn.event_id}/publications`, {
    expected_revision: revision,
    plan_id: planId,
    acknowledge_stale: acknowledgeStale,
  })
}

/** A 409 revision mismatch tells us the server's current revision. */
export function currentRevisionFrom(e: unknown): number | null {
  if (e instanceof ApiError && e.status === 409 && e.details.reason === 'revision_mismatch') {
    const r = e.details.current_revision
    return typeof r === 'number' ? r : null
  }
  return null
}
