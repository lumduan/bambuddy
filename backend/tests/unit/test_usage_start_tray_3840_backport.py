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
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.app.services.usage_tracker import _track_from_3mf
from backend.app.utils.tray_split import (
    fill_unknown_trays,
    single_slot_backup_start,
    slot_filaments_from_usage,
    spool_filament,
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


# Zaino P1, 2026-12-08 (Batt's fork, not upstream): mapped to tray 1, which ran out at layer
# 334 of 507; the backup tray 0 finished the print. At completion tray 1 reports no filament,
# and every Zaino file gives the slicer colour #000000 for Dark Gray #515151 PETG, so the
# backport read tray 0 as another filament and charged all 661.41 g to tray 1's spool.
P1_TRAYS_AT_END = {0: ("PETG", "515151"), 1: ("", ""), 2: ("PETG", "FFFFFF"), 3: ("PETG", "FFFFFF")}
P1_SLICER = {1: ("PETG", "000000")}


class TestStartSpoolFill:
    def test_p1_as_it_happened_is_not_split(self):
        assert single_slot_backup_start([(0, 334)], 1, [1], P1_TRAYS_AT_END, P1_SLICER) == [(0, 334)]

    def test_p1_with_the_start_spool_is_split(self):
        filled = fill_unknown_trays(P1_TRAYS_AT_END, {1: ("PETG", "515151")})
        assert single_slot_backup_start([(0, 334)], 1, [1], filled, P1_SLICER) == [(1, 0), (0, 334)]

    def test_a_start_spool_of_another_filament_still_blocks(self):
        filled = fill_unknown_trays(P1_TRAYS_AT_END, {1: ("PETG", "FFFFFF")})
        assert single_slot_backup_start([(0, 334)], 1, [1], filled, P1_SLICER) == [(0, 334)]

    def test_known_trays_and_unknown_spools_are_left_alone(self):
        filled = fill_unknown_trays(
            P1_TRAYS_AT_END,
            {0: ("PLA", "FF0000"), 1: ("PETG", ""), 9: ("PETG", "515151")},
        )
        assert filled[0] == ("PETG", "515151")
        assert filled[1] == ("", "")
        assert filled[9] == ("PETG", "515151")
        assert P1_TRAYS_AT_END[1] == ("", "")  # the input is not changed

    def test_spool_filament(self):
        assert spool_filament(SimpleNamespace(material=" petg ", rgba="515151ff")) == ("PETG", "515151")
        assert spool_filament(SimpleNamespace(material=None, rgba=None)) == ("", "")
        assert spool_filament(object()) == ("", "")


def _raw_p1() -> dict:
    """The A1's AMS lite as P1 ended: tray 1 ran out and reports nothing."""
    trays = [("PETG", "515151FF"), ("", ""), ("PETG", "FFFFFFFF"), ("PETG", "FFFFFFFF")]
    return {
        "ams": [
            {
                "id": "0",
                "tray": [{"id": str(i), "tray_type": t, "tray_color": c} for i, (t, c) in enumerate(trays)],
            }
        ]
    }


async def _run_p1(*, spool_assignments, start_rgba="515151FF", split=True):
    spool_mapped = _make_spool(spool_id=3, label_weight=1000)  # tray 1, ran out
    spool_backup = _make_spool(spool_id=6, label_weight=1000)  # tray 0, finished the print
    inventory = {
        3: SimpleNamespace(material="PETG", rgba=start_rgba),
        6: SimpleNamespace(material="PETG", rgba="515151FF"),
    }
    archive = _make_archive(archive_id=16)
    if spool_assignments:  # the snapshot names each tray's spool, so no assignment query
        responses = [archive, None, spool_mapped] + ([spool_backup] if split else [])
    else:
        responses = [archive, None, _make_assignment(spool_id=3, ams_id=0, tray_id=1), spool_mapped]
    db = _mock_db_sequential(responses)
    db.get = AsyncMock(side_effect=lambda model, spool_id: inventory.get(spool_id))

    printer_manager = MagicMock()
    printer_manager.get_model.return_value = "A1"
    printer_manager.get_status.return_value = SimpleNamespace(
        progress=100,
        layer_num=507,
        tray_now=255,
        last_loaded_tray=0,
        total_layers=507,
        tray_change_log=[(0, 334)],
        raw_data=_raw_p1(),
    )
    filament_usage = [{"slot_id": 1, "used_g": 661.41, "type": "PETG", "color": "#000000"}]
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
            archive_id=16,
            status="completed",
            print_name="Zaino P1",
            handled_trays=handled_trays,
            printer_manager=printer_manager,
            db=db,
            ams_mapping=[1],
            spool_assignments=spool_assignments,
        )
    return results, db


START_SPOOLS = {(0, 0): 6, (0, 1): 3, (0, 2): 5, (0, 3): 7}


class TestBuiltInInventoryP1:
    @pytest.mark.asyncio
    async def test_zaino_p1_is_split(self):
        results, db = await _run_p1(spool_assignments=START_SPOOLS)
        by_tray = {r["tray_id"]: r["weight_used"] for r in results}
        # Linear split here (no per-layer data): layers 0-333 to tray 1, 334-507 to tray 0.
        assert set(by_tray) == {1, 0}
        assert by_tray[1] == pytest.approx(661.41 * 334 / 507, abs=0.5)
        assert by_tray[0] == pytest.approx(661.41 * 173 / 507, abs=0.5)
        assert sum(by_tray.values()) == pytest.approx(661.41, abs=0.1)
        # Only the tray that reported nothing was looked up.
        assert [c.args[1] for c in db.get.await_args_list] == [3]

    @pytest.mark.asyncio
    async def test_without_a_start_snapshot_it_is_as_before(self):
        results, db = await _run_p1(spool_assignments=None, split=False)
        assert {r["tray_id"]: r["weight_used"] for r in results} == {1: pytest.approx(661.41, abs=0.1)}
        db.get.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_start_spool_of_another_colour_is_not_split(self):
        results, _ = await _run_p1(spool_assignments=START_SPOOLS, start_rgba="FFFFFFFF", split=False)
        assert {r["tray_id"]: r["weight_used"] for r in results} == {1: pytest.approx(661.41, abs=0.1)}
