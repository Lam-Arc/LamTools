"""Parse a small safe SVG vocabulary into inert data, never browser markup."""
from __future__ import annotations

import math
import re
from xml.etree import ElementTree as ET

MAX_SVG = 12_000
MAX_NODES = 120
NAMESPACE = "{http://www.w3.org/2000/svg}"
NUM = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
NUMBER = re.compile(NUM)
COLOR = re.compile(r"#[a-fA-F0-9]{3,8}|[A-Za-z]{1,22}")
FONT_NAME = re.compile(r"[\w -]{1,48}")
TEXT_STYLE = {"font-family", "font-size", "font-weight", "font-style", "text-anchor", "dominant-baseline"}
PATH = re.compile(r"[Mm][MmLlHhVvCcSsQqTtAaZzEe\d+.,\s-]*")
POINTS = re.compile(r"[\deE.,+\s-]+")
COMMON = {"fill", "stroke", "stroke-width", "opacity", "fill-opacity", "stroke-opacity", "stroke-linecap", "stroke-linejoin", "fill-rule"}
ATTRS = {
    "g": TEXT_STYLE, "path": {"d"}, "rect": {"x","y","width","height","rx","ry"},
    "circle": {"cx","cy","r"}, "ellipse": {"cx","cy","rx","ry"},
    "line": {"x1","y1","x2","y2"}, "polyline": {"points"}, "polygon": {"points"},
    "text": {"x", "y", *TEXT_STYLE},
}
ENUM = {
    "stroke-linecap": {"butt","round","square"}, "stroke-linejoin": {"miter","round","bevel"},
    "fill-rule": {"nonzero","evenodd"}, "text-anchor": {"start","middle","end"},
    "font-weight": {"normal", "bold", "lighter", "bolder", *(str(n) for n in range(100, 1000, 100))},
    "font-style": {"normal", "italic", "oblique"},
    "dominant-baseline": {"auto", "middle", "central", "hanging", "text-before-edge", "text-after-edge", "alphabetic", "ideographic"},
}


def _number(value: str) -> float:
    if not NUMBER.fullmatch(value):
        raise ValueError("画布坐标和尺寸只支持数字。")
    n = float(value)
    if not math.isfinite(n) or abs(n) > 10_000:
        raise ValueError("画布数字超出逻辑范围。")
    return n


def _attribute(key: str, value: str) -> str:
    v = value.strip()
    if key in {"fill","stroke"}:
        if not COLOR.fullmatch(v): raise ValueError("只支持纯色，不接受 URL、渐变或样式引用。")
    elif key == "font-family":
        names = [name.strip().strip("\"'") for name in v.split(",")]
        if len(names) > 5 or not all(FONT_NAME.fullmatch(name) for name in names):
            raise ValueError("font-family only accepts plain local font names, e.g. Microsoft YaHei, sans-serif.")
        v = ", ".join(names)
    elif key in ENUM:
        if v not in ENUM[key]: raise ValueError(f"不支持的画布属性值：{key}")
    elif key in {"d","points"}:
        if len(v)>3600 or not (PATH if key=="d" else POINTS).fullmatch(v):
            raise ValueError(f"无效的 {key} 图形数据。")
        numbers=NUMBER.findall(v)
        if len(numbers)>800 or (key=="points" and (len(numbers)<4 or len(numbers)%2)):
            raise ValueError(f"无效的 {key} 点数。")
        for num in numbers: _number(num)
    else:
        n=_number(v)
        if key.endswith("opacity") and not 0<=n<=1: raise ValueError("透明度须在 0 到 1。")
        if key in {"width","height","r","rx","ry","stroke-width","font-size"} and n<0:
            raise ValueError("尺寸和线宽不能为负数。")
    return v


def parse_svg(svg: object, *, image_size: tuple[int, int] | None = None) -> list[dict]:
    if not isinstance(svg,str) or not svg.strip() or len(svg)>MAX_SVG or "<!" in svg or "<?" in svg:
        raise ValueError("请提交受控 SVG 绘图，最多 12,000 字符，不接受指令或声明。")
    data=svg.strip()
    if not re.match(r"<svg(?:\s|>)",data):
        data=f"<svg>{data}</svg>"
    try:
        root=ET.fromstring(data)
    except ET.ParseError as error:
        raise ValueError("SVG 语法不完整。") from error
    if root.tag not in {"svg", NAMESPACE + "svg"} or set(root.attrib) - {"viewBox"}:
        raise ValueError("SVG 根仅接受 viewBox，不接受事件、外部资源或样式。")
    width, height = image_size or (1000, 600)
    if any(not isinstance(n, int) or n <= 0 or n > 10_000 for n in (width, height)):
        raise ValueError("画布像素尺寸无效。")
    view_box = root.attrib.get("viewBox")
    if view_box is not None:
        raw_view = re.split(r"[\s,]+", view_box.strip())
        if len(raw_view) != 4 or [_number(value) for value in raw_view] != [0, 0, width, height]:
            raise ValueError(f"请用 viewBox='0 0 {width} {height}'，也可以只传图形片段。")
    if root.text and root.text.strip():
        raise ValueError("画布上的字请用 text 标签。")
    count=0

    def visit(el, depth):
        nonlocal count
        tag=el.tag.removeprefix(NAMESPACE)
        count+=1
        if tag not in ATTRS or depth>6 or count>MAX_NODES:
            raise ValueError("只支持受控图形、路径和字；嵌套或形状数量超限。")
        unsupported = set(el.attrib) - COMMON - ATTRS[tag]
        if unsupported:
            raise ValueError(f"Unsupported {tag} attribute(s): {', '.join(sorted(unsupported))}. Use plain SVG drawing attributes, not style or external resources.")
        if el.tail and el.tail.strip():
            raise ValueError("画布上的字请用 text 标签。")
        result={"tag":tag,"attrs":{k:_attribute(k,v) for k,v in el.attrib.items()}}
        if tag=="text":
            if len(el) or len(el.text or "")>160:
                raise ValueError("每个文字节点最多 160 字，不支持子标签。")
            result["text"]=el.text or ""
        elif tag=="g":
            if el.text and el.text.strip():raise ValueError("画布上的字请用 text 标签。")
            result["children"]=[visit(child,depth+1) for child in el]
        elif len(el) or (el.text and el.text.strip()):
            raise ValueError("图形节点不能包含子标签或文字。")
        return result

    shapes=[visit(child,1) for child in root]
    if not shapes:
        raise ValueError("画布至少需要一个图形或文字。")
    return shapes
