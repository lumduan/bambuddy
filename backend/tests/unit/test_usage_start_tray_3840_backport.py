"""Backport of upstream #3840 onto 1.3.2 (Batt's fork): a runout whose start tray was never logged.

Zaino P4 on Batt's A1 + AMS lite, 2026-12-07: the job was mapped to tray 3 (slot 4), the
same tray the previous print ended on. ``tray_now`` was 255 when the print began, and the tray
handler logs a tray only when it differs from ``last_loaded_tray``, so tray 3 was never logged.
Tray 3 ran out at layer 1 and the AMS backup, tray 2 (the same white PETG), finished the print.
The log held only ``[(2, 1)]``; the split needs two entries, so the mapping charged all
174.05 g to tray 3's spool and none to tray 2's. Putting the mapped tray first gives the
backup its share.

The single-slot cases are upstream's (f815936d3, backend/tests/unit/test_backup_from_the_start_3840.py);
the inventory cases replay P4.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from backend.app.services.usage_tracker import _track_from_3mf
from backend.app.utils.tray_split import (
    single_slot_backup_start,
    slot_filaments_from_usage,
)
from backend.tests.unit.test_usage_tracker import (
    _make_archive,
    _make_assignment,
    _make_spool,
    _mock_db_sequential,
)

FIL = {0: ("PLA", "000000"), 1: ("PLA", "000000"), 2: ("PLA-S", "FFFFFF")}


class TestSingleSlotStart:
    def test_the_mapped_tray_goes_first(self):
        assert single_slot_backup_start([(1, 1)], 1, [0], FIL) == [(0, 0), (1, 1)]
        assert single_slot_backup_start([[1, 1], [4, 50]], 1, [0], {}) == [
            (0, 0),
            [1, 1],
            [4, 50],
        ]

    def test_zaino_p4(self):
        """Mapped to tray 3, ran out in layer 1, backup tray 2 of the same white PETG."""
        fil = {2: ("PETG", "FFFFFF"), 3: ("PETG", "FFFFFF")}
        assert single_slot_backup_start([(2, 1)], 1, [3], fil) == [(3, 0), (2, 1)]

    def test_a_runout_later_in_the_print(self):
        """Tonight's likely case: gray mapped to tray 1, backup tray 0 from layer 120."""
        fil = {0: ("PETG", "515151"), 1: ("PETG", "515151")}
        assert single_slot_backup_start([(0, 120)], 1, [1], fil) == [(1, 0), (0, 120)]

    def test_the_slicers_filament_stands_in_for_an_emptied_tray(self):
        fil = {**FIL, 0: ("", "")}
        assert single_slot_backup_start([(1, 1)], 1, [0], fil, {1: ("PLA", "000000")}) == [
            (0, 0),
            (1, 1),
        ]
        assert single_slot_backup_start([(1, 1)], 1, [0], fil, {1: ("PLA", "FFFFFF")}) == [(1, 1)]

    @pytest.mark.parametrize(
        ("log", "slot_id", "mapping", "fil"),
        [
            ([(0, 0), (1, 40)], 1, [0], FIL),  # the log names the mapped tray
            ([(1, 1), (0, 5)], 1, [0], FIL),  # ... later
            ([(1, 0)], 1, [0], FIL),  # left loaded from the previous print
            ([(254, 1)], 1, [0], FIL),  # an external spool
            ([(1, 1)], 1, [0], {**FIL, 1: ("PETG", "000000")}),  # another filament
            ([(1, 1)], 1, None, FIL),  # no mapping
            ([(1, 1)], 2, [0], FIL),  # no tray for the slot
            ([(1, 1)], 1, [-1], FIL),  # the external spool by the mapping
            ([(0, 1)], 1, [254, 2], FIL),  # ... as 254
            ([], 1, [0], FIL),
            ([("x", 1)], 1, [0], FIL),
        ],
    )
    def test_unchanged(self, log, slot_id, mapping, fil):
        assert single_slot_backup_start(log, slot_id, mapping, fil) == log


class TestSlotFilaments:
    def test_normalised(self):
        usage = [
            {"slot_id": 1, "type": " pla ", "color": "#000000ff"},
            {"slot_id": "2"},
            "junk",
            {"slot_id": 3},
        ]
        assert slot_filaments_from_usage(usage) == {1: ("PLA", "000000"), 3: ("", "")}


def _raw(tray3=("PETG", "FFFFFFFF")) -> dict:
    """The A1's AMS lite as P4 ended: gray in trays 0-1, white in 2-3."""
    colours = [("PETG", "515151FF"), ("PETG", "515151FF"), ("PETG", "FFFFFFFF"), tray3]
    return {
        "ams": [
            {
                "id": "0",
                "tray": [{"id": str(i), "tray_type": t, "tray_color": c} for i, (t, c) in enumerate(colours)],
            }
        ]
    }


async def _run_p4(*, ams_mapping, usage_colour="#FFFFFF", raw=None, with_backup=True):
    spool_mapped = _make_spool(spool_id=2, label_weight=1000)  # tray 3, ran out
    spool_backup = _make_spool(spool_id=5, label_weight=1000)  # tray 2, finished the print
    assign_mapped = _make_assignment(spool_id=2, ams_id=0, tray_id=3)
    assign_backup = _make_assignment(spool_id=5, ams_id=0, tray_id=2)
    archive = _make_archive(archive_id=13)
    responses = [archive, None, assign_mapped, spool_mapped]
    if with_backup:
        responses += [assign_backup, spool_backup]
    db = _mock_db_sequential(responses)

    printer_manager = MagicMock()
    printer_manager.get_model.return_value = "A1"
    printer_manager.get_status.return_value = SimpleNamespace(
        progress=100,
        layer_num=142,
        tray_now=255,
        last_loaded_tray=2,
        total_layers=142,
        tray_change_log=[(2, 1)],
        raw_data=raw if raw is not None else _raw(),
    )
    filament_usage = [{"slot_id": 1, "used_g": 174.05, "type": "PETG", "color": usage_colour}]
    handled_trays: set[tuple[int, int]] = set()

    with (
        patch("backend.app.core.config.settings") as mock_settings,
        patch(
            "backend.app.utils.threemf_tools.extract_filament_usage_from_3mf",
            return_value=filament_usage,
        ),
        patch(
            "backend.app.utils.threemf_tools.extract_layer_filament_usage_from_3mf",
            return_value=None,
        ),
    ):
        mock_settings.base_dir = MagicMock()
        mock_path = MagicMock()
        mock_path.exists.return_value = True
        mock_settings.base_dir.__truediv__ = MagicMock(return_value=mock_path)
        results = await _track_from_3mf(
            printer_id=1,
            archive_id=13,
            status="completed",
            print_name="Zaino P4",
            handled_trays=handled_trays,
            printer_manager=printer_manager,
            db=db,
            ams_mapping=ams_mapping,
        )
    return results, handled_trays


class TestBuiltInInventory:
    @pytest.mark.asyncio
    async def test_zaino_p4_goes_to_the_backup(self):
        results, handled = await _run_p4(ams_mapping=[3])
        by_tray = {r["tray_id"]: r["weight_used"] for r in results}
        # Linear split (no per-layer data here): layer 0 of 142 to tray 3, the rest to tray 2.
        assert set(by_tray) == {3, 2}
        assert by_tray[3] == pytest.approx(174.05 / 142, abs=0.1)
        assert by_tray[2] == pytest.approx(174.05 - 174.05 / 142, abs=0.1)
        assert sum(by_tray.values()) == pytest.approx(174.05, abs=0.1)
        assert (0, 2) in handled and (0, 3) in handled

    @pytest.mark.asyncio
    async def test_a_backup_of_another_filament_is_not_moved(self):
        """An emptied tray reports nothing; the slicer's colour differs from the backup's."""
        results, _ = await _run_p4(
            ams_mapping=[3],
            usage_colour="#FF0000",
            raw=_raw(tray3=("", "")),
            with_backup=False,
        )
        assert {r["tray_id"]: r["weight_used"] for r in results} == {3: pytest.approx(174.05, abs=0.1)}

    @pytest.mark.asyncio
    async def test_without_a_start_mapping_the_log_stays(self):
        """No mapping from the print command or the queue: as before the backport."""
        results, _ = await _run_p4(ams_mapping=None, with_backup=False)
        assert sum(r["weight_used"] for r in results) == pytest.approx(174.05, abs=0.1)
        assert len(results) == 1
