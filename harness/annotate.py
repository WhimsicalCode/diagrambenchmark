"""Mark on a turn's picture where the layout judges saw a problem.

Each judge gives a box around every flaw it counted (fractions of the image). The boxes are
drawn in the judge's colour and numbered in the order of its list, so the page can say
"Claude 2: the 'formats' label is crossed by a connector" next to the picture. Crossings
aren't marked: they're counted apart, and some can't be avoided.

    uv run -m harness.annotate <turn dir>...     writes annotated.png next to render.png
"""

import json
import sys
from pathlib import Path

from harness.judge import DEFECTS, JUDGES

# one colour per judge (vendor), the same on every page
COLOURS = {"claude-opus-5-5": "#D9480F", "gpt-6.2-astra": "#0B7A55", "gemini-4-hydrogen": "#1F5FD6"}
VENDORS = {"claude-opus-5-5": "Claude", "gpt-6.2-astra": "OpenAI", "gemini-4-hydrogen": "Gemini"}
WORDS = {"connector_through_shape": "line through a box", "label_overlaps": "label over text or a box",
         "overlapping_shapes": "boxes overlap", "text_cut_off": "text cut off or covered"}


def flaws(verdicts, judges=None):
    """Every flaw a judge marked: (judge, number, question, box or None), numbered per judge in
    the order of its answers, and each judge's sentences per question."""
    out, sentences = [], {}
    for model in judges or JUDGES:
        answers = (verdicts.get(model) or {}).get("answers")
        if not answers:
            continue
        n = 0
        for q in DEFECTS:
            a = answers.get(q) or {}
            if not a.get("count"):
                continue
            sentences.setdefault(model, []).append((q, a["count"], a.get("where", "")))
            places = a.get("places") or []
            for k in range(max(a["count"], len(places))):
                n += 1
                box = places[k]["box"] if k < len(places) else None
                out.append((model, n, q, box if box and len(box) == 4 else None))
    return out, sentences


def annotate(turn_dir, judges=None):
    """annotated.png: the picture with every judge's boxes; None when no judge marked one."""
    from PIL import Image, ImageDraw, ImageFont
    turn_dir = Path(turn_dir)
    verdicts = json.loads((turn_dir / "judges.json").read_text()) if (turn_dir / "judges.json").exists() else {}
    marks = [m for m in flaws(verdicts, judges)[0] if m[3]]
    if not marks:
        (turn_dir / "annotated.png").unlink(missing_ok=True)
        return None
    image = Image.open(turn_dir / "render.png").convert("RGB")
    w, h = image.size
    unit = max(2, round(max(w, h) / 600))  # line width and tag size grow with the picture
    font = ImageFont.load_default(size=unit * 7)
    draw = ImageDraw.Draw(image)
    for model, n, _, box in marks:
        colour = COLOURS.get(model, "#C00000")
        x0, y0 = sorted((box[0], box[2])), sorted((box[1], box[3]))
        left, right = [max(0, min(w, round(v * w))) for v in x0]
        top, bottom = [max(0, min(h, round(v * h))) for v in y0]
        pad = unit * 2
        draw.rectangle([left - pad, top - pad, right + pad, bottom + pad], outline=colour, width=unit)
        tag = f"{VENDORS.get(model, model)[0]}{n}"
        tw, th = draw.textbbox((0, 0), tag, font=font)[2:]
        corner = list(COLOURS).index(model) if model in COLOURS else 0  # each judge its own corner
        tx = max(0, left - pad) if corner != 1 else max(0, right + pad - tw - unit * 2)
        ty = max(0, top - pad - th - unit * 2) if corner != 2 else min(h - th - unit * 2, bottom + pad)
        draw.rectangle([tx, ty, tx + tw + unit * 2, ty + th + unit * 2], fill=colour)
        draw.text((tx + unit, ty + unit // 2), tag, fill="white", font=font)
    image.save(turn_dir / "annotated.png", optimize=True)
    return turn_dir / "annotated.png"


if __name__ == "__main__":
    for d in sys.argv[1:]:
        print(d, annotate(d) or "no marks")
