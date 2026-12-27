"""Builds the web images: deck frames of every crew look (40x46) and the ship."""
from pathlib import Path

from PIL import Image

import front
import icon
import ship
from canvas import Canvas
from crew import person

ART = Path(__file__).resolve().parent
OUT = ART.parent / 'src' / 'knockpit' / 'web' / 'img'

# (kind, look, colour): one row of crew.png each
LOOKS = [
    ('human', 1, '#2f7de1'),
    ('human', 0, '#e8452c'),
    ('robot', 0, '#1f9d63'),
    ('cat', 0, '#f0a30a'),
    ('alien', 0, '#8a4fd3'),
    ('frog', 0, '#7aa51e'),
    ('human', 2, '#e0559a'),
    ('cat', 1, '#12a5b8'),
    ('robot', 0, '#5b6472'),
    ('human', 0, '#ff7a3d'),
    ('frog', 0, '#4a90c4'),
    ('human', 1, '#a0662c'),
    ('alien', 0, '#c22f4e'),
    ('cat', 0, '#3b54c9'),
    ('human', 2, '#118a7e'),
]

# (facing, arms, eyes, step): one column of crew.png each
FRAMES = [
    ('front', 'side', 'open', 0), ('front', 'side', 'closed', 0), ('front', 'side', 'open', 1), ('front', 'side', 'open', 2),
    ('front', 'type', 'open', 0), ('front', 'type2', 'open', 0), ('back', 'type', 'open', 0), ('back', 'type2', 'open', 0),
    ('front', 'carry', 'open', 0), ('front', 'carry', 'open', 1), ('front', 'carry', 'open', 2),
    ('front', 'wave', 'open', 0), ('front', 'wave2', 'open', 0), ('back', 'side', 'open', 1), ('back', 'side', 'open', 2),
]


def crew_sheet():
    sheet = Image.new('RGBA', (40 * len(FRAMES), 46 * len(LOOKS)))
    for row, (kind, look, colour) in enumerate(LOOKS):
        for column, (facing, arms, eyes, step) in enumerate(FRAMES):
            t = Canvas(40, 46, 20, 7)
            person(t, kind, colour, look, facing, arms, eyes, step)
            t.outline()
            sheet.paste(t.image(), (column * 40, row * 46))
    return sheet


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    crew_sheet().save(OUT / 'crew.png', optimize=True)
    front.build(LOOKS, OUT)
    icon.build(OUT)
    ship.build(OUT)


if __name__ == '__main__':
    main()
