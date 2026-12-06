"""Manifest canvas validation and native backend readback."""
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, call

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '工作台/源码'))
from core import GateError
from ppt_canvas import apply_manifest_canvas, manifest_canvas_points


class ManifestCanvasTests(unittest.IsolatedAsyncioTestCase):
    def test_supported_range(self):
        self.assertEqual(manifest_canvas_points({'deck': {'canvas': [4032, 72]}}), (4032, 72))
        for value in ([36, 405], [720, 4033], [720, True], [720], [float('nan'), 540]):
            with self.subTest(canvas=value), self.assertRaisesRegex(GateError, 'PPT_CANVAS_SIZE_INVALID'):
                manifest_canvas_points({'deck': {'canvas': value}})

    async def test_matching_preset_is_read_only(self):
        backend = AsyncMock()
        backend.call.return_value = {'width_points': 960, 'height_points': 540}
        await apply_manifest_canvas(backend, (960, 540))
        backend.call.assert_awaited_once_with('ppt_get_slide_size', {})

    async def test_fractional_size_uses_actual_readback(self):
        backend = AsyncMock()
        initial = {'width_points': 960, 'height_points': 540}
        measured = {'width_points': 595.25, 'height_points': 720.12}
        backend.call.side_effect = [initial, {'success': True}, measured]
        await apply_manifest_canvas(backend, (595.309, 720.123456))
        self.assertEqual(backend.call.await_args_list, [
            call('ppt_get_slide_size', {}),
            call('ppt_set_slide_size', {'width': 595.309, 'height': 720.123456}),
            call('ppt_get_slide_size', {}),
        ])

    async def test_ignored_resize_fails_before_content_is_added(self):
        backend = AsyncMock()
        original = {'width_points': 960, 'height_points': 540}
        backend.call.side_effect = [original, {'success': True}, original]
        with self.assertRaisesRegex(GateError, 'PPT_CANVAS_SIZE_MISMATCH'):
            await apply_manifest_canvas(backend, (720, 405))
