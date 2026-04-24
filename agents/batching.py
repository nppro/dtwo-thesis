"""
DTWO Order Batching — FCFS Baseline
=====================================
FCFS (First-Come First-Served): assign WaveAssignment rows to
picker batches in insertion order, up to trolley capacity of 27.

Each Batch is a dataclass holding the list of WaveAssignment IDs
that one picker will collect in one tour.

Trolley capacity: 27 items (thesis-overview.md).
One batch → one picker tour → one SimPy picker process.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from db.models import WaveAssignment

TROLLEY_CAPACITY = 27   # items per picker tour


@dataclass
class Batch:
    wave_assignment_ids: list[int] = field(default_factory=list)
    total_quantity: int = 0

    @property
    def is_full(self) -> bool:
        return self.total_quantity >= TROLLEY_CAPACITY

    def add(self, wa_id: int, quantity: int) -> None:
        self.wave_assignment_ids.append(wa_id)
        self.total_quantity += quantity


def form_fcfs_batches(
    wave_assignments: list["WaveAssignment"],
) -> list[Batch]:
    """
    Form FCFS batches from a list of WaveAssignment ORM objects.

    WaveAssignments are taken in list order (insertion/query order).
    Each batch fills up to TROLLEY_CAPACITY items.
    Returns list of Batch objects (one per picker tour).
    """
    batches: list[Batch] = []
    current = Batch()

    for wa in wave_assignments:
        qty = wa.quantity_to_pick

        # If current batch is full, seal it and start a new one
        if current.is_full:
            batches.append(current)
            current = Batch()

        # If adding this pick would overflow and we already have items,
        # seal current batch first
        if current.total_quantity + qty > TROLLEY_CAPACITY and current.wave_assignment_ids:
            batches.append(current)
            current = Batch()

        current.add(wa.id, qty)

    if current.wave_assignment_ids:
        batches.append(current)

    return batches
