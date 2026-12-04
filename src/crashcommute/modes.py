"""Travel-mode crash definitions (Phase 2a decisions; see PROJECT_GUIDE.md).

- walk  = ped_injured_or_killed
- bike  = cyclist_injured_or_killed OR (other_injured_or_killed AND a bike, e-bike,
          pedicab or e-scooter is among the vehicle types). Secondary metric:
          bike_vehicle_any = bike_vehicle_involved (any severity).
- drive = every crash; the injury and fatal subsets are reported separately.

Severity splits: ``<mode>_injury`` = severity "injury" (someone hurt, nobody killed);
``<mode>_fatal`` = severity "fatal". Walk and bike crashes are injury-or-fatal by
definition, so ``walk = walk_injury + walk_fatal`` (same for bike).

People counts by road user: cyclists include the "other" injured/killed people of a
crash when a micromobility vehicle is involved (the same rule as the bike mode).
"""

from __future__ import annotations

import pandas as pd

from . import clean

MODES = ["walk", "bike", "bike_vehicle_any", "drive_all", "drive_injury", "fatal"]
PERSON_COLS = [
    "ped_injured", "ped_killed",
    "cyc_injured", "cyc_killed",
    "mot_injured", "mot_killed",
    "persons_injured", "persons_killed",
]


def ensure_derived(df: pd.DataFrame) -> pd.DataFrame:
    """Add any Phase 1/2a derived columns that an older crashes file lacks.

    Recomputes ``bike_vehicle_involved`` with the current matcher (pedicabs count
    as bikes since Phase 2a) and adds ``micromobility_involved``, ``time_unknown``
    and the ``number_of_other_*`` columns when missing.
    """
    out = df
    if "number_of_other_injured" not in out.columns:
        out = clean.derive_severity(out)
    out, _ = clean.derive_bike_involved(out, verbose=False)
    out = clean.derive_micromobility_involved(out)
    out = clean.flag_time_unknown(out)
    return out


def add_mode_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Boolean mode/severity flags and people counts by road user."""
    out = ensure_derived(df)
    sev = out["severity"].astype(str)
    injury, fatal = sev.eq("injury"), sev.eq("fatal")
    micro_other = out["other_injured_or_killed"] & out["micromobility_involved"]

    out["walk"] = out["ped_injured_or_killed"].astype(bool)
    out["bike"] = out["cyclist_injured_or_killed"].astype(bool) | micro_other
    out["bike_vehicle_any"] = out["bike_vehicle_involved"].astype(bool)
    out["drive_all"] = True
    out["drive_injury"] = injury
    out["fatal"] = fatal
    for m in ["walk", "bike"]:
        out[f"{m}_injury"] = out[m] & injury
        out[f"{m}_fatal"] = out[m] & fatal

    mm = out["micromobility_involved"].astype(bool)
    out["ped_injured"] = out["number_of_pedestrians_injured"]
    out["ped_killed"] = out["number_of_pedestrians_killed"]
    out["cyc_injured"] = out["number_of_cyclist_injured"] + out["number_of_other_injured"].where(mm, 0)
    out["cyc_killed"] = out["number_of_cyclist_killed"] + out["number_of_other_killed"].where(mm, 0)
    out["mot_injured"] = out["number_of_motorist_injured"]
    out["mot_killed"] = out["number_of_motorist_killed"]
    # Persons totals: the reported total, or the road-user sum if that is larger (1 known row).
    for o in ("injured", "killed"):
        sub = sum(out[f"number_of_{u}_{o}"] for u in ("pedestrians", "cyclist", "motorist"))
        out[f"persons_{o}"] = out[f"number_of_persons_{o}"].where(out[f"number_of_persons_{o}"] >= sub, sub)
    return out
