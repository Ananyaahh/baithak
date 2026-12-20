# Baithak — Solver Objective (P3.1)

| | |
|---|---|
| **Status** | Proposed. Implemented in the solver (`backend/app/solver/objective.py`) and used by optimization runs (`backend/app/services/run_execution.py`, P3.2). |
| **Date** | 2026-12-18 |
| **Builds on** | [`domain-specification.md`](domain-specification.md) v1.4, §4.4 (BR-SP-1..8) and §8 (replanning) |

The solver first satisfies every hard constraint (HC-1..HC-7). Among the plans
that do, it picks the one with the highest **objective**. The objective is a
weighted sum of soft terms. It never relaxes a hard constraint (BR-SP-5): if no
valid plan exists, the result is INFEASIBLE, whatever the weights are.

## 1. Inputs

| Input | Source in snapshot format v1 | Notes |
|---|---|---|
| Table zone | `tables[].zone_id` | `null` means the table has no zone. |
| Preferred zone | `preferred_zones[]` | At most one per guest (schema-enforced). |
| Companion wish | `companions[]` | Directional (BR-SP-2). Self-wishes and repeated ordered pairs are rejected. |
| Baseline | Supplied by the caller (replanning only) | Guest → table. Excluded guests are dropped; unknown guests or tables are rejected. |
| Weights | Supplied by the caller (`ObjectiveWeights`) | Non-negative integers. |

Warmth (`warmth[]`, `is_winter_event`, `tables[].warmth_level`) is read but not
optimized. It is deferred until its formula is decided (D31, OQ-16).

## 2. Formulation

`x[g,t]` is 1 when guest `g` sits at table `t`. HC-1 makes each guest sit at
exactly one table.

```
maximise   w_zone · Σ_{zone prefs (g, z)}   Σ_{t : zone(t) = z} x[g,t]
         + w_comp · Σ_{pairs {a,b}}         together[a,b]
         - w_stab · Σ_{keepable (g, b)}     (1 - x[g,b])
```

**Preferred zone (reward, per preference).** The inner sum is exactly 1 when the
guest sits in the preferred zone and 0 otherwise. A table without a zone never
satisfies a preference.

**Companion (reward, per unordered guest pair).** Each pair `{a, b}` with at
least one wish, in either direction, gets one Boolean `together[a,b]`. For
every table `t` it is linked by:

```
together + x[a,t] - x[b,t] ≤ 1        together ≥ x[a,t] + x[b,t] - 1
```

Because each guest sits at exactly one table, these constraints force
`together` to be 1 exactly when the two sit together. The variable is never a
loose bound, so the value CP-SAT reports is exact even for a FEASIBLE plan that
is not proven optimal.

*Symmetry.* A mutual wish (`a→b` and `b→a`, two preferences under BR-SP-2) is
rewarded **once**, as one pair. The breakdown still reports both directional
preferences. Without this rule a mutual wish would be worth twice a one-way
wish, so mutual pairs would silently get double priority. As a consequence, a
mutual pair and a one-way pair have equal priority.

**Stability (penalty, per guest, replanning only).** A baseline guest is
*keepable* unless a single hard constraint, applied to that guest alone,
forbids their baseline table. Moving a keepable guest costs `w_stab`. The guest
is *not* keepable, and the move is **rule-forced** and free, when (the forced-move
categories of domain §8.4, plus locks):

- the baseline table is inactive;
- the guest now needs accessible seating and the table is not accessible;
- the guest is pinned to a different table;
- the guest is locked at a different table; or
- the baseline table is locked and the guest is not in its lock set.

Newly seated guests (no baseline seat) are not penalized. Without a baseline the
term is empty.

*Limitation: moves necessary only in combination.* Some moves are unavoidable
only because several constraints act together, for example:

- a table's capacity shrank below its baseline guests;
- a newly required household was split across baseline tables;
- a household partner is pinned elsewhere or now needs accessible seating;
- a keep-apart partner is pinned to the guest's table;
- a new keep-apart separates two baseline tablemates.

These are not detected. The guests stay keepable and the move is penalized.
Often no single guest is to blame: if three guests must fit into two seats,
any one of them may move. This does **not** change which plan is optimal.
Every valid plan pays for the necessary moves alike, and each avoidable move
still costs exactly `w_stab`. It does mean that a plan's stability contribution
can be negative even when it makes no avoidable move, and that
`rule_forced_moves` is not the number of unavoidable moves. Computing that
number would need a second solve; it is not done.

This is the `SOFT` stability mode (§8.2). `FREEZE_UNAFFECTED` and `MAX_MOVES`
need the affected-guest computation (§8.3) and are deferred; optimization
requests that ask for them are rejected with 422 `not_supported`.

The constant part of the stability term is included in the CP-SAT objective, so
the reported value equals the plan's score.

If every term is switched off (weight 0) or empty, no objective is set. CP-SAT
then solves a pure feasibility problem, and the result reports an objective of 0.

## 3. Weights and scaling

| Weight | Default | Unit |
|---|---|---|
| `preferred_zone` | 10 | per satisfied zone preference |
| `companion` | 10 | per guest pair seated together |
| `stability` | 30 | per keepable guest who moved |

- **Integers only**, from 0 to 1,000,000. Booleans, floats and negative values
  are rejected. Weight 0 switches a term off; the term is still evaluated and
  reported.
- **Defaults (Proposed, provisional).** Zone and companion are equally
  important. Stability is 3× either one, so one guest is not moved only to
  satisfy one preference. Moving a guest can still pay off when it satisfies
  three or more preferences at once. This puts into practice "stability is a
  strong soft objective" (§8.2) without making it absolute. The values should be
  tuned with real events.
- **No unintentional dominance.** Each unit scores at most its own weight, so
  with the defaults no single term outweighs the others by orders of magnitude.
  With the documented limits (200 guests, 400 preferences), the largest total
  is about 400·10 + 400·10 + 200·30 = 14,000, far inside CP-SAT's 64-bit range.
  At maximum weights (1,000,000 for each term) it is about 10⁹, still far inside that range.
- **Recording (BR-SP-7).** A request's `objective_weights` may name
  `preferred_zone`, `companion` and `stability`; omitted keys take the
  defaults. Any other key (including warmth) or an invalid value is rejected
  with 422 `invalid_objective_weights`. The run records all three effective
  weights, and the solve reads them back from the run.

## 4. Breakdown

Every solution (OPTIMAL or FEASIBLE) carries an `ObjectiveBreakdown`. It has
one `ObjectiveTerm` per term, always in the order `preferred_zone`, `companion`,
`stability`.

| Field | Meaning |
|---|---|
| `key` | `preferred_zone` / `companion` / `stability` |
| `direction` | `REWARD` or `PENALTY` |
| `weight` | The weight used |
| `unit` | What `evaluated` and `satisfied` count: `preference`, `guest_pair`, `guest` |
| `evaluated`, `satisfied`, `unsatisfied` | Counts of units (for stability, satisfied means kept) |
| `contribution` | Signed score of the term: `weight · satisfied`, or `-weight · unsatisfied` for stability |
| `item_type`, `satisfied_ids`, `unsatisfied_ids` | The records involved, sorted: preference IDs for zone and companion, guest IDs for stability |
| `details` | Extra counts, in name order (see below) |

`unit` and `item_type` agree for zone (preference) and stability (guest). They
differ for **companion**:

- the counts are guest pairs (`unit = guest_pair`);
- the IDs are directional preference records (`item_type = companion_preference`);
- a satisfied mutual pair is one count and two IDs.

The preference-level counts are in `details`. No separate pair count is added
there, because `evaluated` and `satisfied` already are the pair counts.

| Term | Detail | Meaning |
|---|---|---|
| companion | `preferences` | Directional preference records (= length of both ID lists combined) |
| companion | `preferences_satisfied` | Records whose pair sits together (= length of `satisfied_ids`) |
| companion | `mutual_pairs` | Pairs with a wish in both directions |
| stability | `baseline_guests` | Still-included guests with a baseline seat |
| stability | `rule_forced_moves` | Baseline guests one rule alone moves away; not penalized. This is **not** every unavoidable move (see §2) |
| stability | `newly_seated` | Included guests without a baseline seat |

For stability, the `rule_forced_moves` guests are counted in neither
`evaluated` nor the ID lists. An unavoidable move that only several constraints
together require is counted in `unsatisfied` / `unsatisfied_ids`.

How the breakdown is stored on a plan is in §5.

`total` is the sum of the contributions, and it is the result's
`objective_value`. Reporting the terms separately keeps feasibility,
preference satisfaction and stability visible on their own (BR-SP-6). The
breakdown contains no natural-language text.

## 5. Stored plan metrics (P3.2, Proposed)

Each solver plan stores these `plan_metrics` rows (database design §6.16):

| `metric_key` | `value` | `details` | Stored |
|---|---|---|---|
| `objective.preferred_zone`, `objective.companion`, `objective.stability` | the term's `contribution` | the term's full breakdown (`ObjectiveTerm.as_dict()`) | always |
| `kept` | stability `satisfied` | — | replans |
| `moved` | stability `unsatisfied` | — | replans |
| `forced_moves` | `rule_forced_moves` | — | replans |
| `newly_seated` | `newly_seated` | — | replans |
| `removed` | baseline guests now excluded | — | replans |

The objective metrics add up to the plan's `objective_value`.

`forced_moves` uses the spec's own definition (domain §8.4: inactive table,
accessibility, pin), which is the solver's rule-forced set. The solver also
counts a lock clause, but it cannot trigger in a replan: the lock reference is
the baseline itself. The spec's `moved` explicitly includes moves made
necessary by capacity reductions, which matches the limitation in §2.

## 6. Verification

The CP-SAT model and the breakdown are computed independently.
`evaluate_objective` recomputes the score from the finished assignment in plain
Python. The engine first verifies the plan against the hard constraints, then
requires CP-SAT's objective value to equal the evaluated total. A mismatch is
an internal solver error; such a plan is never returned.

Status semantics are unchanged. OPTIMAL is reported only when CP-SAT proves
optimality. A FEASIBLE plan keeps CP-SAT's best bound, which may exceed its
objective value.

Tests:

- `tests/solver/test_objective.py`: hand-checked arrangements, trade-offs between weights, stability cases, determinism and validation.
- `tests/solver/test_objective_crosscheck.py`: on 600 seeded random events, compares CP-SAT's optimum with brute-force enumeration.

## 7. Deferred

- Warmth suitability (D31, OQ-16).
- `FREEZE_UNAFFECTED` and `MAX_MOVES` stability modes (need §8.3).
- Alternative plans (D32, OQ-4).
- Soft household togetherness (OQ-2).
