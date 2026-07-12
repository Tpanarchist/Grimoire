# Grimoire V0 — Semantic Boundary-Corrected Workbench

This document describes the implemented CPython 3.13 host architecture. The semantic laws in
[`README.md`](README.md) remain authoritative. V0 does not broaden the grammar, introduce modules,
or claim that its Python records are Grimoire's eventual type system.

The host target is regular-GIL CPython 3.13 with
`requires-python = ">=3.13,<3.14"`.

## Implemented semantic sequence

Every form shares the context-free and semantic front half:

```text
source → parse → resolve → check
```

Resolution establishes meaning, provenance, the shared relationship contract, and available
realization references. It does not choose or dispatch an implementation. Subsequent transitions
are explicit:

```text
meaning
→ eligibility
→ realization selection
→ preparation
→ appraisal (actions)
→ performance (explicitly authorized actions/updates)
→ observation
→ conformance
→ local commitment decision
→ final account
```

Expressions evaluate without commitment. Pure updates prepare and commit one immutable local
replacement only during `perform`. Actions form a proposal and are appraised without effects.
Once admitted action performance begins, observation, conformance, resource accounting, trust
updates, and the local commitment decision always complete; no stage can truncate that tail.

Explanation is a read-only projection over accumulated records. Inapplicable stages are absent.
An attempted inspection of a performance-only stage produces `StageRequiresPerformance`.

## Fixed grammar

```text
form        ::= update | action | application
update      ::= location "<-" (action | application)
action      ::= "do" application
application ::= path "(" [argument ("," argument)*] ")"
location    ::= identifier ("." identifier)*
path        ::= identifier ("." identifier)+
argument    ::= identifier | unsigned_integer
identifier  ::= [A-Za-z_][A-Za-z0-9_]*
```

One submission or UTF-8 `.grim` file contains one form. `do` is reserved and identifiers are
case-sensitive. Integer syntax retains its exact source lexeme for evidence even though the
canonical printer normalizes notation. Strings, signed numbers, Unicode identifiers, comments,
nested calls, blocks, declarations, and multiple forms remain deferred.

## Meaning, linking, and planning

`MeaningKey` establishes already-known semantic sameness. Temporary target IDs, Python identity,
tuple order, and contract IDs do not.

Context finalization applies these laws:

- same exposed name, `MeaningKey`, and relationship contract: merge sorted provenance and
  realization references;
- same exposed name with different meanings: return `ContextConflict`;
- same meaning with contract drift: reject linking;
- an unresolved conflict never creates `CoherentContext`.

All realizations contributed under one meaning must agree on the receiver, inputs, result space,
result context, conditions, authority, effects, resource dependencies, guarantees, and abstract
dependencies declared by the shared `RelationshipContract`.

Planning filters candidates using applicability evidence, current values, disabled trust state,
required guarantees, declared resource estimates, System policy, and caller requirements. It
produces one of:

- `RealizationSelection`, containing the selected realization, every eligible alternative,
  rejected alternatives with reasons, and the inspectable selection rule;
- `NoApplicableRealization`;
- `UnresolvedRealizationSelection` when multiple candidates remain without a rule.

A sole candidate is selected automatically but still recorded. Ordering is used only to make
reports deterministic. Operation dispatch is keyed by the recorded implementation ID; action
execution and observation are keyed by adapter IDs.

Structural and context dots follow the same law. Resolution preserves the semantic path, then
planning selects and materializes each step as `PlannedPathStep`. Nested locations are not read
before their structural realizations have been selected.

## Provenance without annotated values

Values remain immutable, unannotated values, so equal values remain equal. Evidence belongs to
semantic events:

- `ResolutionAnchor` records the root, definition, context, and binding provenance;
- `ResolutionStep` records each dot's meaning, shared contract, candidates, and provenance;
- `ResolvedInput` records a named binding trace or exact literal span and lexeme;
- `OperationInvocation` records inputs, judgments, selection, estimates, and cost;
- `ValueDerivation` records the declared result case and producing invocation;
- `ActionReport` records proposal, appraisal, execution boundary, observation, functional outcome,
  conformance, resources, commitment, and trust;
- `ReplacementBasis` records the derivation or action report justifying a local replacement.

Tagged JSON projections add `$record` discriminators. The provenance workbench view exposes
anchors, path steps, input origins, realization selection, and derivation.

## Structured contracts and results

Contracts are serializable semantic claims and contain no Python callables. Their obligations are
identified by `MeaningKey` and cover inputs, results, conditions, authority, effects, resources,
and guarantees. Realizations reference named applicability rules, evaluators, estimators,
classifiers, executors, and observers. Registered host rules return explicit evidence.

Every `ObligationJudgment` contains the obligation, rule, evidence, conclusion, applicable policy,
and unknown facts. System policy owns authority interpretation, resource limits, required
guarantees, disabled realizations, and selection preferences.

`ResultKind` is closed over value, absence, invalid input, action success, operational failure, and
partial completion. Result classifiers make a claim, then the kernel post-validates the result
family, value kind/definition, proposal identity, effects, and resource dimensions. Host output
that cannot conform becomes `RealizationConformanceViolation`; it is never rewritten as `Invalid`
or `OperationalFailure`.

`ReportedOccurrence` retains only safe boundary evidence: qualified host type, canonical stable
serialization when available, serialization status, realization ID, and proposal ID. Arbitrary
live Python objects never enter reports or local state.

## Performance, observation, and trust

Execution adapters and observers are separate. An internal `HostActionExecution` may carry an
ephemeral resulting-state hint, but only the observer establishes semantic evidence. Observation
has an explicit result space:

- `ObservationEstablished`;
- `ObservationPartial`;
- `ObservationUnavailable`;
- `ObservationContradictory`.

Observer failure never means “no System change.” Incomplete observation yields
`OutcomeUncertain`, withholds local commitment, and creates an unresolved trust condition.

Resource dependencies belong to contracts, estimates and measurements to realizations, and limits
to System policy. Estimates, observations, limit judgments, and accounting discrepancies remain
separate records. Budget excess is a `Refused` appraisal, not an absent realization.

After post-effect conformance failure, V0:

1. advances to the best observed System state;
2. preserves the functional outcome and safe reported occurrence;
3. withholds local commitment;
4. emits `WorldTrustCondition` and `WorldTrustChange`;
5. disables the offending realization pending reconciliation;
6. allows unrelated pure reasoning;
7. requires a fresh fixture rebuild/reset before affected performance resumes.

V0 adds no rollback, compensation, or distributed recovery semantics.

## Replacement and interference

`PreparedReplacement` is created before action appraisal/performance. It records the planned
target, expected value kind/definition, accepted result obligation, replacement rule, local
revision basis, and—when creating a root—the binding definition, context, and provenance.

Commitment returns exactly one disposition:

- `CommitmentCommitted` with `LocalChange`;
- `CommitmentAlreadySatisfied` without a change;
- `CommitmentNotApplicable` when no declared successful value exists;
- `CommitmentWithheld` after conformance or observation uncertainty;
- `CommitmentInvalidated` after local interference, retaining the prepared target and reported
  value as unresolved evidence.

External success is never rewritten because local commitment failed. Root creation installs value,
definition, semantic context, and provenance together so the new binding remains resolvable.

## Generic fixtures

The kernel and workbench use only:

```text
FixtureRequest
- fixture
- fixture_options
```

The registry chooses its default without generic code naming a domain. Each fixture validates its
own options. The canonical action fixture owns all endpoint state, delivery, fault injection, and
receipt records; receipts are ordinary fixture-defined `ObjectValue`s. An unrelated alternate
fixture exercises the same public constructors and pure planning/evaluation path.

Repository case documents use `grimoire.workbench.case.v1`; reports use
`grimoire.workbench.report.v1`. Old scenario documents are rejected with an explicit version
error. No compatibility path is retained.

## Workbench surface

The public transitions are:

```python
inspect_working(source, world, through=None)
prepare_working(source, world, requirements=())
perform_working(source, world, requirements=())
```

CLI routes are:

```text
grimoire FILE.grim          # open through checking; no effects
grimoire inspect FILE.grim  # complete safe inspection
grimoire prepare FILE.grim  # prepare/appraise; no effects
grimoire perform FILE.grim  # fresh preparation + mandatory accounting tail
grimoire --case FILE.json
```

Interactive commands are `:load`, `:fixture`, `:configure`, `:through`, `:inspect`, `:prepare`,
`:perform`, `:show`, `:state`, `:export`, `:reset`, and `:quit`. `:prepare` and `:perform` accept
the same optional planning-requirement names.

Interactive `:perform` always recomputes preparation. If its semantic fingerprint differs from the
last displayed preparation, the first command only displays the new account; a second unchanged
command with the same requirements authorizes performance. Requirement-aware partial preparation
is rejected because only a complete preparation can produce an authorization fingerprint. The
session stores reports and a canonical fingerprint, never an executable prepared token. Direct
CLI `perform` is the explicit one-shot authorization.

Fingerprints use a deterministic tagged, sorted, compact JSON projection of content-addressed
source identity and text, fixture and options, local/System revisions, meanings, target basis,
selected realization IDs, caller requirements, obligations, judgments, estimates, policy,
expected effects, result cases, and replacement rule. Python object identity and ordinary
`repr()` are excluded.

## Dependencies and verification

Runtime dependencies are bounded Pyparsing 3.3, Pydantic 2.13, Rich 15, and prompt-toolkit 3.0.
Development uses pytest 9, Hypothesis 6, coverage 7, Ruff 0.15, and mypy 2.2. Ruff is the sole
formatter/linter and mypy the blocking type checker. Broader libraries from the earlier inventory
remain deferred until a measured semantic requirement selects them.

Verification covers constructor invariants, context order independence, parse/render/parse
stability, exact source evidence, typed semantic resolution, order-independent planning, every
selection result, immutable evaluation/replacement, all appraisal and observation result spaces,
safe host output, conformance faults, explicit trust disabling, interference, reset recovery,
fixture independence, route safety, deterministic fingerprints, and architectural vocabulary
scans.

Passing V0 does not approve broader syntax, modules, roles, external I/O, concurrency,
transactions, optimization, reconciliation, or a production runtime.
