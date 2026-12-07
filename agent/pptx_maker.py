"""PowerPoint for Qwen Code builds: Qwen Code has no shell (it can't run a python-pptx script) and
its write sandbox can't be combined with an MCP tool, so it writes the deck as slides.json in the task
folder and task_agent.py turns that into a real .pptx here with python-pptx when the build ends.

slides.json: {"file_name": "deck.pptx", "title": "...", "subtitle": "...",
              "theme": {"background": "#FFFFFF", "text": "#222222", "accent": "#3B6EA5"},
              "slides": [{"title": "...", "bullets": ["...", "..."], "notes": "speaker notes"}, ...]}

    python agent/pptx_maker.py tasks/cebu-presentation      # by hand, from a slides.json
Needs: pip install python-pptx
"""

import json
import re
import sys
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt

SPEC_FILE = "slides.json"
HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")
DEFAULT_THEME = {"background": "#FFFFFF", "text": "#222222", "accent": "#3B6EA5"}


def _rgb(value: str, fallback: str) -> RGBColor:
    m = HEX.match((value or "").strip()) or HEX.match(fallback)
    return RGBColor.from_string(m[1].upper())


def _fill(slide, color: RGBColor):
    bg = slide.background.fill
    bg.solid()
    bg.fore_color.rgb = color


def _text(slide, left, top, width, height, lines, size, color, bold=False, bullets=False):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = (u"•  " + line) if bullets else line
        p.font.size, p.font.bold, p.font.color.rgb = Pt(size), bold, color
        if bullets:
            p.space_after = Pt(10)
    return box


def make_pptx(folder: Path, file_name: str, title: str, slides: list, subtitle: str = "", theme: dict | None = None) -> Path:
    """Write the deck into `folder` (only there); returns its path."""
    folder = Path(folder).resolve()
    name = Path(file_name or "deck.pptx").name
    if not name.lower().endswith(".pptx"):
        name += ".pptx"
    path = (folder / name).resolve()
    if path.parent != folder:
        raise ValueError("the file must go in the task folder")
    t = {**DEFAULT_THEME, **(theme or {})}
    bg, fg, accent = (_rgb(t["background"], DEFAULT_THEME["background"]), _rgb(t["text"], DEFAULT_THEME["text"]),
                      _rgb(t["accent"], DEFAULT_THEME["accent"]))

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]
    w = prs.slide_width

    s = prs.slides.add_slide(blank)
    _fill(s, bg)
    bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, Inches(5.2), w, Inches(0.15))
    bar.fill.solid()
    bar.fill.fore_color.rgb = accent
    bar.line.fill.background()
    _text(s, Inches(0.9), Inches(2.3), w - Inches(1.8), Inches(1.6), [title], 48, fg, bold=True)
    if subtitle:
        _text(s, Inches(0.9), Inches(3.9), w - Inches(1.8), Inches(1.0), [subtitle], 24, accent)

    for spec in slides or []:
        if not isinstance(spec, dict):
            spec = {"title": str(spec)}
        s = prs.slides.add_slide(blank)
        _fill(s, bg)
        bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.9), Inches(1.45), Inches(1.5), Inches(0.08))
        bar.fill.solid()
        bar.fill.fore_color.rgb = accent
        bar.line.fill.background()
        _text(s, Inches(0.9), Inches(0.5), w - Inches(1.8), Inches(1.0), [str(spec.get("title", ""))], 34, fg, bold=True)
        bullets = [str(b) for b in spec.get("bullets") or []]
        if bullets:
            _text(s, Inches(0.9), Inches(1.9), w - Inches(1.8), Inches(5.0), bullets, 22, fg, bullets=True)
        if spec.get("notes"):
            s.notes_slide.notes_text_frame.text = str(spec["notes"])

    prs.save(path)
    return path


def from_spec(folder: Path) -> Path | None:
    """folder/slides.json -> the .pptx; None when there is no slides.json. Raises on a bad file."""
    spec_path = Path(folder) / SPEC_FILE
    if not spec_path.exists():
        return None
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    return make_pptx(folder, spec.get("file_name", "deck.pptx"), str(spec.get("title", "")), spec.get("slides") or [],
                     str(spec.get("subtitle", "")), spec.get("theme"))


if __name__ == "__main__":
    print(from_spec(Path(sys.argv[1])) or "no slides.json there")
