"""Render source-backed mind maps with a centered, measured tree layout."""

from dataclasses import dataclass
from io import BytesIO
import os
from pathlib import Path
import re

from PIL import Image, ImageDraw, ImageFont


class MissingMindMapFont(ValueError):
    pass


def _font_path():
    configured = os.environ.get("NLP_AGENT_MIND_MAP_FONT", "").strip()
    candidates = [
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc",
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/System/Library/Fonts/PingFang.ttc"),
    ]
    if configured:
        candidates.insert(0, Path(configured))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise MissingMindMapFont("导图渲染缺少中文字体。")


def _wrap(text, font, width):
    lines = []
    for paragraph in text.splitlines():
        pieces = []
        for piece in re.findall(r"\s*\[\d+(?:,\d+)*\]|.", paragraph):
            if pieces and (piece in "，。！？、；：）】》」』…,.!?;:)]" or piece.lstrip().startswith("[")):
                pieces[-1] += piece
            else:
                pieces.append(piece)
        line = ""
        for piece in pieces:
            if line and font.getlength(line + piece) > width:
                lines.append(line.rstrip())
                line = piece.lstrip()
            else:
                line += piece
        if line:
            lines.append(line.rstrip())
    return lines


_COLORS = ("#f6c7db", "#c5e8be", "#ffd8c4", "#b6d8fa", "#aee8e7", "#e1c9fb", "#ffe5a8", "#b9e2cd")
_MARGIN = 76
_BRANCH_GAP = 70
_CHILD_GAP = 22


@dataclass(frozen=True)
class _Node:
    lines: list[str]
    font: ImageFont.FreeTypeFont
    width: int
    height: int
    line_height: int
    padding: int
    span: int
    color: str
    capsule: bool
    children: tuple = ()


def _span(nodes, gap):
    return sum(node.span for node in nodes) + gap * max(0, len(nodes) - 1)


def _node(text, font, width, color, *, capsule=False, children=()):
    padding = 22 if capsule else 7
    lines = _wrap(text, font, width - 2 * padding)
    line_height = sum(font.getmetrics()) + 4
    height = line_height * len(lines) + 2 * padding
    text_width = max((font.getbbox(line)[2] for line in lines), default=0)
    return _Node(lines, font, text_width + 2 * padding, height, line_height, padding,
                 max(height, _span(children, _CHILD_GAP)), color, capsule, children)


def _branch_tree(branch, color, branch_font, group_font, point_font, leaf_width):
    def point_node(point, width):
        citations = ",".join(str(i) for i in point.sources)
        return _node(f"{point.text}  [{citations}]", point_font, width, color)

    children = tuple(point_node(point, leaf_width + 210) for point in branch.points)
    children += tuple(
        _node(group.label, group_font, 210, color,
              children=tuple(point_node(point, leaf_width) for point in group.points))
        for group in branch.groups
    )
    return _node(branch.label, branch_font, 255, color, capsule=True, children=children)


def _divide(branches):
    if len(branches) < 2:
        return [], branches
    # Contiguous slices keep the original reading order, top to bottom on each side.
    split = min(range(1, len(branches)), key=lambda i: abs(
        _span(branches[:i], _BRANCH_GAP) - _span(branches[i:], _BRANCH_GAP)
    ))
    return branches[:split], branches[split:]


def _curve(draw, start, end, color, width):
    x1, y1 = start
    x2, y2 = end
    midpoint = (x1 + x2) / 2
    points = []
    for step in range(25):
        t = step / 24
        u = 1 - t
        points.append((round(u**3 * x1 + 3 * u * t * midpoint + t**3 * x2),
                       round((u**3 + 3 * u**2 * t) * y1 + (3 * u * t**2 + t**3) * y2)))
    draw.line(points, fill=color, width=width)


def _paint_label(draw, node, left, top):
    right, bottom = left + node.width, top + node.height
    if node.capsule:
        draw.rounded_rectangle((left, top, right, bottom), radius=min(42, node.height // 2), fill=node.color)
    else:
        draw.line((left, bottom, right, bottom), fill=node.color, width=2)
    for i, line in enumerate(node.lines):
        x = (left + right) // 2 if node.capsule else left + node.padding
        draw.text((x, top + node.padding + i * node.line_height), line, font=node.font,
                  anchor="mt" if node.capsule else "lt", fill="#20222c" if node.capsule else "#f0eff5")


def _paint_tree(draw, node, parent, x, top, side):
    label_top = top + (node.span - node.height) // 2
    left = x if side > 0 else x - node.width
    y = label_top + (node.height // 2 if node.capsule else node.height)
    _curve(draw, parent, (x, y), node.color, 4 if node.capsule else 2)
    _paint_label(draw, node, left, label_top)
    outer = x + side * node.width
    child_top = top + (node.span - _span(node.children, _CHILD_GAP)) // 2
    for child in node.children:
        _paint_tree(draw, child, (outer, y), outer + side * 64, child_top, side)
        child_top += child.span + _CHILD_GAP


def render_mind_map(title, branches, source_labels):
    path = str(_font_path())
    title_font, branch_font, group_font, point_font, source_font = [
        ImageFont.truetype(path, size) for size in (50, 37, 31, 27, 25)
    ]
    root = _node(title, title_font, 390, "#ddd2fa", capsule=True)
    for width in (2560, 3520, 4160):
        branch_offset = root.width // 2 + 120
        leaf_width = width // 2 - _MARGIN - branch_offset - 255 - 210 - 2 * 64 - 8
        nodes = [
            _branch_tree(branch, _COLORS[index % len(_COLORS)], branch_font, group_font, point_font, leaf_width)
            for index, branch in enumerate(branches)
        ]
        sides = _divide(nodes)
        body = max(740, root.span, *(_span(side, _BRANCH_GAP) for side in sides))
        source_lines = _wrap("\n".join(f"[{i}] {label}" for i, label in source_labels.items()),
                             source_font, width - 2 * _MARGIN)
        body_bottom = _MARGIN + body
        height = body_bottom + _MARGIN + 35 * len(source_lines)
        if height <= 6400:
            break
    else:
        raise ValueError("导图内容过密，请缩小章节或知识点范围。")

    image = Image.new("RGB", (width, height), "#191a20")
    draw = ImageDraw.Draw(image)
    center, middle = width // 2, _MARGIN + body // 2
    for direction, side in zip((-1, 1), sides):
        y = middle - _span(side, _BRANCH_GAP) // 2
        for node in side:
            _paint_tree(draw, node, (center + direction * root.width // 2, middle),
                        center + direction * branch_offset, y, direction)
            y += node.span + _BRANCH_GAP
    _paint_label(draw, root, center - root.width // 2, middle - root.height // 2)
    if source_lines:
        draw.line((_MARGIN, body_bottom + 18, width - _MARGIN, body_bottom + 18), fill="#464754", width=2)
        for i, line in enumerate(source_lines):
            draw.text((_MARGIN, body_bottom + 36 + i * 35), line, font=source_font,
                      fill="#c2c3d0", anchor="lt")
    output = BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()
