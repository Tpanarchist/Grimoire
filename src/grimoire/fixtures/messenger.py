"""Canonical fixture state; none of these records belong to the kernel."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from grimoire.model import Binding, Name, ObjectValue, TextValue


@dataclass(frozen=True, slots=True, kw_only=True)
class Delivery:
    """One externally observed delivery in the in-memory demonstration System."""

    identifier: str
    payload: str
    complete: bool

    def __post_init__(self) -> None:
        if not self.identifier.strip():
            raise ValueError("delivery identifier cannot be empty")


@dataclass(frozen=True, slots=True, kw_only=True)
class AuditEntry:
    """An intentionally separate external effect used by conformance tests."""

    identifier: str
    description: str

    def __post_init__(self) -> None:
        if not self.identifier.strip() or not self.description.strip():
            raise ValueError("audit entries require an identifier and description")


@dataclass(frozen=True, slots=True, kw_only=True)
class MessengerState:
    """Immutable external state observed by the canonical adapter."""

    deliveries: tuple[Delivery, ...] = ()
    audit_entries: tuple[AuditEntry, ...] = ()
    next_receipt: int = 1
    revision: int = 0

    def __post_init__(self) -> None:
        if self.next_receipt < 1 or self.revision < 0:
            raise ValueError("System counters cannot be negative")
        if len({item.identifier for item in self.deliveries}) != len(self.deliveries):
            raise ValueError("delivery identifiers must be unique")
        if len({item.identifier for item in self.audit_entries}) != len(self.audit_entries):
            raise ValueError("audit entry identifiers must be unique")


class MessengerResultKind(StrEnum):
    """Raw result families emitted by the fixture-owned host adapter."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    PARTIAL = "partial"


@dataclass(frozen=True, slots=True, kw_only=True)
class MessengerBoundaryResult:
    """Serializable data crossing the fixture adapter boundary."""

    proposal_id: str
    kind: MessengerResultKind
    receipt_identifier: str | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        if not self.proposal_id.strip():
            raise ValueError("boundary results require a proposal identifier")
        if self.kind is MessengerResultKind.SUCCEEDED:
            if self.receipt_identifier is None or self.reason is not None:
                raise ValueError("successful boundary results require only a receipt")
        elif self.reason is None or self.receipt_identifier is not None:
            raise ValueError("unsuccessful boundary results require only a reason")


def receipt_value(identifier: str) -> ObjectValue:
    """Create the fixture-defined receipt without introducing a kernel value kind."""

    if not identifier.strip():
        raise ValueError("receipt identifier cannot be empty")
    return ObjectValue(
        type_name=Name(text="DeliveryReceipt"),
        fields=(
            Binding(
                name=Name(text="identifier"),
                value=TextValue(value=identifier),
            ),
        ),
    )


__all__ = [
    "AuditEntry",
    "Delivery",
    "MessengerBoundaryResult",
    "MessengerResultKind",
    "MessengerState",
    "receipt_value",
]
