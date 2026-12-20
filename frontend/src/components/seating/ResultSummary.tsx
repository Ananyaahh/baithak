import type { MetricOut, OptimizationRunOut, SolverStatus } from '../../state/seating/api'
import type { SeatingCheck, SeatingResult } from '../../state/seating/model'

const SOLVER_MEANING: Record<SolverStatus, string> = {
  OPTIMAL: 'Proven best: no arrangement scores higher under these rules and preferences.',
  FEASIBLE:
    'Valid — every hard rule holds — but the solver stopped (time limit) before proving it is the best possible.',
  INFEASIBLE: 'No arrangement can satisfy every hard rule. The server does not yet report which rules conflict.',
  UNKNOWN: 'The solver ran out of time before finding any arrangement. This does not mean none exists.',
}

function metric(run: OptimizationRunOut, key: string): MetricOut | undefined {
  return run.plans[0]?.metrics.find((m) => m.key === key)
}

function num(v: unknown): number | null {
  return typeof v === 'number' ? v : null
}

/** One soft term from the server's metric details (docs/solver-objective.md §4). */
function ServerTerm({ label, m }: { readonly label: string; readonly m: MetricOut | undefined }) {
  if (!m) return null
  const d = m.details ?? {}
  const evaluated = num(d.evaluated)
  const satisfied = num(d.satisfied)
  const weight = num(d.weight)
  return (
    <div className="result__term">
      <dt>{label}</dt>
      <dd>
        {satisfied !== null && evaluated !== null ? `${satisfied} of ${evaluated}` : '—'}
        <span>
          {weight !== null ? `weight ${weight} · ` : ''}contributes {m.value}
        </span>
      </dd>
    </div>
  )
}

export function ResultSummary({ result, check }: { readonly result: SeatingResult; readonly check: SeatingCheck }) {
  if (result.kind === 'server' && result.server) {
    const run = result.server.run
    const status = run.solver_status
    return (
      <div className="result" data-kind="server">
        <p className="result__badge" data-status={status ?? run.status}>
          <span>Baithak solver</span>
          <strong>{run.status === 'FAILED' ? `Failed · ${run.failure_code ?? 'unknown'}` : status ?? run.status}</strong>
        </p>
        <p className="result__meaning">
          {run.status === 'FAILED'
            ? `The run failed (${run.failure_code ?? 'no code'}). No plan was produced.`
            : status
              ? SOLVER_MEANING[status]
              : 'The run finished without a solver status.'}
        </p>
        <dl className="result__facts">
          <div className="result__term">
            <dt>Objective</dt>
            <dd>
              {run.plans[0]?.objective_value ?? '—'}
              <span>best bound {run.best_bound ?? '—'}</span>
            </dd>
          </div>
          <ServerTerm label="Companions together (pairs)" m={metric(run, 'objective.companion')} />
          <ServerTerm label="Preferred zones honoured" m={metric(run, 'objective.preferred_zone')} />
          <div className="result__term">
            <dt>Solve time</dt>
            <dd>
              {run.wall_time_seconds !== null ? `${run.wall_time_seconds.toFixed(3)} s` : '—'}
              <span>OR-Tools {run.solver_version} · seed {run.parameters.random_seed}</span>
            </dd>
          </div>
        </dl>
        <p className="result__fine">
          Run {run.id.slice(0, 8)} on input revision {run.input_revision}
          {run.parameters.include_invited ? ' · guests who have not replied included' : ' · confirmed guests only'}
          {result.server.unmatched > 0 ? ` · ${result.server.unmatched} assignments could not be matched to this draft` : ''}
          {result.adjusted ? ' · adjusted by hand since (no longer the solver’s plan)' : ''}
        </p>
      </div>
    )
  }
  return (
    <div className="result" data-kind="preview">
      <p className="result__badge" data-status="PREVIEW">
        <span>Browser preview</span>
        <strong>Not solver-optimized</strong>
      </p>
      <p className="result__meaning">
        A quick arrangement made in this browser by a simple rule-following heuristic. It is checked against the same
        hard rules, but it is not the Baithak solver and proves nothing about being the best.
      </p>
      <dl className="result__facts">
        <div className="result__term">
          <dt>Seated</dt>
          <dd>
            {check.seated} of {check.included}
            <span>{check.violations.length === 0 ? 'every hard rule holds' : `${check.violations.length} rule ${check.violations.length === 1 ? 'issue' : 'issues'}`}</span>
          </dd>
        </div>
        <div className="result__term">
          <dt>Companions together (pairs)</dt>
          <dd>
            {check.companion.satisfied} of {check.companion.evaluated}
            <span>scored as the server would: weight {check.companion.weight}</span>
          </dd>
        </div>
        <div className="result__term">
          <dt>Preferred zones honoured</dt>
          <dd>
            {check.preferredZone.satisfied} of {check.preferredZone.evaluated}
            <span>weight {check.preferredZone.weight}</span>
          </dd>
        </div>
      </dl>
      {result.adjusted && <p className="result__fine">Adjusted by hand.</p>}
    </div>
  )
}
