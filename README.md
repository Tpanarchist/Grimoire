# Grimoire

> **Draft 0.2 — Semantic Manifesto and Reference Implementation Covenant**

Grimoire is a proposed general-purpose programming language built from English vocabulary arranged through a small mathematical notation.

Its purpose is not to make code understandable without learning. Its purpose is to make unfamiliar code understandable by derivation once a small set of stable rules has been learned.

Meaning in Grimoire must come from explicit relationships, contracts, and judgments rather than hidden precedence, historical trivia, private grammar, or surprising runtime behavior.

This manifesto establishes the semantic direction of the language. It does not yet define a complete grammar, type system, module system, runtime, compiler, or implementation.

---

## The Seven Arts

Grimoire is organized through the Trivium and Quadrivium.

These are not separate mini-languages. They are seven ordered semantic domains through which a complete program can be understood.

### Trivium

#### Language

Language names and states things.

It governs objects, operations, properties, relationships, vocabulary, and the formation of meaningful expressions.

#### Logic

Logic determines what follows.

It governs validity, compatibility, implication, conditions, permission, refusal, contradiction, and judgment.

#### Expression

Expression determines how meaning is represented.

It governs readable source, mathematical symbols, explanations, diagnostics, documentation, and alternate views of the same semantic structure.

### Quadrivium

#### Arithmetic

Arithmetic measures and calculates.

It governs values, quantities, comparison, cost, scale, and the composition of measurable behavior.

#### Structure

Structure arranges and connects.

It governs paths, parts, containment, position, address, hierarchy, and named relationships between contexts.

#### Composition

Composition combines and transforms.

It governs application, calculation, binding, replacement, sequencing, repetition, and the construction of larger behavior from smaller behavior.

#### System

System establishes the surrounding whole.

It governs environments, actors, boundaries, authority, resources, external interactions, and the conditions under which actions occur.

---

## Ownership Boundaries

Each art has a distinct responsibility.

- **Language** owns names and stated relationships.
- **Logic** owns judgments about validity, compatibility, and permission.
- **Expression** owns notation and presentation.
- **Arithmetic** owns quantities, measurement, and cost reasoning.
- **Structure** owns contextual paths and arrangement.
- **Composition** owns calculation, application, binding, and replacement.
- **System** owns environments, actors, authority, and external effects.

These boundaries prevent one concern from silently impersonating another.

A name does not grant permission.

A dotted path does not imply ownership.

A successful calculation does not imply a state change.

An available action does not imply that a particular actor may perform it.

A readable expression does not excuse ambiguous semantics.

---

## Characteristic Form

Grimoire’s characteristic visual form is:

`subject.context.operation(arguments)`

For example:

`player.inventory.contains(key)`

This expression is read strictly from left to right:

1. Begin with `player`.
2. Traverse the explainable relationship `inventory`.
3. Resolve the operation `contains` in the resulting context.
4. Apply that operation to `key`.
5. Return the operation’s result.

The written form uses English vocabulary, but its organization is mathematical and structural rather than conversational.

Grimoire does not attempt to parse unrestricted natural language.

---

## Initial Notation

The following notation is provisional but semantically meaningful.

### Dot: `.`

A dot traverses one explainable relationship from the context immediately to its left.

`player.inventory`

means that `inventory` is resolved from the context established by `player`.

`player.inventory.contains`

means that `contains` is resolved from the context established by `player.inventory`.

A dotted name may arise from structure, a fulfilled role, composition, or a System rule.

Every dotted resolution must have inspectable provenance.

A dot never silently becomes arbitrary runtime key lookup.

### Application: `()`

Parentheses apply a resolved operation to inputs and return a value.

`player.inventory.contains(key)`

applies `contains` to `key`.

An ordinary application does not mutate its receiver and does not implicitly write its result into any earlier path segment.

### Binding or replacement: `<-`

The arrow visibly binds or replaces the value at a location.

`player.health <- player.health.subtract(10)`

The right side calculates a value.

The left side identifies the location that receives it.

The expression `player.health.subtract(10)` alone does not change `player.health`.

### Action: `do`

`do` marks an appraised interaction with an external System.

`receipt <- do messenger.send(message)`

The action is resolved, appraised, and—if admitted—performed.

The arrow stores the action’s reported result. It is not what causes the external effect.

This manifesto does not require actions to be first-class user values.

---

## The Governing Distinction

> **Expressions calculate. Updates replace. Actions act.**

This is a foundational law.

### Expressions calculate

Expressions produce values.

`player.inventory.contains(key)`

returns a logical result.

`player.health.subtract(10)`

returns a calculated value.

Expressions do not mutate their receivers.

### Updates replace

Updates explicitly bind or replace values at visible locations.

`player.health <- player.health.subtract(10)`

The state change is visible in the source.

### Actions act

Actions interact with an external or nonlocal System.

`do console.print(message)`

`do file.write(text)`

`do messenger.send(message)`

An ordinary-looking call must never conceal external I/O.

---

## Contextual Relationships

A dotted relationship does not need to be a nominal class field.

It may arise from:

- the object’s structure,
- a role the object fulfills,
- a composition in which it participates,
- or a rule supplied by the surrounding System.

What matters is not where the relationship originated, but whether its meaning and provenance are explainable.

For example:

`player.inventory.contains(key)`

may resolve as follows:

- `inventory` is supplied by the structure of `player`;
- `contains` is supplied by a collection relationship fulfilled by the resulting inventory;
- `key` is accepted by the operation’s contract;
- the result is logical;
- the expression changes no state.

The language must be able to explain that path.

---

## Dynamic Keyed Access

Runtime keyed data remains explicit.

`record.at(key)`

means dynamic lookup using the runtime value of `key`.

This is intentionally different from:

`record.name`

The dotted form follows a named semantic relationship.

The keyed form performs explicit dynamic lookup.

Dotted names never degrade into arbitrary map keys.

---

## Coherent Contexts

A completed context exposes one coherent meaning for each dotted name.

If structure, roles, compositions, or System rules introduce the same name, the collision must be resolved when the context is formed.

The composition must:

- prove the relationships compatible and merge them;
- explicitly select one;
- rename or alias one;
- or reject the context.

No hidden precedence chooses a winner.

No runtime collision policy defers the decision.

No caller is forced to repair ambiguity created elsewhere.

> **Ambiguity is resolved where relationships are composed, not where they are used.**

An ambiguous context is not usable.

---

## Vocabulary and Grammar

English word classes guide Grimoire’s vocabulary.

- Nouns usually name objects or values.
- Verbs usually name operations or actions.
- Adjectives usually name properties or states.
- Relational words may identify meaningful connections or argument roles.

This is guidance for clear vocabulary, not a requirement for unrestricted natural-language parsing.

Libraries may introduce new:

- objects,
- values,
- relationships,
- operations,
- actions,
- roles,
- compositions,
- and Systems.

Libraries may not introduce private grammar that readers must separately memorize.

> **Vocabulary remains open. Grammar remains shared.**

Other programming languages may eventually be described as Systems within Grimoire, but they do not mutate Grimoire’s own grammar.

---

## Contracts

Names alone are not enough to make unfamiliar code predictable.

Every operation requires an inspectable contract.

An operation contract accounts for:

- accepted inputs;
- returned values;
- the relationships that make the operation meaningful;
- dependencies and resources that may be used;
- its complete result space;
- whether further composition is valid;
- and the cost behavior supplied by a selected implementation.

Action contracts additionally account for:

- the acting context;
- the affected System;
- expected effects;
- required conditions;
- required authority;
- reported results;
- possible refusal;
- possible operational failure;
- and possible partial completion.

Contracts explain behavior. They do not automatically authorize it.

---

## Meaning and Permission

The existence of an operation does not imply permission to use it.

A relationship may establish that this action is meaningful:

`file.write(text)`

Logic must still determine whether this particular use is allowed.

That judgment may depend on:

- the actor;
- the target;
- the current state;
- capabilities;
- ownership;
- conditions;
- and governing System rules.

Roles may contribute evidence to meaning or permission, but a role is not the final source of truth.

> **Relationships establish what an operation means. Logic determines whether this particular use is allowed.**

---

## Action Appraisal

Actions are appraised before they are performed.

For:

`do file.write(text)`

the language must be able to account for:

- which file was resolved;
- which write action was resolved;
- which text was supplied;
- who or what is acting;
- which System may be affected;
- what conditions must hold;
- what authority is required;
- what effects are expected;
- what costs or dependencies may be involved;
- and what outcomes are possible.

The manifesto does not yet require a particular runtime object between action resolution and action performance.

It requires the judgment to be explainable.

---

## Complete Result Spaces

Every attempted operation or action has a complete and explainable result space.

Semantically different results must remain distinct where relevant.

These include:

- success;
- a valid negative result;
- absence;
- invalid input;
- unmet conditions;
- denied authority;
- refusal before execution;
- operational failure during execution;
- partial completion;
- and successful completion with a reported value.

For example, these are not interchangeable:

- `false`: the question was valid and the answer was negative;
- absence: no value was present;
- denial: the action was meaningful but not authorized;
- refusal: the action was not admitted for performance;
- failure: performance began but could not complete.

The eventual runtime representation of these outcomes is deferred.

The semantic distinctions are not.

---

## Cost

Cost must be explainable and compositional.

An abstract operation identifies possible dependencies and resources.

A selected implementation supplies concrete cost behavior.

Inputs and composition determine larger costs.

The surrounding System supplies the relevant units.

For example, `contains(item)` does not have one universal cost.

- An array-backed implementation may require linear search.
- A hash-backed implementation may offer expected constant-time lookup.
- A remote collection may introduce latency, external-resource use, and monetary cost.

Unknown, external, input-dependent, and unbounded costs must remain visible.

> **Cost is derived from implementation, input, composition, and System—not invented as a property of an operation’s name.**

---

## Primary Examples

### Contextual resolution and logical return

`player.inventory.contains(key)`

This:

- follows `inventory` from `player`;
- resolves `contains` from the inventory context;
- applies it to `key`;
- returns a logical result;
- and changes nothing.

### Calculation followed by explicit replacement

`player.health <- player.health.subtract(10)`

This:

- reads the current health value;
- calculates a value ten lower;
- and explicitly replaces the value at `player.health`.

The calculation and update remain visibly distinct.

### Appraised external action with reported result

`receipt <- do messenger.send(message)`

This:

- resolves the messenger and send action;
- appraises the acting context, authority, requirements, effects, and cost;
- performs the action if admitted;
- and stores the reported receipt.

### Explicit runtime key lookup

`record.at(key)`

This performs dynamic keyed access.

It does not pretend that the runtime key is a declared dotted relationship.

---

## Counterexamples

The following patterns violate the manifesto.

### Hidden receiver mutation

`player.health.subtract(10)`

must not secretly change `player.health`.

If state changes, the update must be visible.

### Arbitrary dynamic dots

`record.runtime_key`

must not silently mean `record.at(runtime_key)`.

Dynamic lookup remains explicit.

### Unresolved contextual collision

If two relationships expose `object.open`, the language must not silently choose one.

The context must reconcile or reject the collision before use.

### Implicit collection projection

`players.health`

must not silently mean “the health of every player” unless `health` is explicitly defined as a coherent relationship on the collection context.

Traversal through a collection is not inferred merely because its elements expose a name.

### Concealed I/O

`console.print(message)`

must not look like an ordinary expression while secretly performing I/O.

The action boundary must be visible:

`do console.print(message)`

### Hidden write-back through chaining

`player.inventory.remove(key)`

must not silently modify the player’s inventory.

It returns a value.

An update must be explicit:

`player.inventory <- player.inventory.remove(key)`

---

## Mapping the Forms to the Seven Arts

The foundational forms cross the seven semantic domains.

- Names and vocabulary belong to **Language**.
- Validity, result distinctions, and authority judgments belong to **Logic**.
- Dots, calls, arrows, action markers, and explanations belong to **Expression**.
- Values, quantities, and cost belong to **Arithmetic**.
- Contextual paths and relationships belong to **Structure**.
- Application, calculation, binding, and replacement belong to **Composition**.
- Actors, environments, authority, resources, and external actions belong to **System**.

A complete explanation of code may pass through all seven.

---

## Feature-Review Test

A proposed feature belongs in Grimoire only if a reader or independent software agent can explain it through the same inspectable model.

Given unfamiliar valid code, the reviewer must be able to determine:

1. What context each path begins from.
2. How every dotted name was resolved.
3. Which relationship supplied each resolution.
4. Which operation or action was applied.
5. What inputs were accepted.
6. What result space applies.
7. Whether any value was replaced.
8. Whether any external action occurred.
9. Which authority judgment was made.
10. Which dependencies and cost factors apply.
11. Why the composition is valid.
12. What remains unknown, external, or implementation-dependent.

If different capable readers must rely on hidden trivia to reach the same interpretation, the feature is underspecified.

If a feature cannot explain its meaning, effects, authority, outcomes, and cost dependencies through the common model, it does not yet belong in the language.

---

## Validation Laws

Every future design must preserve the following:

- Every example follows strict left-to-right contextual reasoning.
- Every dotted step has inspectable provenance.
- `false`, absence, denial, refusal, and failure are never silently collapsed.
- No expression mutates its receiver.
- No chained call implicitly writes back into an earlier path segment.
- No action is disguised as an ordinary call.
- Dynamic keyed lookup remains explicit.
- Ambiguous relationships are reconciled or rejected before the context becomes usable.
- Meaning and permission remain distinct judgments.
- Cost remains explainable from implementation, input, composition, and System.
- Libraries may extend vocabulary and relationships, but not introduce private grammar.

---

## Python 3.13 Reference Implementation

Grimoire's semantics are language laws. Python and its packages are implementation tools.

No Python package may become the hidden source of Grimoire's meaning. Every dependency must serve a named responsibility, remain behind an explicit boundary, and be replaceable without changing valid Grimoire programs.

### Host-language policy

The first reference implementation targets CPython 3.13.

It should use the Python 3.13 standard library before adding dependencies, especially:

- `typing` for explicit host-side interfaces;
- `dataclasses` and immutable standard values where Pydantic validation is unnecessary;
- `enum` for closed host implementation categories;
- `pathlib` for paths;
- `tomllib` for project configuration;
- `decimal` and `fractions` for exact arithmetic experiments;
- `graphlib` for dependency ordering;
- `contextvars` for explicit acting and evaluation contexts;
- `asyncio` and `concurrent.futures` only beneath the action runtime boundary;
- `logging` as the fallback logging contract;
- `json` for baseline interchange;
- `sqlite3` for optional local indexes or caches;
- `difflib` for explanation and formatting comparisons.

Python classes, exceptions, mutation, attribute lookup, and method dispatch are host mechanisms. They do not automatically define equivalent Grimoire semantics.

### Dependency law

A dependency is admitted only when all of the following are true:

1. It has one clear responsibility.
2. The standard library does not adequately cover that responsibility.
3. Its behavior can be isolated behind a Grimoire-owned interface.
4. It does not decide unresolved language semantics.
5. Its outputs can be validated independently.
6. Its removal would not change the meaning of valid Grimoire source.
7. Its Python 3.13 compatibility is verified before locking.

> **Use packages to implement Grimoire, never to define Grimoire.**

### Required foundation

The initial implementation should keep the required runtime set deliberately small.

#### Pydantic

Use Pydantic v2 for validated, inspectable, and serializable host representations of semantic contracts.

Initial uses include:

- source spans;
- names and paths;
- relationship provenance;
- operation contracts;
- action contracts;
- result-space descriptions;
- cost dependencies;
- context composition requests;
- resolution explanations;
- appraisal records.

Semantic records should be frozen by default. Transformations should produce new records rather than mutating shared semantic objects.

Pydantic models are not Grimoire objects. They are the reference implementation's checked representation of Grimoire meaning.

#### Pyparsing

Use one parser framework only.

Pyparsing is the initial reader tool because it allows the grammar to be written directly and inspected in Python. It should produce Grimoire-owned syntax records with source locations.

The reader must not consult runtime definitions to parse source.

The parser boundary is:

`source text -> syntax records`

not:

`source text + runtime environment -> guessed meaning`

The grammar remains replaceable. No downstream semantic component may depend on Pyparsing-specific result objects.

### Required conformance tools

#### pytest

Use pytest for example-based semantic tests, integration tests, and golden explanations.

#### Hypothesis

Use Hypothesis for properties that define the language more strongly than hand-selected examples can.

Required early properties include:

- parse then print then parse preserves semantic structure;
- every valid dotted path resolves left to right;
- dynamic keyed access never becomes dotted resolution;
- expressions never alter their inputs;
- updates alter only their declared location;
- actions cannot execute through the expression evaluator;
- ambiguous contexts cannot be finalized;
- equivalent merged relationships have one stable provenance account;
- result distinctions survive serialization;
- explanation output is deterministic for the same semantic record.

#### coverage

Use coverage to expose untested semantic branches, especially refusal, denial, absence, partial completion, and operational failure.

### Host-code discipline

#### Ruff

Use Ruff as the sole formatter and primary linter. Do not also install Black, isort, and Flake8 for overlapping work.

#### Pyrefly and ty

Use Pyrefly as the initial blocking type checker because it is stable and understands Pydantic-heavy code.

Use `ty` as a non-blocking secondary checker while its public behavior is still evolving. Independent disagreement between the checkers is useful evidence, but the project should not distort clear Python merely to satisfy both.

Once `ty` stabilizes sufficiently for the project, reevaluate whether one checker can replace the pair.

#### Bandit

Use Bandit for host-side security checks once actions can reach files, processes, networks, or credentials.

#### nox

Use nox to define repeatable checks without hiding them in shell-specific scripts.

The standard sessions should eventually include:

- tests;
- property tests;
- lint;
- format check;
- type checks;
- coverage;
- documentation build;
- package compatibility;
- semantic golden-file verification.

### Command line and interactive use

#### Typer

Use Typer for the ordinary command-line interface.

Likely commands include:

- `grimoire parse`;
- `grimoire explain`;
- `grimoire check`;
- `grimoire evaluate`;
- `grimoire appraise`;
- `grimoire run`;
- `grimoire format`;
- `grimoire contract`;
- `grimoire context`.

#### Rich

Use Rich for readable explanations, result distinctions, provenance trees, diagnostics, and tables.

Color must never be the only carrier of meaning.

#### prompt_toolkit

Use `prompt_toolkit` for the later REPL, including history, completion, multiline editing, and contextual help.

The REPL must use the same reader, resolver, contracts, and evaluator as files. It must not become a second language.

#### Pygments

Use Pygments for syntax highlighting after token classes stabilize.

Highlighting follows the grammar. It does not define the grammar.

### Explanation and semantic laboratories

These packages are useful, but they must remain optional.

#### NetworkX

Use NetworkX as an analysis and visualization adapter for:

- relationship provenance graphs;
- context composition graphs;
- dependency graphs;
- explanation paths;
- collision detection experiments;
- cycle analysis.

NetworkX must not become the canonical storage model of a Grimoire context. The semantic model remains Grimoire-owned and can be projected into a graph.

#### SymPy

Use SymPy as an Arithmetic oracle and adapter for:

- symbolic equivalence tests;
- simplification experiments;
- exact expression comparison;
- algebraic counterexamples;
- mathematical formatting;
- testing whether two calculations share a result but not a derivation.

SymPy does not define Grimoire Arithmetic. It is an independent implementation against which part of Grimoire's arithmetic can be checked.

### System and action adapters

These dependencies should not enter the initial semantic kernel.

#### AnyIO

Use AnyIO beneath the action executor when Grimoire begins supporting asynchronous external Systems.

Grimoire's distinction between expressions and actions must remain independent of AnyIO, asyncio, Trio, or any specific scheduler.

#### structlog

Use structlog for machine-inspectable action, appraisal, and provenance events.

Logs are observations of semantic events, not the semantic records themselves.

#### orjson

Use orjson for fast JSON interchange only after a canonical interchange schema exists and profiling justifies it.

The standard library `json` module remains the baseline reference.

#### msgpack

Use MessagePack only for optional binary transport or caches after the versioned semantic schema is stable.

Binary encoding must not become the sole readable representation of any contract or result.

### Documentation

#### MkDocs

Use MkDocs when the manifesto grows into a language reference.

Documentation should be generated from the same examples and contract records used by tests wherever practical.

The README remains the charter. Generated documentation may explain it but may not silently override it.

### Performance and distribution

Optimization comes after semantic conformance.

#### py-spy and Scalene

Use py-spy and Scalene to locate measured bottlenecks.

Do not optimize based on assumed cost.

#### Cython

Use Cython only for proven host-runtime hotspots behind stable interfaces.

Do not Cythonize unresolved semantics.

#### Nuitka

Consider Nuitka for later standalone distribution of the Python-hosted toolchain.

Distribution strategy must not be mistaken for Grimoire compilation.

#### Numba

Use Numba only for a future numerical backend whose input and output contracts are already stable. It is not appropriate as the general evaluator.

### AI and agent adapters

AI packages are not part of the language kernel.

#### Pydantic AI

Use Pydantic AI only for agent-based conformance experiments, such as asking independent agents to explain the same contract or generate code constrained by an inspectable schema.

#### Outlines

Use Outlines only when grammar-constrained model generation becomes useful for producing candidate Grimoire source.

#### Instructor

Do not add Instructor by default if Pydantic AI already covers the required structured-output boundary. Admit it only for a concrete provider integration that Pydantic AI does not cover cleanly.

Large orchestration frameworks do not belong in the initial project. Grimoire should test agents, not inherit an agent framework's worldview.

### Packages deliberately not selected

The package inventory contains many good tools that should not be combined merely because they are available.

Do not use overlapping packages for the same responsibility:

- no Pyparsing plus Parsy parser split;
- no Ruff plus Black plus isort plus Flake8 stack;
- no Typer plus Click plus Fire CLI stack;
- no Pydantic plus attrs plus Marshmallow semantic-model stack;
- no pytest plus Robot Framework for the same core tests;
- no several agent orchestration frameworks;
- no multiple logging frameworks;
- no multiple configuration frameworks.

Do not import abstractions that would decide deferred semantics:

- `returns` must not decide Grimoire's result representation;
- `transitions` must not decide Grimoire's state model;
- `box` must not define dotted resolution;
- Coconut must not define the language's functional semantics;
- Python exceptions must not automatically become Grimoire failure semantics;
- Python mutation must not automatically become Grimoire update semantics.

### Dependency tiers

The intended tiers are:

#### Tier 0 — standard library

Always available and preferred.

#### Tier 1 — semantic host core

- Pydantic
- Pyparsing

#### Tier 2 — conformance and host quality

- pytest
- Hypothesis
- coverage
- Ruff
- Pyrefly
- ty as secondary
- nox
- Bandit

#### Tier 3 — interface

- Typer
- Rich
- prompt_toolkit
- Pygments

#### Tier 4 — optional semantic adapters

- NetworkX
- SymPy

#### Tier 5 — optional System adapters

- AnyIO
- structlog
- orjson
- msgpack

#### Tier 6 — optional AI laboratory

- Pydantic AI
- Outlines
- Instructor only when separately justified

#### Tier 7 — measured optimization and distribution

- py-spy
- Scalene
- Cython
- Nuitka
- Numba for a numerical backend only

A higher tier may not leak assumptions downward into a lower tier.

### First implementation order

The package stack implies the following order:

1. Model immutable source spans, names, paths, relationships, contracts, and explanations with Pydantic.
2. Parse only the four manifesto examples with Pyparsing.
3. Print those syntax records back into one canonical form.
4. Prove parse/print round trips with Hypothesis.
5. Implement contexts and left-to-right relationship resolution.
6. Implement provenance explanations.
7. Reject ambiguous context composition before use.
8. Implement pure operation application.
9. Implement explicit location replacement.
10. Implement action appraisal without performing real I/O.
11. Add Typer and Rich commands for parse, explain, and check.
12. Add real action adapters only after refusal, denial, failure, and partial completion are tested.
13. Profile before introducing native acceleration.
14. Add agent conformance tests only after the language can explain itself without an agent.

The first executable milestone is not “run a program.”

It is:

> Parse `player.inventory.contains(key)`, resolve every step, return a logical result contract, and explain the complete path without hidden information.

## Deliberately Deferred

Draft 0.1 does not decide:

- the complete formal grammar;
- block syntax;
- the operator inventory;
- scope and binding rules;
- the type system;
- the role mechanism;
- result representation;
- exception or control-transfer behavior;
- the authorization mechanism;
- transaction semantics;
- concurrency;
- modules and package organization;
- compilation strategy;
- interpretation strategy;
- memory model;
- or runtime implementation.

`do` remains the provisional visible action form.

Actions are not required to be first-class user values.

This manifesto defines what Grimoire must mean before deciding how Grimoire must run.

---

## Closing Principle

Grimoire is not intended to eliminate learning.

It is intended to make learning compound.

A small set of stable rules should support a large and growing vocabulary without forcing each library, domain, or implementation to become a new language.

> **Meaning should be derived, not guessed.**

> **Expressions calculate. Updates replace. Actions act.**
