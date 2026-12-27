"""Inside the shuttle: deck, stations, sleep pods and the captain's console."""
import random

import numpy as np

from canvas import BAYER4, OUTLINE, RAMPS, Canvas

W, H, OX = 843, 364, 80   # the scene is 683x364, with spare margins on both sides for wide screens


def backdrop():
    rnd = random.Random(5)
    t = Canvas(W, H, OX, 0)
    X, Y = t.X - OX, t.Y
    # Floor: metal plates running towards the vanishing point
    ground = Y >= 88
    d = np.maximum(Y + 150, 1)
    u = (X - 341) / d * 238
    z = 52000 / d
    column, row = np.floor(u / 34), np.floor(z / 17)
    fu, fz = (u / 34) % 1, (z / 17) % 1
    tones = np.array(RAMPS['floor'])
    pattern = ((column * 7 + row * 13) % 5)
    i = np.where(pattern < 1, 3, 2) + 0
    i = np.where((pattern == 2) & ((X + Y) % 2 == 0), 3, i)
    middle = np.abs(u) < 34
    i = np.where(middle, i + 1, i)
    i = np.where(fu < 1.6 * 238 / d / 34, 1, i)
    i = np.where(fz > 1 - 26000 / d / d * .9 / 17 * 2, 1, i)
    i = np.where((fz < 26000 / d / d * 2 / 17) & (fu > .05), np.minimum(i + 1, 5), i)
    t.a[ground, :3] = tones[np.clip(i, 0, 5)][ground]
    t.a[ground, 3] = 255
    for yy in range(96, 364, 1):                                          # edge lights of the walkway
        if int(52000 / (yy + 150) / 8.5) % 2:
            for s in (-1, 1):
                t.fill(t.box(341 + s * 34.5 * (yy + 150) / 238 - 1, yy, 2, 1), RAMPS['mint'][2])
    for k in range(70):                                                   # rivets and scratches
        x, y = rnd.randint(-70, 750), rnd.randint(100, 330)
        t.blend(t.box(x, y, rnd.choice((1, 1, 3, 5)), 1), RAMPS['floor'][5], .35)
    # Back wall: cream panelling, curving inwards
    wall_area = (Y < 88)
    light = .3 + .62 * np.sin(np.clip((Y - 6) / 84, 0, 1) * 2.3)
    n = 6
    i = np.clip(np.floor(light * n - .6 + (BAYER4[t.Y % 4, t.X % 4] - .5) * .5), 0, 4).astype(int)
    t.a[wall_area, :3] = np.array(RAMPS['wall'])[i][wall_area]
    t.a[wall_area, 3] = 255
    for x in range(-73, 770, 26):
        t.blend(t.box(x, 14, 1, 74), RAMPS['wall'][0], .28)
        t.blend(t.box(x + 1, 14, 1, 74), RAMPS['wall'][5], .35)
    for y in (26, 62):
        t.blend(t.box(-80, y, W, 1), RAMPS['wall'][0], .25)
    for y, c in ((67, RAMPS['orange'][3]), (68, RAMPS['orange'][3]), (69, RAMPS['orange'][2]), (70, RAMPS['orange'][2]), (71, RAMPS['pink'][1]), (72, RAMPS['pink'][1])):
        t.fill(t.box(-80, y, W, 1), c)
    t.shade(t.box(-80, 82, W, 7), RAMPS['dark'], 'horizontal')
    t.fill(t.box(-80, 82, W, 1), RAMPS['dark'][5])
    t.blend(t.box(-80, 89, W, 5), (15, 10, 35), .55)
    t.blend(t.box(-80, 94, W, 5), (15, 10, 35), .28)
    # Ceiling and pipes
    t.shade(t.box(-80, 0, W, 13), RAMPS['dark'], 'horizontal', base=-.15)
    t.shade(t.box(-80, 9, W, 4), RAMPS['metal'], 'horizontal')
    t.shade(t.box(-80, 3, W, 3), RAMPS['orange'], 'horizontal', base=-.25)
    for x in range(-60, 760, 47):
        t.shade(t.box(x, 2, 5, 5), RAMPS['metal'], 'vertical')

    # Windows
    def window(glass, frame, rim):
        t.shade(frame, RAMPS['metal'], 'sphere')
        t.fill(rim, OUTLINE)
        t.a[glass] = 0
        t.blend(glass, (0, 0, 0), 0)

    window(t.box(309, 32, 86, 32, 11), t.box(302, 26, 100, 44, 16), t.box(307, 30, 90, 36, 12))
    window(t.ellipse(482, 46, 23, 21), t.ellipse(482, 46, 31, 28), t.ellipse(482, 46, 25, 23))
    for x, y in ((-30, 46), (24, 46), (712, 46)):
        window(t.ellipse(x, y, 11, 11), t.ellipse(x, y, 16, 16), t.ellipse(x, y, 12.5, 12.5))
    t.shade(t.box(350, 32, 4, 32), RAMPS['metal'], 'vertical')
    for x, y in ((305, 47), (398, 47), (330, 28), (374, 28), (330, 67), (374, 67), (454, 46), (509, 46), (482, 20), (482, 71)):
        t.fill(t.box(x, y, 2, 2), RAMPS['metal'][5])
        t.fill(t.box(x + 1, y + 1, 1, 1), RAMPS['metal'][1])
    # Ribs: thick arches from ceiling to floor, each carrying a lamp
    for x in (-38, 157, 287, 417, 547):
        t.shade(t.polygon([(x - 16, 0), (x + 16, 0), (x + 8, 22), (x + 7, 96), (x - 7, 96), (x - 8, 22)]), RAMPS['wall'], 'vertical', base=-.1)
        t.fill(t.box(x - 6, 24, 1, 70), RAMPS['wall'][5])
        t.fill(t.box(x + 5, 22, 2, 74), RAMPS['wall'][1])
        for y in (32, 78):
            t.fill(t.box(x - 1, y, 3, 3), RAMPS['metal'][1])
            t.fill(t.box(x - 1, y, 2, 2), RAMPS['metal'][4])
        t.shade(t.box(x - 4, 42, 9, 14, 2), RAMPS['metal'], 'vertical')
        t.fill(t.box(x - 2, 44, 5, 10, 1), RAMPS['yellow'][4])
        t.fill(t.box(x - 1, 45, 2, 7), RAMPS['yellow'][5])
        t.shade(t.box(x - 9, 92, 18, 7), RAMPS['metal'], 'horizontal')
        t.blend(t.box(x - 11, 99, 24, 3), (15, 10, 35), .4)
    # Lived-in touches: string of bulbs, drawings, helmet rack, locker
    for x in range(-80, 763):
        y = 17 + 7 * ((((x + 38) % 130) - 65) / 65) ** 2 * -1 + 7
        if not 236 < x < 446:
            t.fill(t.box(x, y, 1, 1), RAMPS['dark'][1])
        if x % 13 == 0 and not 236 < x < 446:
            t.fill(t.box(x - 1, y + 1, 2, 3), [RAMPS['yellow'][4], RAMPS['orange'][4], RAMPS['mint'][4], RAMPS['pink'][4]][(x // 13) % 4])
    for x, y, c, k in ((122, 34, 'blue', 0), (137, 38, 'orange', 1), (262, 36, 'pink', 2), (268, 50, 'mint', 0), (446, 74, 'yellow', 1), (527, 34, 'blue', 2), (533, 50, 'orange', 0)):
        t.fill(t.box(x, y, 11, 12), RAMPS['wall'][5])
        t.fill(t.box(x + 1, y + 1, 9, 8), RAMPS[c][1])
        t.fill(t.box(x, y + 12, 11, 1), RAMPS['wall'][1])
        t.fill(t.ellipse(x + 5.5, y + 5, 2.6, 2.6) if k == 0 else t.polygon([(x + 2, y + 8), (x + 5, y + 2), (x + 8, y + 8)]) if k == 1 else t.box(x + 3, y + 3, 5, 4), RAMPS[c][4])
        t.fill(t.box(x + 5, y - 1, 2, 2), RAMPS['orange'][2])
    return t


def station(name):
    t = Canvas(124, 84, 62, 72)     # (0,0) = middle point on the floor
    metal, dark, mint, orange, yellow, pink, blue, wood, leaf, wall = (RAMPS[k] for k in ('metal', 'dark', 'mint', 'orange', 'yellow', 'pink', 'blue', 'wood', 'leaf', 'wall'))

    def button(x, y, c):
        t.fill(t.box(x, y, 2, 2), RAMPS[c][3])
        t.fill(t.box(x, y, 1, 1), RAMPS[c][5])

    def screen(x, y, w, h, c='blue'):
        t.shade(t.box(x - 2, y - 2, w + 4, h + 4, 1), metal, 'horizontal')
        t.fill(t.box(x, y, w, h), RAMPS[c][0])
        t.blend(t.box(x, y, w, 1), RAMPS[c][3], .7)

    if name == 'engine':
        for s in (-1, 1):
            t.shade(t.line([(s * 30, -46), (s * 30, -12)], 7), orange, 'vertical')
            t.shade(t.line([(s * 41, -30), (s * 41, -4)], 5), metal, 'vertical')
            for y in (-40, -22):
                t.shade(t.box(s * 30 - 5, y, 10, 4, 1), metal, 'horizontal')
            t.shade(t.ellipse(s * 41, -33, 6, 6), metal, 'sphere')
            t.fill(t.ellipse(s * 41, -33, 4, 4), wall[5])
            t.fill(t.line([(s * 41, -33), (s * 41 + 2, -35)], 1), orange[2])
        t.shade(t.box(-20, -62, 40, 9, 3), metal, 'horizontal')
        t.shade(t.box(-17, -53, 34, 40), mint, 'vertical', base=-.3, span=.8)
        t.fill(t.box(-14, -52, 3, 38), mint[4])
        t.blend(t.box(9, -52, 2, 38), mint[4], .5)
        for x in (-17, 15):
            t.shade(t.box(x, -53, 3, 40), metal, 'vertical')
        t.block(-26, -16, 52, 5, 14, dark)
        t.shade(t.box(-26, -13, 52, 3), yellow, 'flat', base=-.05)
        [t.fill(t.polygon([(x, -11), (x + 3, -14), (x + 6, -14), (x + 3, -11)]), OUTLINE) for x in range(-26, 24, 8)]
        for k, c in enumerate(('orange', 'mint', 'yellow', 'mint')):
            button(-20 + k * 5, -5, c)
        t.fill(t.box(6, -6, 15, 4), metal[1])
        [t.fill(t.box(7 + k * 3, -5, 1, 2), metal[4]) for k in range(5)]
    if name == 'garden':
        t.shade(t.box(-40, -58, 80, 58, 3), metal, 'vertical')
        t.fill(t.box(-36, -54, 72, 23), pink[0])
        t.fill(t.box(-36, -28, 72, 20), pink[0])
        for y in (-54, -28):
            t.fill(t.box(-34, y, 68, 1), pink[5])
            t.fill(t.box(-34, y + 1, 68, 1), pink[3])
            t.blend(t.box(-36, y + 2, 72, 5), pink[2], .55)
            t.blend(t.box(-36, y + 7, 72, 6), pink[1], .6)
        for y, shelf in ((-33, 0), (-10, 1)):
            t.shade(t.box(-36, y, 72, 5), wood, 'horizontal', base=-.1)
            t.fill(t.box(-36, y, 72, 1), wood[0])
            for k, x in enumerate(range(-30, 34, 12)):
                q = (k + shelf * 2) % 4
                yy = y
                if q == 0:
                    for a in (-4, -2, 0, 2, 4):
                        t.shade(t.line([(x, yy), (x + a, yy - 7), (x + a * 1.7, yy - 12 + abs(a))], 1.6), leaf, 'vertical', dither=0)
                elif q == 1:
                    t.shade(t.ellipse(x, yy - 6, 5.5, 6), leaf, 'sphere')
                    [t.fill(t.box(x + a, yy + b, 2, 2), orange[2]) or t.fill(t.box(x + a, yy + b, 1, 1), orange[5]) for a, b in ((-3, -8), (1, -10), (2, -5), (-2, -4))]
                elif q == 2:
                    t.shade(t.ellipse(x, yy - 3, 6, 4), leaf, 'sphere')
                    t.shade(t.ellipse(x, yy - 6, 4, 4), leaf, 'sphere', base=.12)
                else:
                    t.shade(t.line([(x, yy), (x, yy - 9)], 1.6), leaf, 'vertical')
                    t.shade(t.ellipse(x, yy - 12, 3.6, 3.6), pink, 'sphere')
                    t.fill(t.box(x - 1, yy - 13, 2, 2), yellow[4])
                    t.shade(t.ellipse(x - 3, yy - 4, 2.6, 1.6), leaf, 'sphere')
                    t.shade(t.ellipse(x + 3, yy - 6, 2.6, 1.6), leaf, 'sphere')
        t.shade(t.box(-40, -5, 80, 5), dark, 'horizontal')
        t.blend(t.line([(-30, -52), (-36, -40)], 2), pink[5], .5)
        t.blend(t.line([(28, -52), (14, -32)], 3), pink[5], .25)
    if name == 'radio':
        t.shade(t.line([(33, -36), (33, -56)], 1.6), metal, 'vertical')
        t.fill(t.ellipse(33, -58, 2, 2), orange[3])
        t.shade(t.box(-42, -42, 84, 28, 3), dark, 'horizontal', base=.1)
        screen(-37, -37, 22, 15, 'mint')
        screen(-10, -39, 26, 18, 'blue')
        screen(21, -37, 16, 10, 'orange')
        for k in range(5):
            button(21 + k * 3.4, -22, ('mint', 'yellow', 'orange')[k % 3])
        t.block(-46, -16, 92, 8, 9, wall)
        t.shade(t.box(-42, -8, 12, 8), dark, 'horizontal')
        t.shade(t.box(30, -8, 12, 8), dark, 'horizontal')
        t.fill(t.box(-13, -14, 26, 4, 1), metal[1])
        [t.fill(t.box(-12 + k * 2, -13 + (k % 2), 1, 1), metal[4]) for k in range(12)]
        t.shade(t.ellipse(-34, -13, 4, 3), orange, 'sphere')
        t.shade(t.box(27, -19, 6, 6, 1), yellow, 'vertical')
        t.fill(t.box(33, -17, 2, 3), yellow[2])
        t.fill(t.box(18, -14, 6, 3), wall[5])
    if name == 'telescope':
        for x in (-16, 0, 16):
            t.shade(t.line([(0, -26), (x, -1)], 2.6), wood, 'vertical')
        t.shade(t.box(-7, -31, 14, 8, 2), metal, 'horizontal')
        t.shade(t.ellipse(0, -30, 5, 5), orange, 'sphere')
        a = [(-22, -21), (24, -50)]
        t.shade(t.line(a, 13), yellow, 'horizontal', base=-.1)
        t.shade(t.line([(16, -45), (31, -54)], 17), metal, 'horizontal')
        t.shade(t.line([(29, -53), (32, -55)], 13), blue, 'sphere')
        t.shade(t.line([(-20, -22), (-28, -17)], 8), metal, 'horizontal')
        t.blend(t.line([(-18, -26), (18, -48)], 2), yellow[5], .9)
        t.shade(t.line([(-3, -33), (4, -38)], 14) & t.line([(-1, -34), (2, -36)], 14), orange, 'horizontal')
        t.block(-50, -14, 24, 5, 13, wood)
        t.fill(t.box(-47, -17, 12, 4), wall[5])
        t.fill(t.box(-46, -16, 8, 1), blue[2])
        t.shade(t.ellipse(-31, -16, 3, 4), mint, 'sphere')
        t.shade(t.ellipse(40, -9, 9, 9), blue, 'sphere')
        t.blend(t.ellipse(38, -11, 4, 2.4), leaf[3], .9)
        t.blend(t.ellipse(43, -5, 3, 2), leaf[2], .9)
        t.shade(t.box(34, -1, 12, 3), wood, 'horizontal')
    if name == 'holo':
        t.shade(t.ellipse(0, -12, 44, 11), dark, 'sphere', base=.1)
        t.shade(t.ellipse(0, -14, 42, 9.5), metal, 'horizontal')
        t.shade(t.ellipse(0, -14, 33, 7), dark, 'horizontal', base=-.2)
        t.fill(t.ellipse(0, -14, 21, 4.4), mint[1])
        t.fill(t.ellipse(0, -14, 17, 3.4), mint[3])
        t.fill(t.ellipse(0, -14, 11, 2), mint[5])
        skirt = t.ellipse(0, -8, 38, 12) & (t.Y > t.cy(-10)) & ~t.ellipse(0, -12, 44, 11)
        t.shade(skirt, wall, 'vertical')
        t.shade(skirt & t.box(-40, -4, 80, 2), orange, 'vertical', edge=False)
        for k, c in enumerate(('mint', 'yellow', 'orange', 'mint', 'blue')):
            button(-36 + k * 3 - (0), -13 + k * 1.1, c)
            button(24 + k * 2.6, -8 - k * 1.1, c)
    if name == 'lab':
        t.block(-46, -20, 92, 8, 12, wall)
        t.shade(t.box(-40, -9, 22, 8), metal, 'horizontal')
        t.shade(t.box(18, -9, 22, 8), metal, 'horizontal')
        [t.fill(t.box(x, -6, 6, 1), OUTLINE) for x in (-32, 26)]
        for x, c, w, h in ((-37, 'pink', 5.5, 9), (-24, 'mint', 4, 12), (26, 'yellow', 6, 8)):
            t.shade(t.box(x - 1.5, -16 - h - 6, 3, 8), blue, 'vertical', base=.25)
            t.shade(t.ellipse(x, -17, w, w * .85), RAMPS[c], 'sphere', base=.08)
            t.blend(t.ellipse(x - w * .35, -19, w * .25, w * .3), (255, 255, 255), .8)
        t.shade(t.box(33, -30, 11, 13), wood, 'horizontal')
        [t.shade(t.box(34 + k * 3.3, -35, 2.4, 13), RAMPS[c], 'vertical') for k, c in enumerate(('blue', 'orange', 'mint'))]
        t.shade(t.box(-13, -16, 13, 3, 1), dark, 'horizontal', base=.2)
        t.shade(t.line([(-4, -16), (-3, -22), (-8, -27)], 3), metal, 'vertical')
        t.shade(t.line([(-11, -20), (-6, -30)], 4), metal, 'vertical')
    if name == 'workshop':
        t.block(-46, -19, 92, 8, 11, wood)
        t.shade(t.box(-40, -8, 18, 7), orange, 'horizontal')
        t.shade(t.box(22, -8, 18, 7), orange, 'horizontal')
        [t.fill(t.box(x, -5, 6, 1), yellow[4]) for x in (-34, 28)]
        t.shade(t.box(26, -24, 14, 8, 2), metal, 'horizontal')
        t.shade(t.line([(33, -25), (37, -40)], 4.4), orange, 'vertical')
        t.shade(t.line([(37, -41), (20, -44)], 4), orange, 'horizontal')
        t.shade(t.ellipse(37, -41, 3.6, 3.6), metal, 'sphere')
        t.shade(t.line([(19, -44), (17, -33)], 2.6), metal, 'vertical')
        t.fill(t.box(16, -33, 2, 3), yellow[4])
        t.shade(t.ellipse(15, -18, 9, 4), metal, 'sphere')
        t.shade(t.ellipse(14, -23, 6, 6, 3), blue, 'sphere')
        t.fill(t.box(10, -25, 3, 2), yellow[5])
        t.fill(t.box(15, -25, 3, 2), yellow[5])
        t.shade(t.box(-42, -25, 16, 9, 1), orange, 'horizontal')
        t.shade(t.box(-38, -28, 8, 3), metal, 'horizontal')
        [t.shade(t.line([(x, -14), (x + 6, -18)], 1.8), metal, 'horizontal') for x in (-20, -13)]
    if name == 'printer':
        t.block(-46, -18, 92, 8, 10, wall)
        t.shade(t.box(-38, -7, 76, 6), dark, 'horizontal')
        t.shade(t.box(8, -47, 34, 33, 3), metal, 'vertical')
        t.fill(t.box(12, -42, 26, 23), dark[0])
        t.blend(t.box(12, -42, 26, 8), orange[1], .7)
        t.shade(t.box(12, -22, 26, 3), metal, 'horizontal')
        t.blend(t.line([(15, -40), (13, -30)], 2), metal[5], .5)
        t.shade(t.ellipse(24, -50, 7, 6), pink, 'sphere')
        t.fill(t.ellipse(24, -50, 2.4, 2), dark[0])
        for x, y, c in ((-41, -28, 'orange'), (-30, -26, 'mint'), (-37, -37, 'yellow')):
            t.block(x, y, 11, 4, 8, RAMPS[c])
    t.outline()
    return t


def pod():
    t = Canvas(44, 74, 22, 66)
    t.shade(t.box(-18, -62, 36, 64, 9), RAMPS['wall'], 'vertical')
    t.shade(t.box(-14, -56, 28, 52, 8), RAMPS['dark'], 'vertical', base=-.2)
    t.shade(t.box(-12, -54, 24, 48, 7), RAMPS['orange'], 'vertical', base=-.3, span=.75)
    for y in range(-48, -8, 7):
        t.blend(t.box(-12, y, 24, 1), RAMPS['orange'][0], .6)
    t.shade(t.box(-9, -48, 18, 10, 3), RAMPS['wall'], 'sphere')
    t.shade(t.box(-18, -4, 36, 6, 2), RAMPS['metal'], 'horizontal')
    t.fill(t.box(-3, -60, 6, 2), RAMPS['mint'][3])
    t.outline()
    return t


def glass():
    t = Canvas(44, 74, 22, 66)
    m = t.box(-13, -55, 26, 50, 7)
    t.a[m] = (*RAMPS['blue'][4], 46)
    t.a[t.line([(-9, -30), (3, -52)], 4) & m] = (*RAMPS['blue'][5], 105)
    t.a[t.line([(-3, -26), (9, -48)], 1) & m] = (*RAMPS['blue'][5], 120)
    t.a[t.box(-12, -27, 24, 20, 3)] = (0, 0, 0, 0)
    t.shade(t.box(-12, -27, 24, 21, 3), RAMPS['mint'], 'sphere')
    [t.blend(t.box(-12, y, 24, 2), RAMPS['mint'][4], .7) for y in (-24, -16)]
    t.shade(t.box(-12, -27, 24, 4, 1), RAMPS['wall'], 'horizontal')
    return t


def props():
    items = {}
    t = Canvas(130, 70, 65, 35)
    d = t.ellipse(0, 0, 60, 27)
    t.shade(d, RAMPS['orange'], 'flat', base=-.2, dither=0)
    t.fill(t.ellipse(0, 0, 55, 24.5), RAMPS['wall'][3])
    t.fill(t.ellipse(0, 0, 51, 22.5), RAMPS['pink'][1])
    t.fill(t.ellipse(0, 0, 38, 16.5), RAMPS['orange'][2])
    t.fill(t.ellipse(0, 0, 24, 10), RAMPS['yellow'][2])
    t.blend(d & ((t.X + t.Y * 2) % 4 == 0), (30, 15, 50), .22)
    t.outline()
    items['rug'] = t
    t = Canvas(70, 50, 35, 40)
    t.shade(t.ellipse(0, -8, 26, 9), RAMPS['wood'], 'sphere', base=-.2)
    t.shade(t.ellipse(0, -11, 26, 8.5), RAMPS['wood'], 'horizontal', base=.1)
    t.block(-17, -17, 17, 9, 2, RAMPS['mint'])
    [t.fill(t.box(-16 + (k % 4) * 4, -16 + (k // 4) * 3, 2, 2), RAMPS[('wall', 'orange')[k % 2]][4]) for k in range(11)]
    t.shade(t.ellipse(12, -13, 5, 5), RAMPS['orange'], 'sphere')
    [t.shade(t.line([(12, -17), (12 + a, -30 + abs(a) * .9)], 2.4), RAMPS['leaf'], 'vertical') for a in (-9, 9, -5, 5, 0)]
    t.outline()
    items['table'] = t
    t = Canvas(34, 28, 17, 22)
    t.shade(t.ellipse(0, -6, 13, 8, 2.6), RAMPS['pink'], 'sphere')
    t.blend(t.ellipse(0, -11, 9, 3), RAMPS['pink'][5], .3)
    t.fill(t.box(-1, -13, 2, 2), RAMPS['pink'][1])
    t.outline()
    items['beanbag'] = t
    t = Canvas(50, 84, 25, 76)
    t.shade(t.box(-9, -16, 18, 16, 3), RAMPS['wall'], 'sphere')
    t.shade(t.box(-10, -18, 20, 4, 1), RAMPS['orange'], 'horizontal')
    for a, b in ((-16, -40), (15, -44), (-9, -56), (8, -60), (-18, -28), (18, -30), (0, -50)):
        t.shade(t.line([(0, -17), (a * .4, b * .7)], 1.6), RAMPS['leaf'], 'vertical')
        t.shade(t.ellipse(a, b, 7, 5), RAMPS['leaf'], 'sphere')
        t.blend(t.line([(a - 5, b + 1), (a + 5, b - 1)], 1), RAMPS['leaf'][1], .8)
    t.outline()
    items['plant'] = t
    t = Canvas(26, 16, 13, 12)
    t.shade(t.ellipse(0, -4, 10, 5), RAMPS['wall'], 'sphere')
    t.shade(t.ellipse(0, -6, 6, 2.4), RAMPS['metal'], 'horizontal')
    t.fill(t.box(-6, -4, 2, 2), RAMPS['mint'][3])
    t.fill(t.box(-2, -3, 2, 2), RAMPS['mint'][3])
    t.outline()
    items['vacuum'] = t
    t = Canvas(54, 40, 27, 34)
    t.block(-22, -20, 26, 7, 13, RAMPS['blue'])
    t.fill(t.box(-12, -20, 6, 20), RAMPS['wall'][4])
    t.block(2, -14, 18, 5, 9, RAMPS['orange'])
    t.fill(t.box(9, -14, 4, 14), RAMPS['wall'][4])
    t.outline()
    items['crates'] = t
    return items


def console():
    t = Canvas(W, 136, OX, 36)
    X, Y = t.X - OX, t.Y - 36
    top = 26 - 20 * ((X - 341) / 341.) ** 2 * (np.abs(X - 341) < 341) - 20 * (np.abs(X - 341) >= 341)
    top = np.floor(top)
    body = Y >= top
    depth = Y - top
    tones = np.array(RAMPS['wall'])
    i = np.clip(np.floor(4.9 - depth / 9 + (BAYER4[t.Y % 4, t.X % 4] - .5) * .5), 1, 4).astype(int)
    t.a[body, :3] = tones[i][body]
    t.a[body, 3] = 255
    for a, b, c in ((-1, 0, OUTLINE), (0, 1, RAMPS['wall'][5]), (1, 3, RAMPS['wall'][4]), (27, 28, RAMPS['wall'][1]), (28, 31, RAMPS['orange'][3]), (31, 33, RAMPS['orange'][2]), (33, 35, RAMPS['pink'][1]), (35, 36, OUTLINE)):
        t.fill((depth >= a) & (depth < b), c)
    lower = depth >= 36
    i = np.clip(np.floor(3 - (depth - 36) / 16 + (BAYER4[t.Y % 4, t.X % 4] - .5) * .4), 0, 3).astype(int)
    t.a[lower, :3] = np.array(RAMPS['dark'])[i][lower]
    for x in range(-70, 760, 58):
        t.blend(t.box(x, 0, 1, 100) & (depth > 36), OUTLINE, .8)
        t.blend(t.box(x + 1, 0, 1, 100) & (depth > 36), RAMPS['dark'][4], .5)

    def top_at(x):
        return 26 - 20 * ((x - 341) / 341) ** 2

    for n, x in enumerate((26, 34, 42, 100, 108, 116, 196)):
        y = top_at(x) + 9
        t.shade(t.box(x, y, 6, 7, 1), RAMPS[('orange', 'mint', 'yellow', 'blue')[n % 4]], 'horizontal')
        t.fill(t.box(x, y + 7, 6, 1), OUTLINE)
    for n, x in enumerate(range(236, 446, 15)):
        t.shade(t.ellipse(x, 40, 3.4, 3), RAMPS['metal'], 'sphere')
        t.fill(t.box(x, 38, 1, 2), OUTLINE)
    # Mug
    x = 74
    y = top_at(x) + 12
    t.shade(t.box(x - 7, y - 16, 12, 15, 2), RAMPS['mint'], 'vertical')
    t.shade(t.line([(x + 5, y - 13), (x + 9, y - 11), (x + 9, y - 6), (x + 5, y - 4)], 2), RAMPS['mint'], 'vertical')
    t.fill(t.ellipse(x - 1, y - 15, 4.4, 1.4), RAMPS['wood'][0])
    t.fill(t.box(x - 7, y - 1, 12, 1), OUTLINE)
    # Cactus
    x = 14
    y = top_at(x) + 6
    t.shade(t.box(x - 7, y - 10, 13, 10, 2), RAMPS['orange'], 'sphere')
    t.shade(t.ellipse(x, y - 19, 6, 10), RAMPS['leaf'], 'sphere')
    t.shade(t.ellipse(x + 7, y - 20, 3, 5), RAMPS['leaf'], 'sphere')
    [t.fill(t.box(x + a, y + b, 1, 1), RAMPS['wall'][5]) for a, b in ((-3, -24), (1, -20), (-2, -15), (3, -25), (2, -13))]
    t.shade(t.ellipse(x, y - 29, 3, 2), RAMPS['pink'], 'sphere')
    return t


def planet():
    t = Canvas(150, 110, 75, 55)
    back_ring = t.ellipse(0, 0, 72, 15) & ~t.ellipse(0, 0, 55, 9.5)
    t.shade(back_ring, RAMPS['wall'], 'vertical', dither=.8)
    t.blend(back_ring & ~t.ellipse(0, 0, 63, 12), RAMPS['pink'][1], .5)
    globe = t.ellipse(0, 0, 44, 44)
    t.shade(globe, RAMPS['orange'], 'sphere', dither=1.1)
    for y, h, c in ((-30, 5, 4), (-16, 8, 1), (-2, 4, 4), (9, 9, 1), (25, 5, 2)):
        t.blend(globe & (np.abs(t.Y + .5 - t.cy(y) - 3 * np.sin(t.X / 9 + y)) < h / 2), RAMPS['orange'][c], .45)
    t.blend(globe & ~t.ellipse(-9, -8, 46, 46), RAMPS['dark'][0], .55)
    t.shade(t.ellipse(18, -14, 6, 4), RAMPS['yellow'], 'sphere', edge=False)
    front_ring = back_ring & (t.Y >= 55)
    t.shade(front_ring, RAMPS['wall'], 'vertical', edge=False, dither=.8)
    t.blend(front_ring & ~t.ellipse(0, 0, 63, 12), RAMPS['pink'][1], .5)
    return t


def build(out):
    """Writes every ship PNG into the folder `out`."""
    pictures = {'planet': planet(), 'backdrop': backdrop()}
    for name in ('engine', 'garden', 'radio', 'telescope', 'holo', 'lab', 'workshop', 'printer'):
        pictures[name] = station(name)
    pictures.update(pod=pod(), glass=glass(), console=console(), **props())
    for name, canvas in pictures.items():
        canvas.image().save(out / f'{name}.png', optimize=True)
