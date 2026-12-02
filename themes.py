"""A launcher színpalettái és a dimenziók saját pixelrajzai."""
import re
from PyQt6.QtGui import QColor

# Árnyalat, hangsúly, fény, középtónus, árnyék, égbolt.
THEMES = {
    "forest": (120, "#90d581", "#9be189", "#4e9152", "#2c603a", "#183c28"),
    "nether": (12, "#ffa15d", "#ffba62", "#c74c2e", "#6c232a", "#481c27"),
    "end": (269, "#d5a0ff", "#d9b3ff", "#8c63ae", "#4e395f", "#322545"),
}

SIGILS = {
    "nether": (
        "....ssssssssss....",
        "...ss........ss...",
        "...s..aaaaaa..s...",
        "...s..abbcba..s...",
        "...s..abccba..s...",
        "...s..acbbca..s...",
        "...s..accbba..s...",
        "...s..abccca..s...",
        "..sss.aaaaaa.sss..",
        ".ssssssssssssssss.",
        "...accb..abcca....",
    ),
    "end": (
        ".........c........",
        "........cbc.......",
        ".......cbbbc......",
        "......cbbbaac.....",
        ".......cbaac......",
        "........cac.......",
        ".........c........",
        "....aaaaaaaaa.....",
        "..aaabbbbbbbbaa...",
        "....bsssssssb.....",
        "......sssss.......",
        "........ss........",
    ),
}


def stylesheet(base, theme):
    if theme not in THEMES:
        return base
    hue, accent, *_ = THEMES[theme]

    def tint(match):
        value = match[0]
        if value in ("#ff97a4", "#fff", "#fff4f5"):
            return value
        color = QColor(value)
        _, saturation, light, _ = color.getHsl()
        if light > 163 and saturation > 65:
            return accent
        return QColor.fromHsl(hue, min(175, max(35, saturation)), light).name()

    return re.sub(r"#[\da-fA-F]{6}\b|#[\da-fA-F]{3}\b", tint, base)
