"""The tab icon: a knock on the hatch."""
from canvas import *


def build(out):
    t = Canvas(32, 32, 16, 16)
    t.shade(t.ellipse(0, 0, 14, 14), RAMPS['metal'], 'sphere'); t.shade(t.ellipse(0, 0, 10, 10), RAMPS['dark'], 'sphere', base=-.2, span=.7)
    t.fill(t.box(-2, -7, 4, 8, 1), RAMPS['yellow'][3]); t.fill(t.box(-2, -7, 2, 3), RAMPS['yellow'][5]); t.fill(t.box(-2, 3, 4, 4, 1), RAMPS['yellow'][3])
    t.outline(); t.image().resize((64, 64), 0).save(out / 'icon.png', optimize=True)
