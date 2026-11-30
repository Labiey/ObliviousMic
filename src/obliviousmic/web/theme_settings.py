"""Declarative theme controls and bounded CSS variable values."""

import json
import math
import re

from obliviousmic.sdk.manifest import validate

LABEL = {
    "oneOf": [
        {"type": "string", "maxLength": 300},
        {
            "type": "object",
            "maxProperties": 16,
            "additionalProperties": {"type": "string", "maxLength": 300},
        },
    ]
}
FIELD = {
    "type": "object",
    "additionalProperties": False,
    "required": ["id", "label", "type", "variable", "default"],
    "properties": {
        "id": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,47}$"},
        "label": LABEL,
        "description": LABEL,
        "type": {"enum": ["color", "number", "select", "toggle", "image", "text"]},
        "variable": {"type": "string", "pattern": "^--om-[a-z][a-z0-9-]{0,63}$"},
        "default": {},
        "minimum": {"type": "number", "minimum": -10000, "maximum": 10000},
        "maximum": {"type": "number", "minimum": -10000, "maximum": 10000},
        "step": {"type": "number", "exclusiveMinimum": 0, "maximum": 1000},
        "unit": {"enum": ["", "px", "rem", "%", "ms"]},
        "options": {
            "type": "array",
            "minItems": 1,
            "maxItems": 32,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["value", "label"],
                "properties": {"value": {"type": "string", "maxLength": 100}, "label": LABEL},
            },
        },
    },
}
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["groups"],
    "properties": {
        "groups": {
            "type": "array",
            "maxItems": 12,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "label", "fields"],
                "properties": {
                    "id": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,47}$"},
                    "label": LABEL,
                    "fields": {"type": "array", "maxItems": 24, "items": FIELD},
                },
            },
        }
    },
}


def label(zh, en, ja):
    return {"zh-CN": zh, "en": en, "ja": ja}


def common_groups():
    def field(key, title, kind, variable=None, **extra):
        return {
            "id": key,
            "label": title,
            "type": kind,
            "variable": variable or "--om-" + key.replace("_", "-"),
            "default": None,
            **extra,
        }

    return [
        {
            "id": "colors",
            "label": label("颜色", "Colors", "色"),
            "fields": [
                field("accent", label("强调色", "Accent", "アクセント"), "color"),
                field("background", label("页面背景", "Page background", "ページ背景"), "color"),
                field("foreground", label("正文颜色", "Text color", "文字色"), "color"),
                field(
                    "sidebar", label("侧栏背景", "Sidebar background", "サイドバー背景"), "color"
                ),
                field("panel", label("卡片背景", "Panel background", "パネル背景"), "color"),
                field("border", label("边框颜色", "Border color", "枠線の色"), "color"),
            ],
        },
        {
            "id": "layout",
            "label": label("布局与排版", "Layout and typography", "レイアウトと書体"),
            "fields": [
                field(
                    "sidebar_width",
                    label("侧栏宽度", "Sidebar width", "サイドバー幅"),
                    "number",
                    minimum=190,
                    maximum=320,
                    step=1,
                    unit="px",
                ),
                field(
                    "content_width",
                    label("内容最大宽度", "Maximum content width", "コンテンツ最大幅"),
                    "number",
                    minimum=1000,
                    maximum=2600,
                    step=10,
                    unit="px",
                ),
                field(
                    "font_size",
                    label("基础字号", "Base font size", "基本文字サイズ"),
                    "number",
                    minimum=12,
                    maximum=20,
                    step=1,
                    unit="px",
                ),
                field(
                    "font_family",
                    label("字体", "Font family", "フォント"),
                    "select",
                    options=[
                        {"value": v, "label": n}
                        for v, n in [
                            ("system-ui", label("系统字体", "System", "システム")),
                            ("sans-serif", "Sans serif"),
                            ("serif", "Serif"),
                            ("monospace", "Monospace"),
                        ]
                    ],
                ),
                field(
                    "radius",
                    label("界面圆角", "Corner radius", "角丸"),
                    "number",
                    minimum=0,
                    maximum=24,
                    step=1,
                    unit="px",
                ),
                field(
                    "card_columns",
                    label("桌面卡片列数", "Desktop card columns", "デスクトップの列数"),
                    "select",
                    options=[{"value": str(i), "label": str(i)} for i in (1, 2, 3, 4)],
                ),
                field(
                    "control_height",
                    label("控件最小高度", "Minimum control height", "操作部の最小高さ"),
                    "number",
                    minimum=32,
                    maximum=56,
                    step=1,
                    unit="px",
                ),
                field(
                    "motion_duration",
                    label("交互动画时长", "Transition duration", "アニメーション時間"),
                    "number",
                    minimum=0,
                    maximum=500,
                    step=10,
                    unit="ms",
                ),
            ],
        },
        {
            "id": "backgrounds",
            "label": label("背景图片", "Background image", "背景画像"),
            "fields": [
                field(
                    "background_image",
                    label("主题包内图片", "Packaged image", "テーマ内の画像"),
                    "image",
                ),
            ],
        },
    ]


def value_css(field, value, assets, base):
    if value is None:
        return None  # Inherit the theme package's original value.
    kind = field["type"]
    if kind == "number":
        if (
            type(value) not in (int, float)
            or not field.get("minimum", -10000) <= value <= field.get("maximum", 10000)
            or not math.isfinite(value)
        ):
            raise ValueError("theme_setting_invalid")
        return str(value) + field.get("unit", "")
    if kind == "toggle" and type(value) is bool:
        return "1" if value else "0"
    if (
        kind == "color"
        and isinstance(value, str)
        and re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", value)
    ):
        return value
    if kind == "select" and value in [o["value"] for o in field.get("options", [])]:
        return value
    if kind == "image" and isinstance(value, str) and value in assets:
        return f'url("{base}/{value}")'
    if (
        kind == "text"
        and isinstance(value, str)
        and len(value) <= 120
        and all(ord(c) >= 32 for c in value)
    ):
        return json.dumps(value, ensure_ascii=False)
    raise ValueError("theme_setting_invalid")


def validate_groups(groups, assets, base):
    validate({"groups": groups}, SCHEMA, "theme settings")
    ids, variables, group_ids = set(), set(), set()
    for group in groups:
        if group["id"] in group_ids:
            raise ValueError("duplicate theme settings group")
        group_ids.add(group["id"])
        for f in group["fields"]:
            if f["id"] in ids or f["variable"] in variables:
                raise ValueError("duplicate theme setting")
            ids.add(f["id"])
            variables.add(f["variable"])
            if f.get("minimum", -10000) > f.get("maximum", 10000):
                raise ValueError("invalid theme setting range")
            if f["type"] == "select":
                options = [o["value"] for o in f.get("options", [])]
                if (
                    not options
                    or len(set(options)) != len(options)
                    or any(not re.fullmatch(r"[a-zA-Z0-9#.,% ()_+-]{1,100}", v) for v in options)
                ):
                    raise ValueError("invalid theme setting options")
            value_css(f, f["default"], assets, base)


def settings_css(groups, values, assets, base):
    fields = {f["id"]: f for group in groups for f in group["fields"]}
    if not isinstance(values, dict) or set(values) - fields.keys():
        raise ValueError("theme_setting_invalid")
    declarations = []
    for key, field in fields.items():
        css = value_css(field, values.get(key, field["default"]), assets, base)
        if css is not None:
            declarations.append(f"{field['variable']}:{css};")
    return ":root{" + "".join(declarations) + "}"
