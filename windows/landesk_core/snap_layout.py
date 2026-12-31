"""Pure geometry helpers for Windows-style drag snapping (Aero Snap).

The functions in this module never touch Tk or Win32 so they can be unit
tested on any platform.  Coordinates are physical screen pixels and every
rect is ``(x, y, width, height)``.
"""

from __future__ import annotations

from typing import Iterable, Optional, Sequence

SNAP_EDGE_PX = 8

ZONE_LEFT = "left"
ZONE_RIGHT = "right"
ZONE_MAXIMIZE = "maximize"
ZONE_TOP_LEFT = "top-left"
ZONE_TOP_RIGHT = "top-right"
ZONE_BOTTOM_LEFT = "bottom-left"
ZONE_BOTTOM_RIGHT = "bottom-right"

QUARTER_ZONES = (ZONE_TOP_LEFT, ZONE_TOP_RIGHT, ZONE_BOTTOM_LEFT, ZONE_BOTTOM_RIGHT)
HALF_ZONES = (ZONE_LEFT, ZONE_RIGHT)
ALL_ZONES = (ZONE_LEFT, ZONE_RIGHT, ZONE_MAXIMIZE) + QUARTER_ZONES
MAIN_WINDOW_ZONES = (ZONE_LEFT, ZONE_RIGHT, ZONE_MAXIMIZE)


def _rect_values(rect: Sequence[int]) -> tuple[int, int, int, int]:
    if len(rect) != 4:
        raise ValueError("rect must be (x, y, width, height)")
    return int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])


def snap_zone_at(
    x: float,
    y: float,
    work_rect: Sequence[int],
    edge: int = SNAP_EDGE_PX,
    allowed: Optional[Iterable[str]] = None,
) -> Optional[str]:
    """Return the snap zone for a cursor position or ``None``.

    ``work_rect`` is the monitor work area (``rcWork``) that contains the
    cursor, so multi-monitor setups with different resolutions, origins and
    taskbar positions are handled by the caller passing the right rect.
    """
    wx, wy, ww, wh = _rect_values(work_rect)
    if ww <= 0 or wh <= 0:
        return None
    edge = max(0, int(edge))
    cx = float(x)
    cy = float(y)
    near_left = cx - wx <= edge
    near_right = (wx + ww) - cx <= edge
    near_top = cy - wy <= edge
    near_bottom = (wy + wh) - cy <= edge
    if near_top and near_left:
        zone = ZONE_TOP_LEFT
    elif near_top and near_right:
        zone = ZONE_TOP_RIGHT
    elif near_bottom and near_left:
        zone = ZONE_BOTTOM_LEFT
    elif near_bottom and near_right:
        zone = ZONE_BOTTOM_RIGHT
    elif near_left:
        zone = ZONE_LEFT
    elif near_right:
        zone = ZONE_RIGHT
    elif near_top:
        zone = ZONE_MAXIMIZE
    else:
        zone = None
    if zone is not None and allowed is not None:
        if zone not in set(allowed):
            return None
    return zone


def zone_rect(zone: str, work_rect: Sequence[int]) -> tuple[int, int, int, int]:
    """Return the target rect for ``zone`` inside ``work_rect``."""
    wx, wy, ww, wh = _rect_values(work_rect)
    half_w = max(1, ww // 2)
    rest_w = max(1, ww - half_w)
    half_h = max(1, wh // 2)
    rest_h = max(1, wh - half_h)
    if zone == ZONE_LEFT:
        return (wx, wy, half_w, wh)
    if zone == ZONE_RIGHT:
        return (wx + half_w, wy, rest_w, wh)
    if zone == ZONE_MAXIMIZE:
        return (wx, wy, ww, wh)
    if zone == ZONE_TOP_LEFT:
        return (wx, wy, half_w, half_h)
    if zone == ZONE_TOP_RIGHT:
        return (wx + half_w, wy, rest_w, half_h)
    if zone == ZONE_BOTTOM_LEFT:
        return (wx, wy + half_h, half_w, rest_h)
    if zone == ZONE_BOTTOM_RIGHT:
        return (wx + half_w, wy + half_h, rest_w, rest_h)
    raise ValueError(f"unknown snap zone: {zone!r}")


def is_snapped(zone: Optional[str]) -> bool:
    return bool(zone) and zone in ALL_ZONES


def is_maximized_zone(zone: Optional[str]) -> bool:
    return zone == ZONE_MAXIMIZE


def restore_drag_rect(
    normal_rect: Sequence[int],
    cursor_x: float,
    cursor_y: float,
    grab_ratio_x: float,
    grab_offset_y: float,
) -> tuple[int, int, int, int]:
    """Compute the restored window rect when dragging a snapped window.

    ``grab_ratio_x`` is the horizontal position of the cursor within the
    snapped window (0..1) at the moment the drag starts; the restored window
    keeps the cursor at the same relative position on its title bar.
    ``grab_offset_y`` is the distance from the window top to the cursor.
    """
    nx, ny, nw, nh = _rect_values(normal_rect)
    ratio = max(0.0, min(1.0, float(grab_ratio_x)))
    width = max(1, nw)
    height = max(1, nh)
    x = int(round(float(cursor_x) - width * ratio))
    y = int(round(float(cursor_y) - float(grab_offset_y)))
    return (x, y, width, height)
