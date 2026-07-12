"""Composition and finalization of explainable semantic contexts."""

from __future__ import annotations

from collections import defaultdict

from grimoire.model import (
    CoherentContext,
    ContextConflict,
    ContextDraft,
    DefinitionRegistry,
    ModelInvariantError,
    Name,
    RelationshipCandidate,
    _new_coherent_context,
)


def finalize_context(
    draft: ContextDraft, registry: DefinitionRegistry
) -> CoherentContext | ContextConflict:
    """Link a draft into a context in which every exposed name is coherent.

    Candidate implementation references never establish semantic equality.  A
    shared :class:`MeaningKey` does, after the registry has established that the
    referenced definition exists and is coherent.
    """

    grouped: dict[Name, list[RelationshipCandidate]] = defaultdict(list)
    for candidate in draft.candidates:
        if registry.get(candidate.meaning_key) is None:
            raise ModelInvariantError(
                f"relationship {candidate.exposed_name} uses an unregistered "
                f"meaning key {candidate.meaning_key}"
            )
        grouped[candidate.exposed_name].append(candidate)

    merged: list[RelationshipCandidate] = []
    for exposed_name in sorted(grouped, key=lambda name: name.text):
        candidates = grouped[exposed_name]
        keys = tuple(sorted({candidate.meaning_key for candidate in candidates}))
        provenance = tuple(
            sorted({item for candidate in candidates for item in candidate.provenance})
        )
        if len(keys) != 1:
            return ContextConflict(
                context_id=draft.identifier,
                exposed_name=exposed_name,
                meaning_keys=keys,
                provenance=provenance,
            )

        contracts = {candidate.contract for candidate in candidates}
        if len(contracts) != 1:
            raise ModelInvariantError(
                f"relationship {exposed_name} contributes incompatible contracts "
                f"for meaning {keys[0]}"
            )
        contract = next(iter(contracts))

        merged.append(
            RelationshipCandidate(
                exposed_name=exposed_name,
                meaning_key=keys[0],
                contract=contract,
                provenance=provenance,
                realization_ids=tuple(
                    sorted(
                        {
                            identifier
                            for candidate in candidates
                            for identifier in candidate.realization_ids
                        }
                    )
                ),
            )
        )

    return _new_coherent_context(identifier=draft.identifier, relationships=tuple(merged))


__all__ = ["finalize_context"]
