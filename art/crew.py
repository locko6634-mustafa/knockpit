"""Crew: one set of measurements for both the deck size (k=1) and the large size leaning on the captain's console (k=4)."""
import numpy as np

from canvas import RAMPS, colour_ramp, ramp

SKIN = [ramp('5b2a3c', '8f4a42', 'c27a56', 'e8a878', 'ffcfa0', 'ffe9c9'), ramp('2f1a30', '4e2a34', '774436', 'a0654a', 'c98d66', 'eab98c'), ramp('4a2338', '76403d', 'a8684a', 'd1946a', 'f0bf90', 'ffe0b8')]
HAIR = [ramp('1f1430', '33203f', '4c2f4c', '6e4659', '936273', 'b98a90'), ramp('4a1a30', '7c2c34', 'b34a35', 'de7440', 'ffa65c', 'ffd592'), ramp('6b3423', 'a3622e', 'd69a40', 'f6c95a', 'ffe78f', 'fff8cc')]
FUR = [ramp('5e2636', '94402f', 'd06f35', 'f29a4b', 'ffc67c', 'ffe7b8'), ramp('2c2a52', '474a78', '6d759f', '9aa6c4', 'c9d6e2', 'f3fbf6')]
ALIEN_SKIN = [ramp('123c4e', '1d6660', '2f9a6c', '6cc970', 'b2ec86', 'e8ffb8'), ramp('3a1f6b', '5b34a0', '8354cf', 'ae84ec', 'd6b6fb', 'f3e4ff')]
WHITE = ramp('544a78', '8078a4', 'b3aeca', 'dcd8e4', 'f6f1ec', 'ffffff')
PUPIL = (33, 20, 48)


def person(t, kind, colour, look=0, facing='front', arms='side', eyes='open', step=0, legs=True):
    """kind: human, robot, cat, alien, frog. facing: front, back. arms: side, type, type2, carry, wave, wave2"""
    accent = colour_ramp(colour)
    large = t.k > 2
    front = facing == 'front'
    skin = {'human': SKIN[look % 3], 'robot': RAMPS['metal'], 'cat': FUR[look % 2], 'alien': ALIEN_SKIN[1], 'frog': ALIEN_SKIN[0]}[kind]
    hair = HAIR[(look * 2 + 1) % 3 if kind == 'human' else 0]
    # Legs and boots
    if legs:
        for s, lifted in ((-1, step == 1), (1, step == 2)):
            y = -1.5 if lifted else 0
            t.shade(t.box(s * 3.5 - 2.5, 27, 5, 6 + y), WHITE, 'vertical')
            t.shade(t.box(s * 3.5 - 3, 32 + y, 6, 4, 1), accent, 'horizontal')
    # Tail and backpack
    if kind == 'cat' and not front:
        t.shade(t.line([(5, 28), (10, 26), (11, 20)], 2.6), skin, 'vertical')
    # Hair falling down the back, stays behind the torso
    if kind == 'human' and look % 3 == 1:
        t.shade(t.ellipse(0, 9.6, 10.6, 10, 2.4), hair, 'sphere')
    if kind == 'human' and look % 3 == 2:
        t.shade(t.ellipse(0, 13, 10.2, 9.4, 3), hair, 'sphere')
    # Torso: white jumpsuit; collar, shoulders and belt in the job colour
    torso = t.ellipse(0, 23, 8, 8.5, 3) & (t.Y + .5 < t.cy(30))
    t.shade(torso, WHITE, 'sphere')
    t.shade(torso & t.box(-9, 15.5, 18, 3.8), accent, 'vertical', edge=False, bounds=(t.cx(-8), t.cx(8), t.cy(14), t.cy(20)))
    t.shade(torso & t.box(-9, 27, 18, 1.6), accent, 'vertical', edge=False, base=-.15)
    if front:
        t.shade(t.box(-4, 21.2, 5, 4, .6), RAMPS['dark'], 'flat', edge=False, base=-.2)
        t.fill(t.box(-3, 22, 1, 1), RAMPS['yellow'][3])
        t.fill(t.box(-1, 22, 1, 1), RAMPS['mint'][3])
        t.fill(t.box(-3, 23.8, 3, .8), RAMPS['blue'][3])
        if large:
            t.fill(t.box(3, 21, 3.4, 3.4, .5), accent[1])
            t.fill(t.box(3.4, 21.4, 2.6, 2.6, .4), accent[4])
            t.fill(t.ellipse(4.7, 22.7, .8, .8), WHITE[5])
            t.blend(t.line([(0, 19.5), (.4, 30)], .3) & torso, WHITE[1], .8)
            for x in (-6, 6):
                t.blend(t.line([(x, 20), (x * .9, 29)], .25) & torso, WHITE[2], .8)
    else:
        t.shade(t.box(-5, 18.5, 10, 9, 1.6), RAMPS['metal'], 'sphere')
        t.shade(t.box(-3.5, 20, 7, 2), accent, 'flat', edge=False)
        t.fill(t.box(-3, 24, 2, 1), RAMPS['mint'][3])
        t.fill(t.box(1, 24, 2, 1), RAMPS['orange'][3])

    # Arms
    def arm(pts, cuff=True):
        t.shade(t.line(pts, 3.6), WHITE, 'vertical')
        (x, y), (px, py) = pts[-1], pts[-2]
        if cuff:
            t.shade(t.line([(x + (px - x) * .22, y + (py - y) * .22), (x, y)], 4.1), accent, 'sphere')

    if arms == 'side':
        arm([(-8, 19.5), (-9.5, 23), (-9, 27)])
        arm([(8, 19.5), (9.5, 23), (9, 27)])
    elif arms in ('type', 'type2'):
        d = 1 if arms == 'type2' else 0
        if front:
            arm([(-8, 19.5), (-10, 23), (-6, 26 - d)])
            arm([(8, 19.5), (10, 23), (6, 25 + d)])
        else:
            arm([(-8, 19.5), (-11, 20), (-10, 15 - d)])
            arm([(8, 19.5), (11, 20), (10, 14 + d)])
    elif arms == 'carry':
        t.shade(t.box(-7, 20, 14, 9.5, .8), accent, 'horizontal')
        t.fill(t.box(-7, 20, 14, 1), accent[5])
        t.shade(t.box(-2, 20, 4, 9.5), WHITE, 'flat', edge=False)
        arm([(-8, 19.5), (-10, 23), (-7, 26)])
        arm([(8, 19.5), (10, 23), (7, 26)])
    elif arms == 'wave':
        arm([(8, 19.5), (9.5, 23), (9, 27)])
        arm([(-8, 19.5), (-12, 17), (-12.5, 10)])
    elif arms == 'wave2':
        arm([(8, 19.5), (9.5, 23), (9, 27)])
        arm([(-8, 19.5), (-12.5, 18), (-15, 11.5)])
    # Head
    if kind == 'human':
        head = t.ellipse(0, 9, 8.5, 7.8, 2.6)
        for s in (-1, 1):
            t.shade(t.ellipse(s * 8.6, 10, 1.6, 2), skin, 'sphere')
        t.shade(head, skin if front else hair, 'sphere')
        if front:
            fringe = {0: head & (t.Y + .5 < t.cy(6) + np.abs(t.X + .5 - t.cx(-3)) * .16), 1: head & (t.Y + .5 < t.cy(5.5)), 2: head & (t.Y + .5 < t.cy(4) + np.abs(t.X + .5 - t.cx(0)) * .42)}[look % 3]
            t.shade(fringe | t.ellipse(0, 3.2, 8, 3.2, 2.4), hair, 'sphere', bounds=(t.cx(-9), t.cx(9), t.cy(0), t.cy(14)))
            if look % 3 == 0:
                t.shade(t.ellipse(4, 1.4, 3.4, 2.2), hair, 'sphere')
            if large:
                for x in (-5.5, -3, -.5, 2, 4.5):
                    t.blend(t.line([(x, 1), (x - 1, 3), (x - 1.2, 5)], .25) & (fringe | t.ellipse(0, 3.2, 8, 3.2, 2.4)), hair[1], .6)
        else:
            if look % 3 == 2:
                t.shade(t.ellipse(0, 12, 8.6, 8, 3), hair, 'sphere', edge=False)
            t.shade(t.ellipse(0, 6, 5, 3), hair, 'sphere', edge=False, base=.12)
            if look % 3 == 0:
                t.shade(t.ellipse(0, 1, 3.6, 3), hair, 'sphere')
    elif kind == 'robot':
        t.shade(t.line([(0, 1), (0, -3)], 1.2), RAMPS['metal'], 'vertical')
        t.shade(t.ellipse(0, -3.4, 1.8, 1.8), accent, 'sphere')
        for s in (-1, 1):
            t.shade(t.box(s * 9.6 - 1.5, 6.5, 3, 6, .8), accent, 'vertical')
        t.shade(t.box(-9, 1, 18, 15, 3.6), WHITE, 'sphere')
        if front:
            t.shade(t.box(-7, 4, 14, 9, 2.6), RAMPS['dark'], 'sphere', base=-.2, span=.7)
            t.blend(t.line([(-5.5, 5.6), (-3, 5)], .7), RAMPS['blue'][4], .7)
        else:
            t.shade(t.box(-5, 4, 10, 7, 1), RAMPS['metal'], 'horizontal')
            [t.fill(t.box(-3.5, y, 7, .9), RAMPS['metal'][0]) for y in (5.6, 7.6, 9.6)]
    else:
        if kind == 'cat':
            for s in (-1, 1):
                t.shade(t.polygon([(s * 8.6, 7), (s * 8.3, -2.6), (s * 1.8, 2.6)]), skin, 'vertical')
                if front:
                    t.shade(t.polygon([(s * 7.2, 4), (s * 7.2, -.2), (s * 4, 2.6)]), RAMPS['pink'], 'flat', edge=False)
        if kind == 'alien':
            for s in (-1, 1):
                t.shade(t.line([(s * 3.5, 3), (s * 5, -1), (s * 7, -3)], 1.1), skin, 'vertical')
                t.shade(t.ellipse(s * 7.4, -3.4, 1.9, 1.9), RAMPS['yellow'], 'sphere')
        if kind == 'frog':
            for s in (-1, 1):
                t.shade(t.ellipse(s * 5.2, 3, 3.9, 3.9), skin, 'sphere')
        head = {'cat': t.ellipse(0, 9, 9.4, 7.6, 2.5), 'alien': t.ellipse(0, 8, 9.6, 6.6, 2.2) | t.ellipse(0, 11, 7, 5.4), 'frog': t.ellipse(0, 10, 10, 6.6, 2.5)}[kind]
        t.shade(head, skin, 'sphere')
        if kind == 'cat':
            for x in (-2.6, 0, 2.6):
                t.blend(t.line([(x, 1.6), (x, 4.4 - abs(x) * .3)], 1), skin[1], .75)
            if front:
                t.shade(t.ellipse(0, 12.6, 4.4, 2.9), WHITE, 'sphere', edge=False, base=.1)
        if kind == 'frog' and front:
            t.shade(head & (t.Y + .5 > t.cy(12.4)), ALIEN_SKIN[0], 'sphere', edge=False, base=.24)
        if kind == 'alien':
            for x, y in ((-4, 4.4), (5, 5), (1, 3.4)):
                t.blend(t.ellipse(x, y, 1, .8), skin[5], .5)
    # Face
    if front:
        eye_y, eye_x = {'human': (9.6, 3.6), 'robot': (8.4, 3.3), 'cat': (8.8, 4.4), 'alien': (9, 4), 'frog': (2.8, 5.2)}[kind]
        for s in (-1, 1):
            x = s * eye_x
            if kind == 'robot':
                glow = RAMPS['mint'][3]
                if eyes == 'closed':
                    t.fill(t.box(x - 1.5, eye_y + .4, 3, 1), glow)
                else:
                    t.fill(t.ellipse(x, eye_y, 1.5, 1.9, 3), glow)
                    t.fill(t.box(x - .9, eye_y - 1.2, 1, 1), RAMPS['mint'][5])
                continue
            if eyes == 'closed':
                t.fill(t.box(x - 1.5, eye_y + .3, 3, 1), PUPIL)
                continue
            if kind == 'frog':
                t.fill(t.ellipse(x, eye_y, 2.6, 2.6), (255, 250, 225))
                t.fill(t.ellipse(x + .3, eye_y + .2, 1.5, 1.8), PUPIL)
            elif kind == 'alien':
                t.fill(t.ellipse(x, eye_y, 2.6, 3), PUPIL)
            elif large and kind == 'human':
                t.fill(t.ellipse(x, eye_y, 1.9, 2.1), (255, 250, 240))
                t.fill(t.ellipse(x + .3, eye_y + .1, 1.35, 1.8), PUPIL)
                t.fill(t.line([(x - 2, eye_y - 1.7), (x, eye_y - 2.4), (x + 2, eye_y - 1.7)], .6), PUPIL)
            elif large:
                t.fill(t.ellipse(x, eye_y, 2.1, 2.4), RAMPS['mint'][3] if look % 2 else RAMPS['yellow'][3])
                t.fill(t.ellipse(x + .2, eye_y, 1.2, 2.2), PUPIL)
            else:
                t.fill(t.box(x - 1, eye_y - 1.4, 2, 3), PUPIL)
            t.fill(t.box(x - 1, eye_y - 1.5, 1, 1), (255, 255, 255))
        if kind == 'human':
            t.blend(t.ellipse(-6, 12.4, 1.7, 1), RAMPS['pink'][3], .55)
            t.blend(t.ellipse(6, 12.4, 1.7, 1), RAMPS['pink'][3], .55)
            t.fill(t.box(-.5, 11.3, 1, 1), skin[2])
            t.fill(t.line([(-1.6, 13.3), (0, 13.9), (1.6, 13.3)], .7) if large else t.box(-1, 13.4, 2, 1), skin[0])
            if large:
                for s in (-1, 1):
                    t.fill(t.line([(s * 2, 6), (s * 4.8, 5.8)], .7), hair[1])
        elif kind == 'cat':
            t.fill(t.ellipse(0, 11.2, 1.2, .8), RAMPS['pink'][2])
            t.fill(t.line([(-2, 13), (-1, 13.8), (0, 13), (1, 13.8), (2, 13)], .5), PUPIL)
            if large:
                [t.blend(t.line([(s * 4.5, y), (s * 11, y + dy)], .3), WHITE[5], 1) for s in (-1, 1) for y, dy in ((12, -.8), (13.2, .4))]
        elif kind == 'alien':
            t.fill(t.line([(-1.6, 13.6), (0, 14.2), (1.6, 13.6)], .8), skin[0])
            [t.blend(t.ellipse(s * 6.4, 12, 1.4, .8), RAMPS['pink'][3], .6) for s in (-1, 1)]
        elif kind == 'frog':
            t.fill(t.line([(-5.5, 11), (-3, 12.4), (3, 12.4), (5.5, 11)], .8), skin[0])
            [t.blend(t.ellipse(s * 7, 12.4, 1.4, .9), RAMPS['pink'][3], .7) for s in (-1, 1)]
            [t.fill(t.box(s * 1.2 - .4, 8.6, .8, .8), skin[0]) for s in (-1, 1)]
        elif kind == 'robot':
            t.fill(t.line([(-1.4, 11), (0, 11.6), (1.4, 11)], .7), RAMPS['mint'][3])
    # Collar ring
    t.shade(t.ellipse(0, 16.6, 6.6, 1.7), RAMPS['metal'], 'vertical')
    if kind != 'robot':
        t.blend(t.ellipse(0, 15.9, 4.6, .9), skin[1] if front or kind != 'human' else hair[1], .9)
