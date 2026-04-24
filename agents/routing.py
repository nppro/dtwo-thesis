"""
DTWO Picker Routing — S-shape Heuristic Baseline
==================================================
S-shape: traverse aisles containing picks in x-sorted order,
alternating direction (enter from bottom, then top, then bottom…).
Within each aisle, visit pick locations in the traversal direction.

Input:  list of PickLocation objects for one batch
Output: ordered list of original_location strings (the pick route)

The route starts and ends at the depot (entry/exit point = nearest
Left Corridor waypoint at y≈-29, i.e. LC-01 at approximately (66, -29)).
Depot handling (travel to/from) is managed by the SimPy picker process.
"""
from __future__ import annotations

from dataclasses import dataclass

DEPOT = "LC-01"   # entry/exit point — leftmost corridor, bottom of warehouse


@dataclass
class PickLocation:
    original_location: str
    x_cm: float
    y_cm: float
    aisle_label: str = ""

    def __post_init__(self) -> None:
        if not self.aisle_label:
            self.aisle_label = self.original_location.rsplit("-", 1)[0]


def s_shape_route(
    pick_locations: list[PickLocation],
) -> list[str]:
    """
    Compute an S-shape pick route.

    Returns ordered list of original_location strings,
    not including the depot start/end (handled by SimPy process).

    Algorithm:
    1. Group pick locations by aisle_label
    2. Sort aisles by representative x_cm (mean, ascending)
    3. Even-indexed aisles (0, 2, …): visit bottom-to-top (ascending y_cm)
       Odd-indexed aisles  (1, 3, …): visit top-to-bottom (descending y_cm)
    4. Concatenate all ordered picks into one route list
    """
    if not pick_locations:
        return []

    # Group by aisle
    aisle_map: dict[str, list[PickLocation]] = {}
    for pl in pick_locations:
        aisle_map.setdefault(pl.aisle_label, []).append(pl)

    # Sort aisles by mean x_cm (ascending)
    sorted_aisles = sorted(
        aisle_map.items(),
        key=lambda kv: sum(p.x_cm for p in kv[1]) / len(kv[1]),
    )

    route: list[str] = []
    for idx, (aisle_label, aisle_locs) in enumerate(sorted_aisles):
        # Alternate direction: even → ascending y, odd → descending y
        reverse = (idx % 2 == 1)
        ordered = sorted(aisle_locs, key=lambda p: p.y_cm, reverse=reverse)
        route.extend(p.original_location for p in ordered)

    return route
