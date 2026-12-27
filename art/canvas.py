"""Pixel drawing tools: shape mask + tone ladder + a single light direction (top left). No ready-made art."""
import colorsys
import numpy as np
from PIL import Image, ImageDraw

OUTLINE = (28, 20, 51)
BAYER4 = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16.0


def rgb(code):
    code = code.lstrip('#')
    return tuple(int(code[i:i + 2], 16) for i in (0, 2, 4))


def ramp(*codes):
    return [rgb(code) for code in codes]


RAMPS = dict(
    wall=ramp('4a3a63', '7a5f7e', 'ad8790', 'd9b79f', 'f2dcb4', 'fff3d2'),
    floor=ramp('2b1a38', '3d2647', '523454', '6c4760', '8b5e6c', 'ae7f7e'),
    metal=ramp('26244a', '3f4169', '626c91', '93a3bf', 'c6d6e0', 'f2fbf7'),
    dark=ramp('17122e', '221b41', '302753', '423768', '5b4f86', '8074ab'),
    orange=ramp('5e1f3c', '96323f', 'd0523a', 'f48140', 'ffb25e', 'ffdf9a'),
    mint=ramp('123c4e', '1b6b6d', '2f9f86', '69d39f', 'b4f5bd', 'eaffdf'),
    yellow=ramp('6b3423', 'a85c26', 'dd922f', 'ffc53d', 'ffe27a', 'fff7c4'),
    leaf=ramp('16374a', '1f5b4d', '2f8a4e', '62b94f', 'a8de62', 'e0f79a'),
    pink=ramp('5a2050', '8f3064', 'cf4f7d', 'f2809a', 'ffb5b5', 'ffe1d6'),
    blue=ramp('1b2560', '27419a', '3a6fd0', '5fa4ee', '9fd6fb', 'dff6ff'),
    wood=ramp('3d1f33', '6b3738', '9a5b43', 'c98656', 'eab678', 'ffdfa6'),
)


def colour_ramp(code):
    r, g, b = [v / 255 for v in rgb(code)]
    hue, lightness, saturation = colorsys.rgb_to_hls(r, g, b)
    tones = []
    for light_step, hue_step in ((-.27, .06), (-.17, .04), (-.07, .015), (.03, 0), (.15, -.02), (.29, -.04)):
        warm = hue < .17 or hue > .92
        shifted = (hue + (-hue_step if warm else hue_step)) % 1
        level = min(.95, max(.1, lightness * .8 + .1 + light_step))
        tones.append(tuple(int(255 * v) for v in colorsys.hls_to_rgb(shifted, level, min(1, saturation * (.95 if light_step < .1 else 1)))))
    return tones


class Canvas:
    def __init__(self, w, h, ox=0, oy=0, k=1):
        self.w, self.h, self.ox, self.oy, self.k = w, h, ox, oy, k
        self.a = np.zeros((h, w, 4), np.uint8)
        self.Y, self.X = np.mgrid[0:h, 0:w]

    # Unit coordinates: x*k+ox. Masks are sampled at pixel centres, with no anti-aliasing.
    def cx(self, x):
        return x * self.k + self.ox

    def cy(self, y):
        return y * self.k + self.oy

    def ellipse(self, x, y, rx, ry, power=2):
        return (np.abs((self.X + .5 - self.cx(x)) / (rx * self.k)) ** power + np.abs((self.Y + .5 - self.cy(y)) / (ry * self.k)) ** power) <= 1

    def box(self, x, y, w, h, radius=0):
        x0, y0, x1, y1 = [round(v) for v in (self.cx(x), self.cy(y), self.cx(x + w), self.cy(y + h))]
        mask = (self.X >= x0) & (self.X < x1) & (self.Y >= y0) & (self.Y < y1)
        radius = radius * self.k
        if radius >= 1:
            dx = np.maximum(np.maximum(x0 + radius - self.X - .5, self.X + .5 - (x1 - radius)), 0)
            dy = np.maximum(np.maximum(y0 + radius - self.Y - .5, self.Y + .5 - (y1 - radius)), 0)
            mask &= dx * dx + dy * dy <= radius * radius + .3
        return mask

    def polygon(self, pts):
        image = Image.new('1', (self.w, self.h))
        ImageDraw.Draw(image).polygon([(round(self.cx(x)), round(self.cy(y))) for x, y in pts], fill=1)
        return np.array(image)

    def line(self, pts, width=1):
        image = Image.new('1', (self.w, self.h))
        draw = ImageDraw.Draw(image)
        points = [(round(self.cx(x)), round(self.cy(y))) for x, y in pts]
        width = max(1, round(width * self.k))
        draw.line(points, fill=1, width=width)
        if width > 2:
            for x, y in points:
                draw.ellipse((x - width / 2, y - width / 2, x + width / 2 - 1, y + width / 2 - 1), fill=1)
        return np.array(image)

    def fill(self, mask, colour, alpha=255):
        self.a[mask] = (*colour, alpha)

    def blend(self, mask, colour, opacity):
        mask = mask & (self.a[..., 3] > 0)
        self.a[mask, :3] = (self.a[mask, :3] * (1 - opacity) + np.array(colour) * opacity).astype(np.uint8)

    def shade(self, m, ramp, form='sphere', edge=True, base=0., span=1., dither=.35, bounds=None):
        """Shades a mask by its shape; with edge=True a dark line separates it from the part below."""
        if not m.any():
            return
        ys, xs = np.where(m)
        x0, x1, y0, y1 = bounds or (xs.min(), xs.max() + 1, ys.min(), ys.max() + 1)
        u = (self.X + .5 - (x0 + x1) / 2) / max(1, (x1 - x0) / 2)
        v = (self.Y + .5 - (y0 + y1) / 2) / max(1, (y1 - y0) / 2)
        if form == 'sphere':
            z = np.sqrt(np.clip(1.15 - u * u * .8 - v * v * .8, 0, 1))
            light = -u * .42 - v * .62 + z * .66
        elif form == 'vertical':
            light = .62 - u * .5 - v * .12
        elif form == 'horizontal':
            light = .55 - v * .55 - u * .08
        else:
            light = np.full(m.shape, .6)
        light = np.clip(base + np.clip(light, 0, .999) * span, 0, .999)
        levels = len(ramp)
        index = np.clip(np.floor(light * levels + (BAYER4[self.Y % 4, self.X % 4] - .5) * dither), 0, levels - 1).astype(int)
        if edge:
            grown = m.copy()
            grown[1:] |= m[:-1]
            grown[:-1] |= m[1:]
            grown[:, 1:] |= m[:, :-1]
            grown[:, :-1] |= m[:, 1:]
            self.a[grown & ~m & (self.a[..., 3] > 0)] = (*ramp[0], 255)
        self.a[m, :3] = np.array(ramp)[index][m]
        self.a[m, 3] = 255

    def outline(self, colour=OUTLINE):
        solid = self.a[..., 3] > 0
        grown = np.zeros_like(solid)
        grown[1:] |= solid[:-1]
        grown[:-1] |= solid[1:]
        grown[:, 1:] |= solid[:, :-1]
        grown[:, :-1] |= solid[:, 1:]
        self.a[grown & ~solid] = (*colour, 255)

    def image(self):
        return Image.fromarray(self.a, 'RGBA')

    # A box seen slightly from above: light top face, darker front face
    def block(self, x, y, w, top, front, ramp, radius=0):
        self.shade(self.box(x, y, w, top, radius), ramp, 'flat', base=.18, dither=0)
        self.shade(self.box(x, y + top, w, front), ramp, 'horizontal', edge=False, base=-.12, span=.8, dither=.2)
        self.fill(self.box(x, y + top, w, 1), ramp[-1])
        self.fill(self.box(x, y + top + front - 1, w, 1), ramp[0])
        self.fill(self.box(x + w - 1, y + top, 1, front), ramp[1])
        self.fill(self.box(x, y, w, 1), ramp[-2])
