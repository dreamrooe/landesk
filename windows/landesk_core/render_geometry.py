"""Pure pixel geometry for presenting remote frames on the Windows viewer.

Default mapping is 1:1 (one remote pixel per screen pixel) so text on white
backgrounds stays crisp.  Scaling is only used when the frame does not fit
(or in fullscreen cover mode) and then picks an exact integer nearest-neighbour
factor when possible and LANCZOS otherwise.  BILINEAR is never used.
"""

from __future__ import annotations

from typing import NamedTuple

SCALE_NONE = "none"
SCALE_NEAREST = "nearest"
SCALE_LANCZOS = "lanczos"


class RenderGeometry(NamedTuple):
    dw: int
    dh: int
    ox: int
    oy: int
    scale_mode: str


def _integer_factor(iw: int, ih: int, dw: int, dh: int) -> bool:
    if dw <= 0 or dh <= 0 or dw == iw or dh == ih:
        return False
    if dw >= iw and dh >= ih:
        kx = dw / float(iw)
        ky = dh / float(ih)
        return kx == ky and kx == int(kx)
    if dw <= iw and dh <= ih:
        kx = iw / float(dw)
        ky = ih / float(dh)
        return kx == ky and kx == int(kx)
    return False


def compute_render_geometry(iw: int, ih: int, cw: int, ch: int, fullscreen: bool = False) -> RenderGeometry:
    iw = max(1, int(iw))
    ih = max(1, int(ih))
    cw = max(1, int(cw))
    ch = max(1, int(ch))
    if fullscreen:
        scale = max(cw / float(iw), ch / float(ih))
        dw = max(1, int(round(iw * scale)))
        dh = max(1, int(round(ih * scale)))
        ox = (cw - dw) // 2
        oy = (ch - dh) // 2
        if (dw, dh) == (iw, ih):
            mode = SCALE_NONE
        elif _integer_factor(iw, ih, dw, dh):
            mode = SCALE_NEAREST
        else:
            mode = SCALE_LANCZOS
        return RenderGeometry(dw, dh, ox, oy, mode)
    if iw <= cw and ih <= ch:
        return RenderGeometry(iw, ih, (cw - iw) // 2, (ch - ih) // 2, SCALE_NONE)
    scale = min(cw / float(iw), ch / float(ih))
    dw = max(1, int(round(iw * scale)))
    dh = max(1, int(round(ih * scale)))
    ox = (cw - dw) // 2
    oy = (ch - dh) // 2
    mode = SCALE_NEAREST if _integer_factor(iw, ih, dw, dh) else SCALE_LANCZOS
    return RenderGeometry(dw, dh, ox, oy, mode)
