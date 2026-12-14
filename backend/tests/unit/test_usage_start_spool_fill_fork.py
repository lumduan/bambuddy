"""Batt's fork, not upstream: an emptied tray takes its start spool's filament (b9368981e).

Replayed on v1.4.0 (2026-12-14). Upstream's #3840 code still reads a tray that ran out as
"no filament", falls back to the slicer's colour and, with a placeholder colour (#000000 in
every Zaino file), refuses to split a runout between the emptied tray and its AMS backup.
The tests below replay Zaino P1 (2026-12-08) through ``_track_from_3mf``.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.app.services.usage_tracker import _track_from_3mf
from backend.app.utils.tray_split import (
    fill_unknown_trays,
    single_slot_backup_start,
    spool_filament,
)
from backend.tests.unit.test_usage_tracker import (
    _make_archive,
    _make_assignment,
    _make_spool,
    _mock_db_sequential,
)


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
