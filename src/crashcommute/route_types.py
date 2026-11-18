"""ORS waytype intervals on ORIGINAL geometry edges (end index is exclusive).

Unknown, absent, conflicting or invalid metadata never authorizes street matching.
https://giscience.github.io/openrouteservice/api-reference/endpoints/directions/extra-info/waytype
"""
from __future__ import annotations
import numpy as np

POLICY_VERSION = 'waytype-parent-links-v2'
ROAD_TYPES = frozenset({1, 2, 3})
PATH_TYPES = frozenset({4, 5, 6, 8, 9, 10})


def edge_types(n_coords, intervals, *, unassigned=0):
    result = np.full(max(n_coords - 1, 0), unassigned, dtype=int)
    assigned = np.zeros(len(result), dtype=bool)
    conflict = np.zeros(len(result), dtype=bool)
    if intervals is None:
        return result
    if not isinstance(intervals, (list, tuple, np.ndarray)):
        return result
    # Malformed bounds can indicate a different geometry: reject the complete
    # metadata array, rather than partially trusting a shifted index catalogue.
    for item in intervals:
        if not isinstance(item, (list, tuple, np.ndarray)) or len(item) != 3:
            return np.full_like(result, unassigned)
        if any(isinstance(x, (bool, np.bool_)) or not isinstance(x, (int, np.integer)) for x in item):
            return np.full_like(result, unassigned)
        start, stop, code = item
        if not (0 <= start < stop <= len(result)) or not 0 <= code <= 10:
            return np.full_like(result, unassigned)
        sl = slice(start, stop)
        conflict[sl] |= assigned[sl] & (result[sl] != code)
        result[sl] = code
        assigned[sl] = True
    result[conflict] = unassigned
    return result
