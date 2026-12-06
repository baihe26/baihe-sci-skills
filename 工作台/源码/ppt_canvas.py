"""Physical slide size for a newly created manifest-based PowerPoint deck."""
from core import GateError


def manifest_canvas_points(manifest):
    deck = manifest.get('deck') if isinstance(manifest, dict) else None
    canvas = deck.get('canvas') if isinstance(deck, dict) else None
    if (not isinstance(canvas, (list, tuple)) or len(canvas) != 2
            or any(type(v) not in (int, float) or not 72 <= v <= 4032 for v in canvas)):
        raise GateError(f'PPT_CANVAS_SIZE_INVALID: 宽和高应各为 72–4032 pt，收到 {canvas!r}')
    return tuple(canvas)


async def _read_size(backend):
    result = await backend.call('ppt_get_slide_size', {})
    return result['width_points'], result['height_points']


async def apply_manifest_canvas(backend, requested):
    actual = await _read_size(backend)
    if actual != requested:
        width, height = requested
        await backend.call('ppt_set_slide_size', {'width': width, 'height': height})
        actual = await _read_size(backend)
    # PowerPoint quantizes to eighths of a point. This backend reports hundredths.
    if not all(abs(got - wanted) <= 0.07 for got, wanted in zip(actual, requested)):
        raise GateError(f'PPT_CANVAS_SIZE_MISMATCH: 请求 {requested} pt，实际 {actual} pt')
