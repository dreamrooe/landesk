"""Generate Android shape/selector drawables for LanDesk."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "android" / "app" / "src" / "main" / "res"
DRAWABLE = RES / "drawable"
COLOR = RES / "color"
DRAWABLE.mkdir(parents=True, exist_ok=True)
COLOR.mkdir(parents=True, exist_ok=True)

HEADER = '<?xml version="1.0" encoding="utf-8"?>\n'


def shape(solid=None, radius="12dp", stroke_color=None, stroke_width="1dp", gradient=None):
    parts = ['<shape xmlns:android="http://schemas.android.com/apk/res/android" android:shape="rectangle">']
    if gradient:
        start, end, angle = gradient
        parts.append(f'    <gradient android:startColor="{start}" android:endColor="{end}" android:angle="{angle}" android:type="linear" />')
    elif solid:
        parts.append(f'    <solid android:color="{solid}" />')
    if radius:
        parts.append(f'    <corners android:radius="{radius}" />')
    if stroke_color:
        parts.append(f'    <stroke android:width="{stroke_width}" android:color="{stroke_color}" />')
    parts.append("</shape>\n")
    return "\n".join(parts)


def state_attr(state):
    if not state:
        return ""
    if "=" in state:
        key, value = state.split("=", 1)
        return f' android:state_{key}="{value}"'
    return f' android:state_{state}="true"'


def selector(items):
    parts = ['<selector xmlns:android="http://schemas.android.com/apk/res/android">']
    for state, body in items:
        attr = state_attr(state)
        parts.append(f'    <item{attr}>')
        parts.append("        " + body.strip().replace("\n", "\n        "))
        parts.append("    </item>")
    parts.append("</selector>\n")
    return "\n".join(parts)


def color_selector(items):
    parts = ['<selector xmlns:android="http://schemas.android.com/apk/res/android">']
    for state, color in items:
        attr = state_attr(state)
        parts.append(f'    <item{attr} android:color="{color}" />')
    parts.append("</selector>\n")
    return "\n".join(parts)


def write(path, content):
    path.write_text(HEADER + content, encoding="utf-8")


# Backgrounds
write(DRAWABLE / "bg_screen.xml", shape(gradient=("#0E2238", "#070D18", "270"), radius=None))
write(DRAWABLE / "bg_card.xml", shape(solid="@color/card", radius="16dp", stroke_color="@color/border"))
write(DRAWABLE / "bg_dialog.xml", shape(solid="@color/card", radius="18dp", stroke_color="@color/border"))
write(DRAWABLE / "bg_toolbar.xml", shape(solid="#D90B1220", radius=None))
write(DRAWABLE / "bg_hint.xml", shape(solid="#CC0B1220", radius="20dp", stroke_color="@color/border_light"))
write(DRAWABLE / "bg_badge_green.xml", shape(solid="@color/green", radius="999dp"))
write(DRAWABLE / "bg_badge_blue.xml", shape(solid="@color/blue", radius="999dp"))
write(DRAWABLE / "bg_badge_amber.xml", shape(solid="@color/amber", radius="999dp"))
write(DRAWABLE / "bg_badge_muted.xml", shape(solid="#1B2B42", radius="999dp"))

write(
    DRAWABLE / "bg_input.xml",
    selector(
        [
            ("focused", shape(solid="@color/field", radius="10dp", stroke_color="@color/accent", stroke_width="2dp")),
            (None, shape(solid="@color/field", radius="10dp", stroke_color="@color/border", stroke_width="1dp")),
        ]
    ),
)

write(
    DRAWABLE / "bg_button_primary.xml",
    selector(
        [
            ("enabled=false", shape(solid="#1A2638", radius="12dp")),
            ("pressed", shape(solid="@color/accent_dark", radius="12dp")),
            ("focused", shape(solid="@color/accent_hover", radius="12dp", stroke_color="#E0F2FE", stroke_width="2dp")),
            (None, shape(solid="@color/accent", radius="12dp")),
        ]
    ),
)

write(
    DRAWABLE / "bg_button_secondary.xml",
    selector(
        [
            ("enabled=false", shape(solid="#141F30", radius="12dp", stroke_color="@color/border")),
            ("pressed", shape(solid="#223552", radius="12dp", stroke_color="@color/border_light")),
            ("focused", shape(solid="#1E3A5A", radius="12dp", stroke_color="@color/accent", stroke_width="2dp")),
            (None, shape(solid="@color/card_alt", radius="12dp", stroke_color="@color/border")),
        ]
    ),
)

write(
    DRAWABLE / "bg_button_danger.xml",
    selector(
        [
            ("enabled=false", shape(solid="#3A1D24", radius="12dp")),
            ("pressed", shape(solid="#DC2626", radius="12dp")),
            ("focused", shape(solid="#F87171", radius="12dp", stroke_color="#FEE2E2", stroke_width="2dp")),
            (None, shape(solid="@color/red", radius="12dp")),
        ]
    ),
)

write(
    DRAWABLE / "bg_button_ghost.xml",
    selector(
        [
            ("enabled=false", shape(solid="#101A2A", radius="12dp", stroke_color="@color/border")),
            ("pressed", shape(solid="#223552", radius="12dp")),
            ("focused", shape(solid="#1E3A5A", radius="12dp", stroke_color="@color/accent", stroke_width="2dp")),
            (None, shape(solid="@color/card", radius="12dp", stroke_color="@color/border")),
        ]
    ),
)

write(
    DRAWABLE / "bg_tool_button.xml",
    selector(
        [
            ("enabled=false", shape(solid="#101A2A", radius="10dp", stroke_color="#1B2B42")),
            ("pressed", shape(solid="#223552", radius="10dp", stroke_color="@color/border_light")),
            ("focused", shape(solid="#1E3A5A", radius="10dp", stroke_color="@color/accent", stroke_width="2dp")),
            (None, shape(solid="@color/card_alt", radius="10dp", stroke_color="@color/border")),
        ]
    ),
)

write(
    DRAWABLE / "bg_host_item.xml",
    selector(
        [
            ("pressed", shape(solid="#1B2E47", radius="12dp", stroke_color="@color/border_light")),
            ("focused", shape(solid="#1E3A5A", radius="12dp", stroke_color="@color/accent", stroke_width="2dp")),
            (None, shape(solid="#0F1B2D", radius="12dp", stroke_color="@color/border")),
        ]
    ),
)

# Text color selectors
write(COLOR / "btn_primary_text.xml", color_selector([("enabled=false", "#64748B"), (None, "#06121F")]))
write(COLOR / "btn_secondary_text.xml", color_selector([("enabled=false", "#64748B"), (None, "@color/text")]))
write(COLOR / "btn_danger_text.xml", color_selector([("enabled=false", "#7A5A60"), (None, "@color/white")]))
write(COLOR / "btn_ghost_text.xml", color_selector([("enabled=false", "#64748B"), (None, "@color/text")]))
write(COLOR / "btn_tool_text.xml", color_selector([("enabled=false", "#64748B"), (None, "@color/text")]))

print("drawables written to", DRAWABLE)
