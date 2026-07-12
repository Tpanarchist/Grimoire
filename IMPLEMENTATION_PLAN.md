# Grimoire V0 — Corrected Executable Semantic Workbench

This document is the provisional Python 3.13 implementation plan. Semantic law remains
authoritative in `README.md`; this plan does not broaden Grimoire's language.

Decision labels used below:

- **Established semantic law** — authoritative in `README.md`.
- **Implication derived from that law** — required for those laws to hold.
- **Provisional Python implementation choice** — replaceable host machinery.
- **Deferred language decision** — intentionally unresolved after V0.

The host target is regular-GIL CPython 3.13.13, expressed as
`requires-python = ">=3.13,<3.14"`.

## Milestones

1. Immutable records, semantic constructors, `MeaningKey`, coherent-context finalization,
   and fixture-independent world construction.
2. The fixed V0 parser and canonical printer.
3. Typed path resolution, provenance traces, and contract checking.
4. Pure expression application and explicit local replacement.
5. Messenger appraisal, execution, observation, and conditional result binding.
6. A source-first terminal workbench and complete conformance proof.

No milestone expands the grammar.

## Branched pipeline

Every form shares the front half:

```text
source → parse → resolve → check
```

It then follows exactly one semantic branch:

```text
expression → evaluate → report value
update     → validate location → evaluate right side → replace → report local change
action     → form proposal → appraise → execute if admitted → observe System → report
update containing action
           → validate local target → form proposal → appraise → execute if admitted
           → observe System → bind reported value only on success → report
```

Explanation is a read-only projection over artifacts accumulated along the selected branch.
Inapplicable stages are absent, never placeholder optionals. `StageKind` contains `SOURCE`,
`PARSED`, `RESOLVED`, `CHECKED`, `LOCATION_VALIDATED`, `VALUE_EVALUATED`,
`ACTION_PROPOSED`, `APPRAISED`, `ACTION_EXECUTED`, `SYSTEM_OBSERVED`, `LOCAL_REPLACED`,
and `REPORTED`.

## Record boundaries

The initial record families are:

| Family | Records |
|---|---|
| Source and syntax | `SourceDocument`, `SourcePosition`, `SourceSpan`, `Name`, `NameSyntax`, `IntegerSyntax`, `PathSyntax`, `ApplicationSyntax`, `ActionSyntax`, `UpdateSyntax`, `FormSyntax` |
| Values and state | `LogicValue`, `IntegerValue`, `TextValue`, `ObjectValue`, `CollectionValue`, `MapValue`, `ReceiptValue`, `Binding`, `LocalState` |
| Semantic identity | `MeaningKey`, `SemanticDefinition`, `DefinitionRegistry` |
| Relationships and contexts | `RelationshipOrigin`, `Provenance`, `RelationshipCandidate`, `ContextDraft`, `CoherentContext`, `ContextConflict` |
| Resolution | `ResolvedValue`, `ResolvedLocation`, `ResolvedOperation`, `ResolvedAction`, `ResolvedContext`, `ResolutionStep`, `ResolutionTrace` |
| Contracts and cost | `ValueRequirement`, `ResultCase`, `Dependency`, `OperationContract`, `OperationImplementation`, `ActionContract`, `ContractCheck`, `CostExplanation` |
| Expression results | `ValueProduced`, `Absent`, `Invalid` |
| Appraisal judgments | `Admitted`, `Denied`, `Refused` |
| Execution outcomes | `ActionSucceeded`, `OperationalFailure`, `PartialCompletion` |
| Observed changes | `LocalChange`, `SystemChange` |
| Action/System state | `ActingContext`, `ActionProposal`, `MessengerMode`, `MessengerState`, `Delivery` |
| Pipeline and boundary | `PipelineReport`, `WorkbenchCaseDocument`, `WorkbenchReportDocument` |

There is no universal `ResolvedTarget` and no universal `Outcome`. Trusted records use frozen,
slotted, keyword-only dataclasses, enums, tuples, and frozensets. Pydantic is confined to strict,
versioned import/export documents. Grimoire-owned constructors enforce all invariants.

## Fixed V0 grammar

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
case-sensitive. Pyparsing reads the context-free form and results are immediately converted to
Grimoire records with exact spans. Unknown names parse and fail during typed resolution.

Strings, signed numbers, Unicode identifiers, comments, nested calls, blocks, multiple forms,
and declarations are deferred.

## Semantic identity and contexts

Relationships merge only after semantic identity has already been established. A Grimoire-owned
constructor assigns an opaque `MeaningKey`; a `DefinitionRegistry` prevents reuse of one key for
incompatible definitions. Context finalization applies exactly:

- same exposed name and same `MeaningKey`: merge sorted provenance;
- same exposed name and different `MeaningKey`: return `ContextConflict`;
- any unresolved conflict: do not produce a `CoherentContext`.

Temporary target IDs, contract IDs, Python object identity, and Python equality do not define
semantic equivalence. Future source-level declaration, proof, import, and alias syntax is deferred.

## Fixture-independent kernel

Canonical examples live beneath `fixtures/canonical_world` and package fixture builders, outside
the semantic kernel. Every binding, relationship, contract, implementation, context, actor, and
System is built through the same exported constructors used by an unrelated alternate fixture.
The parser, finalizer, resolver, checker, evaluator, appraiser, and action protocol contain no
branches for canonical names or examples.

Deleting the canonical fixture must leave the kernel and alternate fixture functional.

## Contracts and replacement

V0 demonstrates four contracts:

| Contract | Result space | Cost evidence |
|---|---|---|
| `Collection.contains(value)` | Pure `LogicValue`; incompatible input is `Invalid` | At most collection-length comparisons |
| `Integer.subtract(integer)` | Pure `IntegerValue`; receiver unchanged | Operand bit length |
| `Map.at(text)` | A produced value or `Absent` | At most entry-count comparisons |
| `Messenger.send(text)` | Denial, refusal, success, operational failure, or partial completion | Appraisal plus reported Messenger work |

Contracts define meaning and result spaces; implementations separately provide executable behavior
and explain cost. Dynamic map entries never participate in dotted resolution. A written action
without `do`, or a pure operation prefixed by `do`, fails checking.

Update targets resolve and validate as `ResolvedLocation` before their right sides run. Root targets
may create bindings; nested targets must traverse existing structure. Successful replacement
rebuilds only the affected immutable structural path. Invalid evaluation, denial, refusal,
operational failure, or a missing reported action value leaves local state unchanged.

## Deterministic Messenger fixture

| Scenario | Appraisal/execution | System change | Local receipt |
|---|---|---|---|
| `success` | admitted and succeeds | append complete delivery and create `receipt-0001` | bound |
| `denied` | authority evidence absent | none | unchanged |
| `refused` | non-empty message condition fails | none | unchanged |
| `failed` | failure before recording delivery | none | unchanged |
| `partial` | record incomplete delivery, then fail to report a receipt | preserved and reported | unchanged |

The local action-update target is validated before appraisal. Judgment, execution outcome,
`SystemChange`, and `LocalChange` remain separate artifacts; binding follows only
`ActionSucceeded`.

## Workbench and dependencies

`grimoire` starts the prompt, `grimoire path.grim` runs a source file, and
`grimoire --case path.json` imports a strict versioned case. Commands are `:load`, `:scenario`,
`:through`, `:show`, `:state`, `:export`, `:reset`, and `:quit`. Interactive, source-file, and case
routes call the same pipeline.

Runtime dependencies are bounded Pyparsing 3.3, Pydantic 2.13, Rich 15, and prompt-toolkit 3.0.
Development dependencies are pytest 9, Hypothesis 6, coverage 7, Ruff 0.15, and mypy 2.2. Ruff is
the sole formatter/linter and mypy the sole blocking type checker. Other packages considered in the
earlier inventory remain deferred candidates rather than dependencies. In particular, V0 excludes
Typer, attrs, Pyrefly, `ty`, Nox, NetworkX, SymPy, AnyIO, structlog, alternate serializers,
profilers, native compilation, documentation generators, and AI/agent packages. They may be
reconsidered only when a later semantic or measured host requirement selects them.

## Conformance

Milestone 1 proves constructor invariants, deep immutability, `MeaningKey` registration and merge
laws, record-family separation, fixture parity, and the absence of canonical vocabulary in kernel
modules. Full V0 adds property tests for parse/render/parse stability, formatting idempotence,
explicit-left-fold resolution, context-order independence, and evaluator immutability.

Branch tests prove that expressions never appraise or execute, pure updates never appraise or
execute, actions never replace local state, and action-containing updates bind only successful
reported values. Messenger tests cover all five scenarios with separate assertions for appraisal,
execution, System observation, and local change. Semantic core modules require 100% branch coverage
and the project requires at least 95% overall. Acceptance ends with `uv build` and a fresh CPython
3.13 wheel smoke test.

Passing V0 does not approve broader syntax, modules, roles, external I/O, concurrency,
transactions, optimization, or a production runtime.
