"""The person who leans on the console and talks to you: drawn at the same pixel size as the rest of the ship, with its own detail."""
from canvas import *
from crew import ALIEN_SKIN, FUR, HAIR, PUPIL, SKIN, WHITE

W, H = 150, 160
FRAMES = (("up", "open"), ("tilt", "open"), ("up", "closed"))
WARM = (255, 246, 226)


def _strands(t, area, lines, colour, strength=.75):
    for points in lines:
        t.blend(t.line(points) & area, colour, strength)


def _suit(t, P, arm):
    torso = t.polygon([(-31, 82), (-24, 73), (-12, 69), (12, 69), (24, 73), (31, 82), (34, 160), (-34, 160)])
    t.shade(torso, WHITE, 'vertical', dither=.25)
    # shoulder yoke with a stitched lower edge
    yoke = torso & (t.Y < 80 + np.abs(t.X - t.cx(0)) * .18)
    t.shade(yoke, P, 'vertical', edge=False, bounds=(t.cx(-32), t.cx(32), 66, 96))
    t.blend(t.line([(-31, 85.6), (0, 80), (31, 85.6)]) & torso, P[0], 1)
    for x in range(-28, 29, 4):
        t.blend(t.box(x, 78.6 + abs(x) * .18, 2, 1) & yoke, P[5], .7)
    # zip, seams, creases
    t.blend(t.box(0, 81, 1, 79), WHITE[1], 1)
    for y in range(83, 160, 3):
        t.blend(t.box(-1, y, 3, 1), WHITE[2], 1)
    for s in (-1, 1):
        t.blend(t.line([(s * 21, 86), (s * 22, 112), (s * 23, 160)]), WHITE[2], .9)
        t.blend(t.line([(s * 27, 92), (s * 23, 97)]), WHITE[1], .6)
        t.blend(t.line([(s * 28, 99), (s * 24, 103)]), WHITE[1], .5)
    # chest unit with a tiny screen, lamps and a dial
    t.shade(t.box(-18, 87, 15, 12, 2), RAMPS['dark'], 'horizontal', base=-.1)
    t.fill(t.box(-16, 89, 8, 5), RAMPS['mint'][0]); t.fill(t.line([(-16, 92), (-14, 92), (-13, 90), (-12, 93), (-11, 91), (-9, 91)]), RAMPS['mint'][3])
    t.fill(t.box(-6, 89, 1, 1), RAMPS['yellow'][4]); t.fill(t.box(-6, 91, 1, 1), RAMPS['orange'][3]); t.fill(t.box(-6, 93, 1, 1), RAMPS['blue'][3])
    t.fill(t.box(-16, 96, 5, 1), RAMPS['metal'][3]); t.fill(t.box(-9, 96, 4, 1), RAMPS['metal'][2])
    # mission patch: a little planet
    t.shade(t.ellipse(11, 92, 6, 6), P, 'sphere'); t.fill(t.ellipse(11, 92, 4.6, 4.6), RAMPS['dark'][1]); t.shade(t.ellipse(11, 92, 2.6, 2.6), RAMPS['yellow'], 'sphere', edge=False)
    t.fill(t.line([(7, 94), (15, 90)]), RAMPS['orange'][4])
    t.fill(t.box(8, 89, 1, 1), WHITE[5]); t.fill(t.box(13, 95, 1, 1), WHITE[5])
    # resting arm on the console, waving arm
    _sleeve(t, P, [(29, 84), (37, 95), (35, 108)])
    hand = {'up': [(-29, 84), (-43, 80), (-49, 62)], 'tilt': [(-29, 84), (-44, 82), (-54, 66)]}[arm]
    _sleeve(t, P, hand)
    _glove(t, P, *hand[-1], lean=-2 if arm == 'tilt' else 1)
    # helmet ring
    t.shade(t.ellipse(0, 71, 21, 6.4), RAMPS['metal'], 'vertical', dither=.2)
    t.blend(t.ellipse(0, 69.4, 16, 3.8), RAMPS['dark'][0], 1)
    t.blend(t.line([(-19, 72), (-10, 75.6), (0, 76.4), (10, 75.6), (19, 72)]), RAMPS['metal'][5], .8)
    for x, y in ((-17, 74), (-9, 76.6), (8, 76.6), (16, 74)):
        t.fill(t.box(x, y, 2, 1), RAMPS['metal'][1])
    t.fill(t.box(-2, 75, 5, 3), P[3]); t.fill(t.box(-2, 75, 5, 1), P[5])


def _sleeve(t, P, points):
    t.shade(t.line(points, 13), WHITE, 'vertical', dither=.25)
    (x, y), (px, py) = points[-1], points[-2]
    for f, c in ((.42, WHITE[1]), (.62, WHITE[2])):
        a, b = x + (px - x) * f, y + (py - y) * f
        t.blend(t.line([(a - 5, b + 1), (a, b + 2.4), (a + 5, b + 1)]), c, .8)
    a, b = x + (px - x) * .16, y + (py - y) * .16
    t.shade(t.box(a - 7, b - 2, 14, 5, 1), P, 'vertical')
    t.fill(t.box(a - 6, b - 2, 12, 1), P[5])


def _glove(t, P, x, y, lean):
    t.shade(t.box(x - 7, y - 13, 14, 14, 5), P, 'sphere', dither=.3)
    for n, (dx, h) in enumerate(((-6, 9), (-2.4, 12), (1.2, 11), (4.6, 8))):
        t.shade(t.line([(x + dx, y - 9), (x + dx + lean * (.6 + n * .1), y - 10 - h)], 4), P, 'vertical', dither=.2)
    t.shade(t.line([(x + 5, y - 3), (x + 11, y - 9)], 4), P, 'vertical', dither=.2)
    t.blend(t.line([(x - 4, y - 5), (x, y - 3.6), (x + 4, y - 5)]), P[1], .8)
    t.blend(t.box(x - 5, y - 11, 4, 1), P[5], .6)


def _eye(t, x, y, eyes, iris, rx=4.6, ry=5.6, lid=PUPIL, white=WARM, slit=False):
    if eyes == 'closed':
        t.fill(t.line([(x - rx, y + 1), (x - rx / 2, y + 2.6), (x + rx / 2, y + 2.6), (x + rx, y + 1)], 1), lid)
        return
    t.fill(t.ellipse(x, y, rx + 1, ry + 1), lid); t.fill(t.ellipse(x, y + .6, rx, ry - .4), white)
    look = t.ellipse(x, y + .6, rx, ry - .4)
    t.fill(t.ellipse(x + .8, y + .8, 3.4, 4.2) & look, iris[1]); t.fill(t.ellipse(x + .8, y + 1.8, 2.6, 2.8) & look, iris[3])
    t.fill(t.ellipse(x + .8, y + .8, 1 if slit else 1.7, 3.4 if slit else 2.2) & look, PUPIL)
    t.fill(t.box(x - 1.6, y - 2.4, 2, 2), (255, 255, 255)); t.fill(t.box(x + 2.2, y + 2.4, 1, 1), (255, 255, 255))


def _human(t, P, look, eyes):
    skin, hair = SKIN[look % 3], HAIR[(look * 2 + 1) % 3]
    if look % 3 == 2:
        back = t.ellipse(0, 34, 29, 22) | t.polygon([(-29, 32), (29, 32), (31, 66), (24, 78), (12, 72), (-12, 72), (-24, 78), (-31, 66)]); t.shade(back, hair, 'sphere')
        _strands(t, back, [[(s * 25, 40), (s * 27, 58), (s * 22, 75)] for s in (-1, 1)] + [[(s * 29, 44), (s * 30, 60), (s * 26, 74)] for s in (-1, 1)], hair[1])
    neck = t.box(-10, 58, 20, 14); t.shade(neck, skin, 'vertical', base=-.25, dither=.2); t.fill(t.box(-10, 64, 20, 3), skin[0]); t.fill(t.ellipse(0, 71, 15, 3), RAMPS['dark'][0])
    for s in (-1, 1):
        t.shade(t.ellipse(s * 25.4, 47, 4.4, 6.4), skin, 'sphere'); t.blend(t.line([(s * 26, 44), (s * 27, 47), (s * 25, 50)]), skin[1], .9)
    head = (t.ellipse(0, 41, 25, 25, 2.3) | t.ellipse(0, 50, 21, 17.4, 2.2)); t.shade(head, skin, 'sphere', dither=.25, base=.2, span=.72, bounds=(t.cx(-26), t.cx(26), 14, 74))
    t.blend(head & (t.Y > 62) & (np.abs(t.X - t.cx(0)) < 16), skin[2], .35)
    # nose, cheeks, mouth, freckles
    t.blend(t.line([(1, 45), (3, 50), (1, 51.6)]), skin[1], .75); t.blend(t.box(-1, 50, 3, 1), skin[2], .8); t.blend(t.box(-1, 47, 1, 2), skin[5], .8)
    for s in (-1, 1):
        t.blend(t.ellipse(s * 16, 53, 5, 2.8), RAMPS['pink'][3], .4)
        for a, b in ((14, 51), (17, 52), (15, 54)): t.blend(t.box(s * a, b, 1, 1), skin[1], .45)
    t.fill(t.polygon([(-7, 55), (7, 55), (4, 60), (-4, 60)]), skin[0]); t.fill(t.box(-5, 55, 11, 2), WHITE[5]); t.fill(t.box(-3, 58, 6, 2), RAMPS['pink'][2]); t.blend(t.box(-3, 63, 6, 1), skin[1], .5)
    for s in (-1, 1):
        _eye(t, s * 11, 43, eyes, RAMPS[('wood', 'mint', 'blue')[look % 3]])
        t.fill(t.line([(s * 6, 34.6), (s * 11, 32.8), (s * 17, 34.6)], 2), hair[1])
    # hair in front
    if look % 3 == 0:
        front = head & (t.Y < 30 - (t.X - t.cx(-14)) * .16 + np.abs(((t.X - t.cx(0)) % 9) - 4.5) * .7); cap = t.ellipse(0, 25, 26, 13, 2.4); bun = t.ellipse(12, 9, 9.4, 7.4)
        t.shade(bun, hair, 'sphere'); _strands(t, bun, [[(5, 9), (11, 5), (18, 8)], [(6, 12), (12, 9), (19, 11)], [(9, 15), (13, 13), (17, 14)]], hair[1])
        area = front | cap; t.shade(area, hair, 'sphere', bounds=(t.cx(-27), t.cx(27), 10, 42))
        _strands(t, area, [[(9, 14), (a * .55, 18 + abs(a) * .12), (a, 34)] for a in range(-24, 25, 5)], hair[1]); _strands(t, area, [[(8, 15), (a * .5, 19), (a * .9, 27)] for a in (-15, -6, 10)], hair[5], .6)
        t.fill(t.box(5, 14, 10, 2), P[3]); t.fill(t.box(5, 14, 10, 1), P[5])
    elif look % 3 == 1:
        r = np.random.default_rng(5); area = np.zeros_like(head)
        curls = [(-25, 34), (-24, 24), (-18, 16), (-9, 11), (1, 9), (11, 11), (19, 16), (25, 25), (25, 35), (-14, 23), (-4, 20), (7, 20), (16, 24)]
        for x, y in curls:
            c = t.ellipse(x, y, 7.6, 7); area |= c; t.shade(c, hair, 'sphere', dither=.5)
            t.blend(t.line([(x - 3, y), (x, y - 3), (x + 3, y - 1), (x + 1, y + 2)]), hair[1], .8); t.blend(t.box(x - 3, y - 4, 2, 1), hair[5], .7)
        for _ in range(26):
            t.blend(t.box(int(r.integers(-28, 28)), int(r.integers(6, 34)), 1, 1) & area, hair[4], .6)
    else:
        area = t.ellipse(0, 33, 29, 22) & (t.Y < 24 + np.maximum(0, np.abs(t.X - t.cx(-7)) - 3) * .5 + (np.abs(t.X - t.cx(-7)) > 24) * 16)
        t.shade(area, hair, 'sphere', bounds=(t.cx(-29), t.cx(29), 8, 50))
        _strands(t, area, [[(-7, 13), (-7 + s * a * .6, 17), (-7 + s * a, 24 + a * .5)] for s in (-1, 1) for a in (5, 10, 15, 20, 26, 32)], hair[1])
        _strands(t, area, [[(-4, 13), (8, 17), (17, 30)], [(-10, 14), (-18, 19), (-23, 30)]], hair[5], .55); t.blend(t.line([(-7, 11), (-7, 23)]) & area, hair[0], .8)
        t.fill(t.box(17, 25, 6, 2), P[3]); t.fill(t.box(17, 25, 6, 1), P[5])


def _robot(t, P, look, eyes):
    t.shade(t.line([(0, 16), (0, 5)], 3), RAMPS['metal'], 'vertical'); t.shade(t.ellipse(0, 4.5, 4.6, 4.6), P, 'sphere'); t.fill(t.box(-2, 2, 2, 1), WHITE[5])
    t.shade(t.box(-6, 12, 12, 4, 1), RAMPS['metal'], 'horizontal')
    for s in (-1, 1):
        t.shade(t.box(s * 30 - 5, 31, 10, 20, 3), P, 'vertical'); t.shade(t.box(s * 30 - 2.5, 35, 5, 12, 2), RAMPS['metal'], 'vertical', edge=False)
        for y in (37, 40, 43): t.fill(t.box(s * 30 - 2, y, 4, 1), RAMPS['metal'][0])
    head = t.box(-28, 15, 56, 52, 13); t.shade(head, WHITE, 'sphere', dither=.25)
    t.blend(head & t.box(-28, 21, 56, 1), WHITE[1], .8); t.blend(head & t.box(-28, 62, 56, 1), WHITE[1], .8)
    for x, y in ((-20, 18), (18, 18), (-21, 64), (19, 64)): t.fill(t.box(x, y, 2, 1), RAMPS['metal'][2])
    t.fill(t.box(-7, 17, 14, 3, 1), P[2]); t.fill(t.box(-6, 17, 12, 1), P[4])
    glass = t.box(-23, 25, 46, 34, 9); t.shade(glass, RAMPS['dark'], 'sphere', base=-.25, span=.65, dither=.2)
    inner = t.box(-21, 27, 42, 30, 7)
    for y in range(28, 57, 2): t.blend(inner & t.box(-21, y, 42, 1), RAMPS['dark'][0], .45)
    t.blend(inner & t.polygon([(-19, 27), (-9, 27), (-17, 45), (-21, 45)]), RAMPS['blue'][4], .22); t.blend(inner & t.polygon([(-6, 27), (-3, 27), (-11, 45), (-14, 45)]), RAMPS['blue'][4], .16)
    glow = RAMPS['mint']
    for s in (-1, 1):
        if eyes == 'closed': t.fill(t.box(s * 10 - 5, 42, 10, 2), glow[3]); continue
        t.blend(t.ellipse(s * 10, 41, 7.4, 8.6), glow[1], .6); t.fill(t.box(s * 10 - 4.5, 34, 9, 14, 3), glow[3]); t.fill(t.box(s * 10 - 3.5, 35, 4, 5, 1), glow[5]); t.fill(t.box(s * 10 + 1.5, 44, 2, 2), glow[2])
    t.fill(t.line([(-6, 51), (-3, 54), (3, 54), (6, 51)], 2), glow[3])
    for s in (-1, 1): t.blend(t.ellipse(s * 17, 51, 3, 1.8), RAMPS['pink'][3], .7)


def _cat(t, P, look, eyes):
    fur = FUR[look % 2]
    for s in (-1, 1):
        ear = t.polygon([(s * 27, 32), (s * 27, 2), (s * 22, 1), (s * 5, 19)]); t.shade(ear, fur, 'vertical')
        t.shade(t.polygon([(s * 24, 25), (s * 24, 8), (s * 12, 20)]), RAMPS['pink'], 'horizontal', edge=False, dither=.4)
        for a, b in ((22, 14), (19, 17), (16, 19)): t.fill(t.line([(s * a, 25), (s * a, b)]), WHITE[4])
    head = t.ellipse(0, 42, 29.5, 25, 2.35) | t.ellipse(0, 50, 31, 14, 2.2); t.shade(head, fur, 'sphere', dither=.45)
    # tabby marks and fur ticks
    for a, b, c in ((0, 17, 28), (-7, 18, 27), (7, 18, 27)): t.blend(t.line([(a, b), (a * .8, c)], 3) & head, fur[1], .75)
    for s in (-1, 1):
        for y in (44, 50, 56): t.blend(t.line([(s * 31, y - 2), (s * 23, y)], 2) & head, fur[1], .7)
    r = np.random.default_rng(3)
    for _ in range(60):
        x, y = int(r.integers(-28, 28)), int(r.integers(19, 64)); t.blend(t.box(x, y, 1, 2) & head, fur[int(r.integers(1, 6))], .4)
    muzzle = t.ellipse(-6, 55, 8, 6.6) | t.ellipse(6, 55, 8, 6.6) | t.ellipse(0, 60, 7, 4.6); t.shade(muzzle, WHITE, 'sphere', edge=False, base=.1)
    for s in (-1, 1):
        _eye(t, s * 13, 41, eyes, RAMPS['mint' if look % 2 else 'yellow'], 5.4, 6, slit=True)
        for y, d in ((53, -3), (56, 0), (59, 3)): t.blend(t.line([(s * 12, y), (s * 36, y + d)]), WHITE[5], .85)
        for a, b in ((7, 53), (9, 55), (6, 56)): t.fill(t.box(s * a, b, 1, 1), fur[2])
    t.shade(t.polygon([(-4, 48), (4, 48), (0, 52)]), RAMPS['pink'], 'horizontal', base=-.1); t.fill(t.line([(0, 52), (0, 55)]), PUPIL)
    t.fill(t.line([(-7, 55), (-4, 58), (0, 55), (4, 58), (7, 55)]), PUPIL); t.fill(t.box(-1, 58, 3, 2), RAMPS['pink'][2])


def _alien(t, P, look, eyes):
    skin = ALIEN_SKIN[1]
    for s in (-1, 1):
        t.shade(t.line([(s * 10, 20), (s * 16, 11), (s * 22, 8)], 3), skin, 'vertical'); t.shade(t.ellipse(s * 23, 7, 5.4, 5.4), RAMPS['yellow'], 'sphere'); t.fill(t.box(s * 23 - 2, 4, 2, 2), WHITE[5])
    for s in (-1, 1): t.shade(t.polygon([(s * 26, 38), (s * 38, 30), (s * 35, 41), (s * 27, 50)]), skin, 'vertical'); t.blend(t.line([(s * 28, 42), (s * 35, 33)]), skin[1], .8)
    head = t.ellipse(0, 38, 30, 23, 2.2) | t.ellipse(0, 50, 22, 18); t.shade(head, skin, 'sphere', dither=.35, bounds=(t.cx(-31), t.cx(31), 14, 70))
    for x, y, a in ((-14, 21, 3.4), (-8, 18, 1.8), (13, 20, 2.6), (19, 25, 3), (3, 23, 1.6), (-22, 29, 1.8), (24, 32, 1.4)):
        t.fill(t.ellipse(x, y, a, a * .75) & head, skin[4]); t.blend(t.ellipse(x + .6, y + .6, a * .5, a * .4) & head, skin[5], .8)
    for s in (-1, 1):
        x = s * 13
        if eyes == 'closed': t.fill(t.line([(x - 8, 42), (x - 4, 45), (x + 4, 45), (x + 8, 42)], 2), skin[0])
        else:
            eye = t.ellipse(x, 42, 8.2, 9.4); t.fill(t.ellipse(x, 42, 9.2, 10.4), skin[0]); t.shade(eye, RAMPS['dark'], 'sphere', edge=False, base=-.3, span=.6)
            t.blend(eye & (t.Y > 46), RAMPS['blue'][2], .45); t.blend(eye & (t.Y > 49), RAMPS['mint'][3], .35)
            t.fill(t.box(x - 4, 36, 4, 4, 1), (255, 255, 255)); t.fill(t.box(x + 3, 46, 2, 2), WHITE[4])
        t.blend(t.ellipse(s * 20, 54, 4, 2.2), RAMPS['pink'][3], .6)
    for s in (-1, 1): t.fill(t.box(s * 2 - .5, 53, 1, 1), skin[1])
    t.fill(t.line([(-7, 58), (-3, 61), (3, 61), (7, 58)]), skin[0]); t.fill(t.box(-3, 60, 2, 2), WHITE[5]); t.blend(t.box(-3, 64, 6, 1), skin[1], .6)


def _frog(t, P, look, eyes):
    skin = ALIEN_SKIN[0]
    head = t.ellipse(0, 46, 32, 21, 2.3)
    for s in (-1, 1): t.shade(t.ellipse(s * 17, 24, 12.6, 12.6), skin, 'sphere')
    t.shade(head, skin, 'sphere', dither=.35)
    for s in (-1, 1): t.shade(t.ellipse(s * 17, 24, 11.4, 11.4) & (t.Y < 34), skin, 'sphere', edge=False, bounds=(t.cx(s * 17 - 12), t.cx(s * 17 + 12), 11, 37))
    t.shade(head & (t.Y > 53 + np.abs(t.X - t.cx(0)) * -.12), skin, 'sphere', edge=False, base=.26, dither=.2)
    for x, y, a in ((-26, 40, 2.6), (-21, 36, 1.6), (25, 39, 2.2), (28, 45, 1.4), (-4, 33, 2.2), (4, 36, 1.4), (-28, 47, 1.2)): t.shade(t.ellipse(x, y, a, a * .8) & head, skin, 'sphere', edge=False, base=-.22, span=.8, dither=0)
    for s in (-1, 1):
        if eyes == 'closed': t.fill(t.line([(s * 17 - 7, 24), (s * 17 - 3, 27), (s * 17 + 3, 27), (s * 17 + 7, 24)], 2), skin[0])
        else:
            _eye(t, s * 17, 24, eyes, RAMPS['orange'], 7.2, 7.2)
            lid = t.ellipse(s * 17, 24, 8.4, 8.4) & (t.Y < 20); t.fill(lid, skin[2]); t.blend(lid & (t.Y > 18), skin[0], .8)
        t.fill(t.box(s * 4 - .5, 43, 2, 1), skin[0]); t.blend(t.ellipse(s * 24, 54, 4.4, 2.6), RAMPS['pink'][3], .65)
    t.fill(t.line([(-24, 48), (-18, 52), (-8, 54.6), (8, 54.6), (18, 52), (24, 48)], 1), skin[0]); t.blend(t.line([(-17, 53), (-8, 55.6), (8, 55.6), (17, 53)]), skin[5], .5)


KINDS = {'human': _human, 'robot': _robot, 'cat': _cat, 'alien': _alien, 'frog': _frog}


def draw(kind, look, colour, arm, eyes):
    t, P = Canvas(W, H, 80, 0, 1), colour_ramp(colour)
    _suit(t, P, arm); KINDS[kind](t, P, look, eyes)
    t.outline()
    return t.image()


def build(looks, out):
    sheet = Image.new('RGBA', (W * len(FRAMES), H * len(looks)))
    for i, (kind, look, colour) in enumerate(looks):
        for j, frame in enumerate(FRAMES):
            sheet.paste(draw(kind, look, colour, *frame), (j * W, i * H))
    sheet.save(out / 'front.png', optimize=True)
