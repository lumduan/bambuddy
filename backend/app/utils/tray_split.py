"""Weight-split math for prints that traversed >1 AMS tray mid-print.

`state.tray_change_log` records `(global_tray_id, layer_num)` tuples every
time `tray_now` changes during a print (see `bambu_mqtt.py:1861`). At
completion, both the internal Spool inventory (`usage_tracker.py`) and the
Spoolman writer (`spoolman_tracking.py`) need to split a slot's total
weight across the segments those changes define — one call site per
inventory backend, one identical splitting algorithm.

The algorithm lives here so the two callers cannot drift: #1793 came from
`spoolman_tracking` never carrying the split at all, while `usage_tracker`
had shipped it since #957 and refined it in #1771. Sharing the helper is
the structural fix; each caller wraps its own "resolve segment tray →
charge N grams" side effect.
"""

from __future__ import annotations

# Qualified-name access (``threemf_tools.mm_to_grams(...)`` rather than
# ``from … import mm_to_grams``) so ``unittest.mock.patch`` on the
# threemf_tools module lands in the helper too — the pre-refactor
# ``usage_tracker`` call site imported at call-time inside a try block,
# which had the same testability property.
from backend.app.utils import threemf_tools
from backend.app.utils.tray_ids import RACK_EXTERNAL_IDS


def compute_tray_split_grams(
    tray_changes: list[tuple[int, int]],
    total_weight: float,
    slot_id: int,
    layer_usage: dict[int, dict[int, float]] | None,
    density: float,
    diameter: float,
    total_layers: int,
    last_layer_num: int,
) -> list[tuple[int, int, float]]:
    """Split ``total_weight`` for a single slice slot across tray segments.

    ``tray_changes`` is the ordered list ``[(global_tray_id, seg_start_layer), ...]``
    exactly as it appears in ``state.tray_change_log``. The last segment
    runs to the end of the print; every other segment ends at the next
    entry's ``seg_start_layer``.

    Preference order for per-segment grams — matches ``usage_tracker`` so
    both inventory backends split identically:

    1. **G-code cumulative extrusion** (``layer_usage``, indexed by 0-based
       filament id). Precise: uses the mm actually consumed between
       ``seg_start_layer`` and the next segment's start, then converts via
       Spoolman-authoritative ``density`` / ``diameter``.
    2. **Linear layer-ratio** — ``total_weight * segment_layers / denom``,
       with ``denom = total_layers or last_layer_num``. Firmware on P1S
       (observed) resets ``total_layer_num`` to 0 at print end, so the
       captured ``last_layer_num`` is the durable denominator (see
       ``usage_tracker.py:1132``). #1771 addressed the pre-fix behaviour
       of dumping everything onto the last segment.
    3. **Equal-split** — when neither denominator is available (server
       restart mid-print, missing state). Wrong but bounded — the last
       segment absorbs any rounding drift via the ``is_last`` branch.

    Returns ``[(seg_idx, global_tray_id, segment_grams)]``. Empty when
    ``tray_changes`` is empty; the caller decides whether to fall through
    to single-tray attribution (``len(tray_changes) <= 1``).
    """
    if not tray_changes:
        return []

    filament_id = slot_id - 1
    n_segments = len(tray_changes)
    denom = total_layers or last_layer_num
    results: list[tuple[int, int, float]] = []
    sum_previous = 0.0

    for seg_idx, (tray_global, seg_start_layer) in enumerate(tray_changes):
        is_last = seg_idx + 1 >= n_segments

        if is_last:
            segment_grams = total_weight - sum_previous
        elif layer_usage:
            seg_end_layer = tray_changes[seg_idx + 1][1]
            mm_at_start = threemf_tools.get_cumulative_usage_at_layer(layer_usage, seg_start_layer).get(filament_id, 0)
            mm_at_end = threemf_tools.get_cumulative_usage_at_layer(layer_usage, seg_end_layer).get(filament_id, 0)
            segment_grams = threemf_tools.mm_to_grams(mm_at_end - mm_at_start, diameter, density)
        else:
            seg_end_layer = tray_changes[seg_idx + 1][1]
            if denom > 0:
                segment_grams = total_weight * (seg_end_layer - seg_start_layer) / denom
            else:
                segment_grams = total_weight / n_segments

        sum_previous += segment_grams
        results.append((seg_idx, tray_global, segment_grams))

    return results


# --- Backported from upstream f815936d3 (#3840) onto 1.3.2 by Batt's fork. ---
# Drop this block when production moves to an upstream release that has #3840
# (1.3.3 or later). The helpers below are upstream's, trimmed to the
# single-filament path: 1.3.2 has no multi-filament backup split (#3650).


def _norm_colour(raw: object) -> str:
    """``RRGGBB`` upper-case: no ``#``, no alpha. Anything else reads as unknown."""
    if not isinstance(raw, str):
        return ""
    colour = raw.strip().lstrip("#").upper()
    return colour[:6] if len(colour) == 8 else colour


def tray_filaments_from_raw(raw_data: object, layout) -> dict[int, tuple[str, str]]:
    """``{global_tray_id: (TRAY_TYPE, RRGGBB)}`` from a printer's MQTT state.

    An empty tray, or one the payload names badly, reads as ``("", "")`` or is
    left out: unknown, which never blocks a split. Free-form MQTT data, so a
    malformed unit or tray costs only that entry.
    """
    if not isinstance(raw_data, dict):
        return {}
    filaments: dict[int, tuple[str, str]] = {}

    def _add(global_tray_id: int, tray: dict) -> None:
        tray_type = tray.get("tray_type")
        tray_type = tray_type.strip().upper() if isinstance(tray_type, str) else ""
        filaments[global_tray_id] = (tray_type, _norm_colour(tray.get("tray_color")))

    units = raw_data.get("ams") or []
    if isinstance(units, dict):  # also stored as the push's {"ams": [...]}
        units = units.get("ams") or []
    for unit in units if isinstance(units, list) else []:
        if not isinstance(unit, dict):
            continue
        for tray in unit.get("tray") or []:
            if not isinstance(tray, dict):
                continue
            try:
                ams_id, tray_id = int(unit.get("id", "")), int(tray.get("id", ""))
            except (TypeError, ValueError):
                continue
            _add(layout.tray_from_slot_key(ams_id, tray_id), tray)
    vt_trays = raw_data.get("vt_tray") or []
    for tray in [vt_trays] if isinstance(vt_trays, dict) else vt_trays if isinstance(vt_trays, list) else []:
        if not isinstance(tray, dict):
            continue
        try:
            _add(int(tray.get("id", 254)), tray)
        except (TypeError, ValueError):
            continue
    return filaments


def slot_filaments_from_usage(filament_usage: list | None) -> dict[int, tuple[str, str]]:
    """``{slot_id: (TYPE, RRGGBB)}`` from the slicer's per-slot usage (``type``, ``color``)."""
    filaments: dict[int, tuple[str, str]] = {}
    for usage in filament_usage or []:
        if not isinstance(usage, dict) or not isinstance(usage.get("slot_id"), int):
            continue
        material = usage.get("type")
        material = material.strip().upper() if isinstance(material, str) else ""
        filaments[usage["slot_id"]] = (material, _norm_colour(usage.get("color")))
    return filaments


def spool_filament(spool: object) -> tuple[str, str]:
    """``(MATERIAL, RRGGBB)`` of an inventory spool; unknown values read as ``""``."""
    material = getattr(spool, "material", None)
    material = material.strip().upper() if isinstance(material, str) else ""
    return material, _norm_colour(getattr(spool, "rgba", None))


def fill_unknown_trays(
    tray_filaments: dict[int, tuple[str, str]],
    start_spool_filaments: dict[int, tuple[str, str]],
) -> dict[int, tuple[str, str]]:
    """Batt's fork, not upstream: a tray that reports no filament takes its start spool's.

    An AMS tray that ran out reports ``tray_type`` and ``tray_color`` as ``""``
    when the print completes, so the split check falls back to the slicer's
    filament, and a slicer colour is often a placeholder: every Zaino file says
    ``#000000`` for Dark Gray ``#515151`` PETG. Zaino P1, 2026-12-08: tray 1 ran
    out at layer 334 of 507 and the backup tray 0 finished it, but the check
    read the backup as another filament and the whole print went to tray 1's
    spool. The inventory spool assigned to that tray when the print started
    names the filament that was really there. Known trays are left as they are.
    """
    filled = dict(tray_filaments)
    for tray, filament in start_spool_filaments.items():
        if not all(filled.get(tray, ("", ""))) and all(filament):
            filled[tray] = filament
    return filled


def _filaments_differ(a: tuple[str, str], b: tuple[str, str]) -> bool:
    """Both known and not the same filament; unknown values (an emptied tray may report nothing) do not count."""
    return all(a) and all(b) and a != b


def _slot_filament(
    slot_id: int,
    mapped_tray: int,
    tray_filaments: dict[int, tuple[str, str]],
    slot_filaments: dict[int, tuple[str, str]],
) -> tuple[str, str]:
    """A slot's filament: its mapped tray's, else the slicer's (a run-out tray may report nothing)."""
    filament = tray_filaments.get(mapped_tray, ("", ""))
    return filament if all(filament) else slot_filaments.get(slot_id, ("", ""))


def single_slot_backup_start(
    tray_changes: list,
    slot_id: int,
    slot_to_tray: list | None,
    tray_filaments: dict[int, tuple[str, str]],
    slot_filaments: dict[int, tuple[str, str]] | None = None,
) -> list:
    """The log of a single-filament print, its mapped tray put first when the log never names it (#3840).

    Upstream's case: the mapped tray was empty at the start, the printer loads
    the AMS backup during the first layer, and the log opens with that tray.

    Batt's fork hits the same shape on an A1 with AMS lite: a print that starts
    on the tray the previous print ended on is never logged (``tray_now`` is
    255 when the print starts, and the tray handler logs a tray only when it
    differs from ``last_loaded_tray``). When that spool runs out, the log holds
    only the backup tray, e.g. ``[(2, 1)]`` for Zaino P4, 2026-12-07, and the
    whole print went to the emptied spool by the mapping. Starting it at
    ``(mapped, 0)`` lets the split give the backup its share.

    Unchanged when the log names the mapped tray, opens at layer 0 (a tray left
    loaded from the previous print), with an external spool on either side, or
    with a tray of another filament.
    """
    mapped = slot_to_tray[slot_id - 1] if slot_to_tray and 0 < slot_id <= len(slot_to_tray) else None
    if (
        not isinstance(mapped, int)
        or isinstance(mapped, bool)
        or mapped < 0
        or mapped in RACK_EXTERNAL_IDS
        or not tray_changes
    ):
        return tray_changes
    try:
        trays = [int(entry[0]) for entry in tray_changes]
        first, layer = int(tray_changes[0][0]), int(tray_changes[0][1])
    except (TypeError, ValueError, IndexError):
        return tray_changes
    if mapped in trays or layer <= 0 or first in RACK_EXTERNAL_IDS:
        return tray_changes
    own = _slot_filament(slot_id, mapped, tray_filaments, slot_filaments or {})
    if _filaments_differ(tray_filaments.get(first, ("", "")), own):
        return tray_changes
    return [(mapped, 0), *tray_changes]
