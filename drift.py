"""
DRIFT 3D  -  a pseudo-3D drift game in pure Python (single file).

Install:  pip install pygame
Run:      python drift.py

Menu      UP/DOWN + ENTER, or just use the mouse
Garage    LEFT/RIGHT = car,  UP/DOWN = paint,  ENTER = select

In game
    W / UP             gas
    S / DOWN           brake / reverse
    A D / LEFT RIGHT   steer
    SPACE              handbrake (this is what makes you drift!)
    P                  toggle autopilot (it avoids traffic)
    R                  restart run
    ESC                pause menu
    M                  mute / unmute sound
    F                  show FPS        F11  fullscreen

New in this version
    * Synthesized music + engine / tyre / crash sound effects (no files needed;
      the music is generated once and cached as drift_music_*.wav)
    * Traffic: cars, vans and bikes, same-way and oncoming
    * Crash effects: sparks, debris, smoke, slow-mo, screen shake, damage
    * Road that randomly changes between 4 lanes and 2 lanes
    * Day / night cycle with sun, moon, stars, clouds and street lights
    * Faster renderer + adaptive detail to keep CPU usage low

Progress (high scores, selected car, saved game) is stored in
drift_data.json next to this file.
"""
import array
import json
import math
import os
import random
import sys
import threading
import time
import wave
from collections import deque
from operator import itemgetter
from pathlib import Path

import pygame

W, H = 600, 900
FPS = 60
TAU = math.tau

# ---- camera / projection constants -----------------------------------------
HOR = 330            # horizon line (screen y)
F0 = 540.0           # focal length
CH = 175.0           # camera height above the ground
NEAR = 45.0
FAR = 1700.0
FOG0 = 500.0
CAR_SCALE = 1.5      # visual size of the car model (physics unchanged)
DAY_LEN = 170.0      # seconds for one full day/night cycle
START_TOD = 0.86     # the run starts at dusk
NLV = int(FAR / 16) + 2
GROUND_FAR = 640.0   # ground stripes beyond this are left to the background

HERE = Path(__file__).resolve().parent
SAVE_FILE = HERE / "drift_data.json"

QUALITY = [
    dict(name="HIGH", ahead=130, tree_step=2, smoke=70, skids=520, traffic=12, parts=160, vig=True),
    dict(name="MEDIUM", ahead=95, tree_step=3, smoke=40, skids=320, traffic=8, parts=90, vig=True),
    dict(name="LOW", ahead=65, tree_step=5, smoke=18, skids=160, traffic=5, parts=40, vig=False),
]

# ----------------------------------------------------------------------------
# Cars
# ----------------------------------------------------------------------------
CARS = [
    dict(name="FALCON", tag="Balanced all-rounder",
         power=520, drag=0.90, grip=7.0, hb=1.8, steer=1.00,
         L=52, Wd=25, bh=9, cab=(-14, 10, 9), wing=False,
         stats=(0.70, 0.70, 0.70, 0.65, 0.60)),
    dict(name="VIPER", tag="Brutal top speed",
         power=640, drag=0.85, grip=6.0, hb=1.5, steer=0.95,
         L=58, Wd=27, bh=7, cab=(-8, 8, 7), wing=True,
         stats=(0.95, 0.90, 0.55, 0.55, 0.70)),
    dict(name="DRIFTER", tag="Born to slide",
         power=480, drag=0.90, grip=5.2, hb=1.3, steer=1.10,
         L=50, Wd=23, bh=10, cab=(-16, 8, 10), wing=True,
         stats=(0.62, 0.60, 0.45, 0.85, 0.95)),
    dict(name="BRUTE", tag="Heavy and stable",
         power=440, drag=0.80, grip=9.0, hb=2.4, steer=0.90,
         L=56, Wd=30, bh=13, cab=(-18, 14, 12), wing=False,
         stats=(0.65, 0.55, 0.95, 0.45, 0.30)),
    dict(name="COMET", tag="Light and agile",
         power=560, drag=0.95, grip=7.5, hb=2.0, steer=1.25,
         L=46, Wd=22, bh=9, cab=(-12, 10, 9), wing=False,
         stats=(0.75, 0.80, 0.72, 0.95, 0.70)),
]
STAT_NAMES = ("SPEED", "ACCEL", "GRIP", "HANDLING", "DRIFT")

PAINTS = [
    ("ICE", (226, 240, 248), (40, 220, 255)),
    ("CRIMSON", (232, 52, 82), (255, 225, 232)),
    ("SUNSET", (255, 142, 52), (70, 40, 130)),
    ("MINT", (60, 220, 162), (20, 40, 72)),
    ("VIOLET", (152, 92, 255), (255, 120, 222)),
    ("GOLD", (246, 202, 62), (30, 30, 42)),
    ("NIGHT", (44, 44, 66), (255, 60, 142)),
]

# traffic vehicle types (units are the same as the player's cars)
CAR_TYPES = [
    dict(name="sedan", kind="car", L=50, Wd=24, bh=9, cab=(-12, 10, 9), wing=False, m=1.0),
    dict(name="hatch", kind="car", L=44, Wd=23, bh=9, cab=(-8, 12, 10), wing=False, m=0.9),
    dict(name="van", kind="car", L=58, Wd=27, bh=17, cab=(-20, 18, 10), wing=False, m=1.8),
    dict(name="coupe", kind="car", L=48, Wd=24, bh=7, cab=(-8, 8, 7), wing=True, m=0.95),
]
BIKE_TYPE = dict(name="bike", kind="bike", L=34, Wd=8, m=0.35)
TRAFFIC_PAINTS = [
    ((220, 220, 228), (70, 70, 92)), ((90, 104, 224), (250, 250, 255)),
    ((236, 200, 60), (30, 30, 36)), ((72, 72, 84), (255, 96, 96)),
    ((72, 206, 128), (250, 250, 255)), ((214, 72, 72), (240, 240, 244)),
    ((242, 134, 52), (40, 40, 64)), ((150, 90, 220), (255, 200, 240)),
]

PINKS = [(214, 120, 170), (196, 104, 160), (232, 150, 190)]
PURPLES = [(54, 46, 112), (66, 54, 128), (44, 36, 92)]
VEGC = (52, 150, 96)
SHADE = {"top": 1.0, "front": 0.86, "back": 0.70, "left": 0.78, "right": 0.78}


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def clamp(v, a, b):
    return a if v < a else b if v > b else v


def mix(c1, c2, t):
    return (int(c1[0] + (c2[0] - c1[0]) * t),
            int(c1[1] + (c2[1] - c1[1]) * t),
            int(c1[2] + (c2[2] - c1[2]) * t))


def scale_col(c, k):
    return (min(255, int(c[0] * k)), min(255, int(c[1] * k)), min(255, int(c[2] * k)))


def fog_mix(c, f, fog):
    t = (f - FOG0) / (FAR - FOG0)
    if t <= 0:
        return c
    if t > 1:
        t = 1
    return (int(c[0] + (fog[0] - c[0]) * t),
            int(c[1] + (fog[1] - c[1]) * t),
            int(c[2] + (fog[2] - c[2]) * t))


def arc_poly(cx, cy, r0, r1, a0, a1, steps=3):
    outer, inner = [], []
    for k in range(steps + 1):
        a = a0 + (a1 - a0) * k / steps
        outer.append((cx + math.cos(a) * r1, cy + math.sin(a) * r1))
        inner.append((cx + math.cos(a) * r0, cy + math.sin(a) * r0))
    return outer + inner[::-1]


def lerpv(a, b, t):
    if isinstance(a, (int, float)):
        return a + (b - a) * t
    return tuple(lerpv(x, y, t) for x, y in zip(a, b))


def obb_sat(ax, ay, aa, ahl, ahw, bx, by, ba, bhl, bhw):
    """Separating-axis test for two oriented rectangles.
    Returns (depth, nx, ny) with the normal pointing from A to B, or None."""
    ca, sa = math.cos(aa), math.sin(aa)
    cb, sb = math.cos(ba), math.sin(ba)
    dx, dy = bx - ax, by - ay
    best, bn = 1e9, None
    for nx, ny in ((ca, sa), (-sa, ca), (cb, sb), (-sb, cb)):
        ra = ahl * abs(nx * ca + ny * sa) + ahw * abs(-nx * sa + ny * ca)
        rb = bhl * abs(nx * cb + ny * sb) + bhw * abs(-nx * sb + ny * cb)
        dist = dx * nx + dy * ny
        ov = ra + rb - abs(dist)
        if ov <= 0:
            return None
        if ov < best:
            best = ov
            bn = (nx, ny) if dist >= 0 else (-nx, -ny)
    return best, bn[0], bn[1]


# ----------------------------------------------------------------------------
# Environment: day / night cycle (colour themes interpolated between keyframes)
# ----------------------------------------------------------------------------
def _K(sky, hz, fog, g, a, cu, dash, yel, mount, light, nt, veg, stars, cloud):
    return dict(sky=sky, hz=hz, fog=fog, g=g, a=a, cu=cu, dash=dash, yel=yel,
                mount=mount, light=light, nt=nt, veg=veg, stars=stars, cloud=cloud)


K_DUSK = _K(((10, 6, 36), (52, 20, 96), (150, 50, 140), (255, 120, 140)),
            (120, 60, 140), (176, 84, 150),
            ((44, 32, 84), (50, 38, 94)), ((58, 50, 84), (64, 55, 92)),
            ((236, 84, 96), (245, 240, 242)), (214, 190, 140), (236, 190, 80),
            ((120, 58, 140), (92, 44, 122), (62, 32, 98)), 1.0, 0.45, 0.0, 0.3, 0.35)
K_NIGHT = _K(((2, 2, 14), (8, 6, 34), (22, 12, 60), (48, 22, 88)),
             (34, 18, 70), (34, 18, 72),
             ((16, 12, 38), (19, 14, 44)), ((26, 24, 44), (30, 27, 50)),
             ((150, 50, 70), (190, 186, 206)), (170, 160, 120), (190, 150, 50),
             ((34, 20, 70), (26, 14, 54), (18, 10, 40)), 0.42, 1.0, 0.0, 1.0, 0.0)
K_DAWN = _K(((44, 44, 120), (150, 100, 170), (255, 150, 150), (255, 205, 140)),
            (200, 120, 150), (232, 158, 166),
            ((70, 60, 100), (78, 66, 108)), ((84, 76, 104), (90, 81, 112)),
            ((236, 84, 96), (245, 240, 242)), (224, 200, 150), (240, 200, 90),
            ((150, 100, 150), (120, 80, 130), (90, 60, 110)), 0.85, 0.3, 0.35, 0.0, 0.6)
K_DAY = _K(((38, 108, 208), (86, 158, 236), (150, 200, 246), (216, 236, 252)),
           (170, 205, 225), (205, 226, 242),
           ((66, 142, 92), (72, 152, 100)), ((88, 90, 100), (94, 96, 106)),
           ((236, 84, 96), (250, 250, 250)), (240, 232, 196), (245, 200, 70),
           ((116, 138, 178), (92, 118, 156), (70, 100, 134)), 1.0, 0.0, 1.0, 0.0, 1.0)
KEYFRAMES = [(0.00, K_NIGHT), (0.22, K_NIGHT), (0.34, K_DAWN), (0.46, K_DAY),
             (0.74, K_DAY), (START_TOD, K_DUSK), (0.97, K_NIGHT), (1.0, K_NIGHT)]


class Env:
    NB = 180

    def __init__(self, tod=START_TOD, fixed=False):
        self.tod = tod % 1.0
        self.fixed = fixed
        self.bucket = -1
        self.bg = None
        self.bgb = -2
        self.refresh()

    def refresh(self):
        b = int(self.tod * self.NB)
        if b == self.bucket:
            return False
        self.bucket = b
        self.build()
        return True

    def advance(self, dt):
        if self.fixed:
            return False
        self.tod = (self.tod + dt / DAY_LEN) % 1.0
        return self.refresh()

    def set(self, tod):
        self.tod = tod % 1.0
        self.bucket = -1
        self.refresh()

    def build(self):
        tod = self.tod
        ks = KEYFRAMES
        j = 0
        for j in range(len(ks) - 1):
            if ks[j][0] <= tod <= ks[j + 1][0]:
                break
        t0, k0 = ks[j]
        t1, k1 = ks[j + 1]
        u = 0.0 if t1 == t0 else (tod - t0) / (t1 - t0)
        u = u * u * (3 - 2 * u)
        th = {k: lerpv(k0[k], k1[k], u) for k in k0}

        def C(c):
            return (int(c[0]), int(c[1]), int(c[2]))
        self.sky = [C(c) for c in th["sky"]]
        self.hz, self.fogcol = C(th["hz"]), C(th["fog"])
        self.g = [C(c) for c in th["g"]]
        self.a = [C(c) for c in th["a"]]
        self.cu = [C(c) for c in th["cu"]]
        self.dash, self.yel = C(th["dash"]), C(th["yel"])
        self.mount = [C(c) for c in th["mount"]]
        self.light, self.nt, self.veg = th["light"], th["nt"], th["veg"]
        self.stars, self.cloud = th["stars"], th["cloud"]
        self.objk = 0.30 + 0.70 * self.light
        self.treek = 0.18 + 0.82 * self.light
        self.night_lvl = 0 if self.nt < 0.4 else 1 if self.nt < 0.65 else 2 if self.nt < 0.9 else 3
        self.fl = [None] * NLV
        self.tc = {}

    def fg(self, c, f):
        return fog_mix(c, f, self.fogcol)

    def lut(self, lv):
        e = self.fl[lv]
        if e is None:
            f = lv * 16 + 8
            fm, fc = fog_mix, self.fogcol
            e = self.fl[lv] = (fm(self.g[0], f, fc), fm(self.g[1], f, fc),
                               fm(self.cu[0], f, fc), fm(self.cu[1], f, fc),
                               fm(self.a[0], f, fc), fm(self.a[1], f, fc),
                               fm(self.dash, f, fc), fm(self.yel, f, fc))
        return e

    def tree(self, col):
        r = self.tc.get(col)
        if r is None:
            r = self.tc[col] = scale_col(mix(col, VEGC, self.veg), self.treek)
        return r

    @property
    def label(self):
        t = self.tod
        if self.nt > 0.8:
            return "NIGHT"
        if 0.26 <= t < 0.44:
            return "DAWN"
        if 0.78 <= t < 0.97:
            return "DUSK"
        return "DAY" if 0.44 <= t < 0.78 else "NIGHT"

    def sun_y(self):
        u = (self.tod - 0.28) / 0.70
        if 0.0 <= u <= 1.0:
            return HOR + 110 - math.sin(math.pi * u) * 380
        return None

    def moon_y(self):
        u = ((self.tod - 0.88) % 1.0) / 0.40
        if u <= 1.0:
            return HOR + 60 - math.sin(math.pi * u) * (HOR + 60 - 90)
        return None


# ----------------------------------------------------------------------------
# Persistent data (high scores, selected car, saved run, sound)
# ----------------------------------------------------------------------------
class Store:
    def __init__(self):
        self.data = {"scores": [], "car": 0, "paint": 0, "quality": 0, "sound": True, "save": None}
        self.last_rank = None
        self.load()

    def load(self):
        try:
            with open(SAVE_FILE, "r", encoding="utf-8") as fh:
                d = json.load(fh)
            if isinstance(d, dict):
                self.data.update({k: d[k] for k in self.data if k in d})
        except Exception:
            pass
        self.data["car"] = int(clamp(self.data["car"], 0, len(CARS) - 1))
        self.data["paint"] = int(clamp(self.data["paint"], 0, len(PAINTS) - 1))
        self.data["quality"] = int(clamp(self.data["quality"], 0, len(QUALITY) - 1))
        self.data["sound"] = bool(self.data["sound"])
        if not isinstance(self.data["scores"], list):
            self.data["scores"] = []

    def save(self):
        try:
            tmp = SAVE_FILE.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh)
            os.replace(tmp, SAVE_FILE)
        except Exception:
            pass

    @property
    def best(self):
        s = self.data["scores"]
        return int(s[0]["score"]) if s else 0

    def has_save(self):
        return isinstance(self.data.get("save"), dict)

    def set_save(self, snap):
        self.data["save"] = snap
        self.save()

    def clear_save(self):
        self.data["save"] = None
        self.save()

    def add_score(self, score, car, dist_m, chain):
        score = int(score)
        self.last_rank = None
        if score < 10:
            return None
        entry = {"score": score, "car": car, "dist": int(dist_m),
                 "chain": int(chain), "date": time.strftime("%Y-%m-%d")}
        sc = self.data["scores"]
        sc.append(entry)
        sc.sort(key=lambda e: -e["score"])
        del sc[10:]
        self.save()
        if entry in sc:
            self.last_rank = sc.index(entry) + 1
        return self.last_rank


# ----------------------------------------------------------------------------
# Audio: everything is synthesized in code (no asset files).
# The music loop is rendered once in a background thread and cached to a .wav
# next to this script; sound effects are tiny and rendered at start-up.
# ----------------------------------------------------------------------------
class Audio:
    ENG_F0 = (35, 50, 70, 95, 130, 170)       # engine loop pitches (multiples of 5 Hz)

    def __init__(self, on=True):
        self.on = on
        self.ok = False
        self.rate = 22050
        self.chans = 1
        self.snd = {}
        self.engine = []
        self.eng_ch = []
        self.music = None
        self.music_ready = False
        self.m_started = False
        self.mv = 0.0
        self.loops_on = False
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(22050, -16, 1, 512)
            self.rate, fmt, self.chans = pygame.mixer.get_init()
            if fmt != -16:
                return
            pygame.mixer.set_num_channels(24)
            pygame.mixer.set_reserved(10)
            self.mch = pygame.mixer.Channel(0)
            self.build_sfx()
            self.ok = True
            threading.Thread(target=self.build_music, daemon=True).start()
        except Exception:
            self.ok = False

    # -- tiny synth toolbox ------------------------------------------------------
    def mk(self, buf, vol=1.0):
        a = array.array("h", [int(max(-1.0, min(1.0, v)) * 32000) for v in buf])
        if self.chans == 2:
            st = array.array("h", [0]) * (len(a) * 2)
            st[0::2] = a
            st[1::2] = a
            a = st
        s = pygame.mixer.Sound(buffer=a.tobytes())
        s.set_volume(vol)
        return s

    def sweep(self, f0, f1, dur, shape=0, vol=0.5, decay=3.0, atk=0.004):
        r = self.rate
        n = int(r * dur)
        out = [0.0] * n
        ph = 0.0
        sin = math.sin
        exp = math.exp
        for i in range(n):
            t = i / n
            ph += TAU * (f0 + (f1 - f0) * t) / r
            if shape == 0:
                v = sin(ph)
            elif shape == 1:
                v = 0.6 if sin(ph) > 0 else -0.6
            else:
                v = (ph / TAU) % 1.0 * 2 - 1
            out[i] = v * vol * min(1.0, i / (r * atk)) * exp(-decay * t)
        return out

    def noise(self, dur, lp=0.2, decay=3.0, vol=0.6, atk=0.002, hp=0.0):
        r = self.rate
        n = int(r * dur)
        out = [0.0] * n
        y = z = 0.0
        rnd = random.random
        exp = math.exp
        for i in range(n):
            y += lp * (rnd() * 2 - 1 - y)
            z += hp * (y - z) if hp else 0.0
            v = y - z if hp else y
            out[i] = v * vol * min(1.0, i / (r * atk)) * exp(-decay * i / n)
        return out

    @staticmethod
    def mixb(*bufs):
        n = max(len(b) for b in bufs)
        out = [0.0] * n
        for b in bufs:
            for i, v in enumerate(b):
                out[i] += v
        return out

    @staticmethod
    def cat(*bufs):
        out = []
        for b in bufs:
            out.extend(b)
        return out

    def fade_ends(self, buf, ms=8):
        k = int(self.rate * ms / 1000)
        for i in range(min(k, len(buf) // 2)):
            g = i / k
            buf[i] *= g
            buf[-1 - i] *= g
        return buf

    # -- sound effects -------------------------------------------------------------
    def build_sfx(self):
        S, mk, sw, nz = self.snd, self.mk, self.sweep, self.noise
        S["tick"] = mk(sw(1200, 900, 0.035, 1, 0.5, 6))
        S["select"] = mk(self.cat(sw(660, 660, 0.06, 1, 0.5, 5), sw(990, 990, 0.12, 1, 0.5, 5)))
        S["beep"] = mk(sw(660, 660, 0.14, 0, 0.7, 3))
        S["go"] = mk(sw(1320, 1320, 0.34, 0, 0.7, 2.5))
        S["pop"] = mk(self.cat(sw(784, 784, 0.07, 0, 0.5, 4), sw(988, 988, 0.07, 0, 0.5, 4),
                               sw(1319, 1319, 0.16, 0, 0.5, 5)))
        S["horn"] = mk(self.mixb(sw(392, 392, 0.4, 1, 0.3, 1.2, 0.01), sw(494, 494, 0.4, 1, 0.3, 1.2, 0.01)), 0.6)
        S["near"] = mk(self.swoosh(0.45), 0.9)
        crash = self.mixb(nz(0.9, 0.35, 3.2, 1.0), sw(120, 32, 0.7, 0, 0.9, 3.0),
                          self.metal(0.7), nz(0.5, 0.9, 6.0, 0.5, hp=0.3))
        S["crash"] = mk(crash)
        S["bump"] = mk(self.mixb(nz(0.25, 0.3, 9.0, 0.9), sw(150, 50, 0.2, 0, 0.8, 8.0)))
        # looping sounds
        self.engine = [self.mk(self.engine_loop(f)) for f in self.ENG_F0]
        S["skid"] = mk(self.skid_loop())
        S["wind"] = mk(self.fade_ends(nz(1.0, 0.05, 0.0, 0.9), 40))
        S["rumble"] = mk(self.rumble_loop())

    def swoosh(self, dur):
        r = self.rate
        n = int(r * dur)
        out = [0.0] * n
        y = 0.0
        rnd = random.random
        for i in range(n):
            t = i / n
            lp = 0.04 + 0.5 * math.sin(math.pi * t)
            y += lp * (rnd() * 2 - 1 - y)
            out[i] = y * math.sin(math.pi * t) ** 1.5 * 0.9
        return out

    def metal(self, dur):
        r = self.rate
        n = int(r * dur)
        out = [0.0] * n
        for f, a in ((610, 0.12), (913, 0.09), (1371, 0.07), (1894, 0.05)):
            w = TAU * f / r
            for i in range(n):
                out[i] += math.sin(w * i) * a * math.exp(-7.0 * i / n)
        return out

    def engine_loop(self, f0):
        n = int(round(self.rate * 0.2))
        cyc = f0 * 0.2                     # whole number of cycles -> seamless loop
        out = [0.0] * n
        sin, tanh, rnd = math.sin, math.tanh, random.random
        for i in range(n):
            ph = TAU * cyc * i / n
            v = 0.0
            for h in range(1, 8):
                v += sin(h * ph + 0.3 * h) / (h ** 0.9)
            v *= 1.0 + 0.25 * sin(2 * ph)
            out[i] = tanh(v * 0.8) * 0.55 + (rnd() - 0.5) * 0.04
        return out

    def skid_loop(self):
        n = int(self.rate * 0.5)
        out = [0.0] * n
        y1 = y2 = 0.0
        rnd = random.random
        for i in range(n):
            y1 += 0.6 * (rnd() * 2 - 1 - y1)
            y2 += 0.04 * (y1 - y2)
            out[i] = (y1 - y2) * 0.9 * (1.0 + 0.25 * math.sin(TAU * 4 * i / n))
        return self.fade_ends(out, 10)

    def rumble_loop(self):
        n = int(self.rate * 0.4)
        out = [0.0] * n
        y = 0.0
        rnd = random.random
        for i in range(n):
            y += 0.09 * (rnd() * 2 - 1 - y)
            out[i] = y * 2.2 * (1.0 + 0.4 * math.sin(TAU * 10 * i / n))
        return self.fade_ends(out, 10)

    # -- music -----------------------------------------------------------------------
    def build_music(self):
        try:
            path = HERE / "drift_music_{}.wav".format(self.rate)
            snd = None
            if path.exists():
                try:
                    snd = pygame.mixer.Sound(str(path))
                except Exception:
                    snd = None
            if snd is None:
                buf = self.compose()
                data = array.array("h", [int(v * 30000) for v in buf])
                try:
                    with wave.open(str(path), "wb") as wf:
                        wf.setnchannels(1)
                        wf.setsampwidth(2)
                        wf.setframerate(self.rate)
                        wf.writeframes(data.tobytes())
                    snd = pygame.mixer.Sound(str(path))
                except Exception:
                    # read-only folder: play straight from memory instead
                    a = data
                    if self.chans == 2:
                        st = array.array("h", [0]) * (len(a) * 2)
                        st[0::2] = a
                        st[1::2] = a
                        a = st
                    snd = pygame.mixer.Sound(buffer=a.tobytes())
            self.music = snd
            self.music_ready = True
        except Exception:
            pass

    @staticmethod
    def _place(buf, note, off, gain):
        total = len(buf)
        n = len(note)
        off %= total
        if off + n <= total:
            buf[off:off + n] = [a + b * gain for a, b in zip(buf[off:off + n], note)]
        else:                                           # wrap around the loop point
            k = total - off
            buf[off:] = [a + b * gain for a, b in zip(buf[off:], note[:k])]
            m = n - k
            buf[:m] = [a + b * gain for a, b in zip(buf[:m], note[k:])]

    def compose(self):
        r = self.rate
        beat = 60.0 / 112.0
        bar = beat * 4
        bars = 8
        total = int(round(r * bar * bars))
        buf = [0.0] * total
        sin, exp = math.sin, math.exp

        def mf(m):
            return 440.0 * 2 ** ((m - 69) / 12.0)
        chords = [(45, 48, 52), (41, 45, 48), (48, 52, 55), (43, 47, 50)] * 2   # Am F C G
        cache = {}

        def note(kind, freq, dur):
            key = (kind, round(freq, 2), round(dur, 3))
            nt = cache.get(key)
            if nt is None:
                n = int(r * dur)
                nt = [0.0] * n
                w = TAU * freq / r
                if kind == 0:                            # bass
                    for i in range(n):
                        p = w * i
                        a = min(1.0, i / (r * 0.004)) * exp(-3.4 * i / n)
                        nt[i] = (sin(p) + 0.45 * sin(2 * p) + 0.25 * sin(3 * p)) * a * 0.55
                elif kind == 1:                          # arp lead
                    for i in range(n):
                        p = (freq * i / r) % 1.0
                        a = min(1.0, i / (r * 0.003)) * exp(-5.5 * i / n)
                        nt[i] = ((0.6 if p < 0.3 else -0.6) + 0.5 * sin(w * i)) * a
                else:                                    # pad
                    for i in range(n):
                        p = w * i
                        a = min(1.0, i / (r * 0.35)) * min(1.0, (n - i) / (r * 0.45))
                        nt[i] = (sin(p) + 0.7 * sin(p * 1.006) + 0.3 * sin(2 * p)) * a * 0.33
                cache[key] = nt
            return nt

        # drums
        kick = self.sweep(150, 42, 0.2, 0, 1.0, 7.0)
        snare = self.mixb(self.noise(0.16, 0.5, 9.0, 0.7, hp=0.05), self.sweep(200, 150, 0.12, 0, 0.5, 9.0))
        hat = self.noise(0.04, 0.9, 12.0, 0.5, hp=0.3)
        for b in range(bars):
            ch = chords[b]
            root = ch[0] - 12
            for s in range(16):                           # 16th grid
                off = int(r * (b * bar + s * beat / 4))
                if s % 4 == 0:
                    self._place(buf, kick, off, 0.85)
                if s in (4, 12):
                    self._place(buf, snare, off, 0.5)
                if s % 2 == 0:
                    self._place(buf, hat, off + int(r * beat / 4 * 0.0), 0.22 if s % 4 else 0.12)
                tones = (ch[0] + 24, ch[1] + 24, ch[2] + 24, ch[1] + 36 if b >= 4 else ch[1] + 24)
                self._place(buf, note(1, mf(tones[s % 4]), beat / 4 * 0.9), off, 0.10)
            for s, semi in enumerate((0, 0, 12, 0, 0, 12, 0, 7)):          # 8th-note bass
                off = int(r * (b * bar + s * beat / 2))
                self._place(buf, note(0, mf(root + semi), beat / 2 * 0.95), off, 0.55)
            for m in ch:                                                     # pad
                self._place(buf, note(2, mf(m + 12), bar + 0.4), int(r * b * bar), 0.20)
        peak = max(abs(v) for v in buf) or 1.0
        g = 0.85 / peak
        return [v * g for v in buf]

    # -- runtime control -----------------------------------------------------------------
    def play(self, name, vol=1.0):
        if self.ok and self.on:
            s = self.snd.get(name)
            if s:
                s.set_volume(vol)
                s.play()

    def set_on(self, flag):
        self.on = bool(flag)
        if self.ok and not self.on:
            self.mch.set_volume(0)
            self.silence()

    def music_tick(self, dt, target):
        if not self.ok:
            return
        if self.music_ready and not self.m_started:
            self.mch.play(self.music, loops=-1)
            self.m_started = True
        self.mv += (target - self.mv) * min(1.0, 2.5 * dt)
        self.mch.set_volume(self.mv if self.on else 0.0)

    def start_loops(self):
        if not self.ok or self.loops_on:
            return
        chans = []
        for i, s in enumerate(self.engine):
            chans.append(pygame.mixer.Channel(1 + i))
            chans[-1].play(s, loops=-1)
        for idx, name in ((7, "skid"), (8, "wind"), (9, "rumble")):
            ch = pygame.mixer.Channel(idx)
            ch.play(self.snd[name], loops=-1)
            chans.append(ch)
        self.eng_ch = chans
        self.silence()
        self.loops_on = True

    def silence(self):
        for ch in self.eng_ch:
            ch.set_volume(0.0)

    def drive(self, active, speed, gas, slip, offroad):
        if not (self.ok and self.loops_on):
            return
        if not (active and self.on):
            self.silence()
            return
        ch = self.eng_ch
        n = len(self.ENG_F0)
        pos = clamp(speed / 650.0, 0.0, 1.0) * (n - 1)
        base = 0.10 + 0.10 * (1.0 if gas > 0 else 0.0)
        for i in range(n):
            ch[i].set_volume(max(0.0, 1.0 - abs(pos - i)) * base)
        ch[n].set_volume(clamp((slip - 80.0) / 220.0, 0.0, 1.0) * 0.45)
        ch[n + 1].set_volume(clamp(speed / 700.0, 0.0, 1.0) ** 2 * 0.35)
        ch[n + 2].set_volume(0.5 if (offroad and speed > 60) else 0.0)


# ----------------------------------------------------------------------------
# Car physics (forward / lateral velocity split)
# ----------------------------------------------------------------------------
class Car:
    def __init__(s, spec, x, y, a):
        s.spec = spec
        s.x, s.y, s.a = x, y, a
        s.vx = s.vy = 0.0
        s.slip = 0.0
        s.lat = 0.0
        s.idx = 0

    def update(s, steer, gas, hb, dt):
        sp = s.spec
        fx, fy = math.cos(s.a), math.sin(s.a)
        rx, ry = -fy, fx
        fwd = s.vx * fx + s.vy * fy
        lat = s.vx * rx + s.vy * ry
        grip = sp["hb"] if hb else sp["grip"]
        lat -= lat * min(1.0, grip * dt)
        fwd += (gas * sp["power"] - fwd * sp["drag"]) * dt
        s.a += steer * sp["steer"] * dt * min(fwd, 330) / 190
        s.vx = fwd * fx + lat * rx
        s.vy = fwd * fy + lat * ry
        s.x += s.vx * dt
        s.y += s.vy * dt
        s.slip = abs(lat)
        s.lat = lat

    @property
    def fwd(s):
        return s.vx * math.cos(s.a) + s.vy * math.sin(s.a)

    @property
    def speed(s):
        return math.hypot(s.vx, s.vy)


# ----------------------------------------------------------------------------
# Road: procedurally generated, endless, switches between 4 and 2 lanes
# ----------------------------------------------------------------------------
class Road:
    STEP = 12
    CURB = 16
    LANE = 55.0          # lane width
    H4 = 110.0           # half width with 4 lanes
    H2 = 56.0            # half width with 2 lanes

    def __init__(self):
        self.pts, self.th, self.sn, self.cs, self.hw = [], [], [], [], []
        self.x = self.y = 0.0
        self.s = 0.0
        self._trees = {}
        self.rng = random.Random()
        self.h = self.H4
        self.h_t = self.H4
        self.sec = 70
        self.extend(500)

    @staticmethod
    def heading(s):
        return (1.2 * math.sin(s / 1100) + 0.7 * math.sin(s / 430 + 1.3)
                + 0.25 * math.sin(s / 220 + 0.5))

    def extend(self, n):
        rng = self.rng
        for _ in range(n):
            th = self.heading(self.s)
            if self.sec <= 0:                       # pick the next section: 4 or 2 lanes
                self.h_t = self.H4 if rng.random() < 0.5 else self.H2
                self.sec = rng.randint(45, 120)
            self.sec -= 1
            if self.h < self.h_t:
                self.h = min(self.h_t, self.h + 2.6)
            elif self.h > self.h_t:
                self.h = max(self.h_t, self.h - 2.6)
            self.pts.append((self.x, self.y))
            self.th.append(th)
            self.sn.append(math.sin(th))
            self.cs.append(math.cos(th))
            self.hw.append(self.h)
            self.x += math.cos(th) * self.STEP
            self.y += math.sin(th) * self.STEP
            self.s += self.STEP

    def ensure(self, i):
        if i >= len(self.pts):
            self.extend(i - len(self.pts) + 300)

    def nearest(self, car):
        lo = max(0, car.idx - 5)
        hi = car.idx + 40
        self.ensure(hi + 5)
        best, bi = 1e18, car.idx
        pts = self.pts
        for i in range(lo, hi):
            px, py = pts[i]
            d = (px - car.x) ** 2 + (py - car.y) ** 2
            if d < best:
                best, bi = d, i
        car.idx = bi
        return bi

    def locate(self, x, y, hint):
        self.ensure(hint + 12)
        best, bi = 1e18, hint
        pts = self.pts
        for i in range(max(0, hint - 4), hint + 7):
            px, py = pts[i]
            d = (px - x) ** 2 + (py - y) ** 2
            if d < best:
                best, bi = d, i
        return bi

    def off_center(self, car):
        px, py = self.pts[car.idx]
        return (car.x - px) * -self.sn[car.idx] + (car.y - py) * self.cs[car.idx]

    def ahead(self, car, dist):
        j = car.idx + int(dist / self.STEP)
        self.ensure(j + 5)
        return self.pts[j]

    def trees(self, i):
        t = self._trees.get(i)
        if t is None:
            rng = random.Random(i * 7919)
            px, py = self.pts[i]
            nx, ny = -self.sn[i], self.cs[i]
            base = self.hw[i] + self.CURB + 50
            t = []
            for side in (-1, 1):
                for _ in range(2):
                    off = base + rng.random() * 520
                    size = 45 + rng.random() * 70
                    pink = rng.random() < 0.45
                    col = rng.choice(PINKS if pink else PURPLES)
                    t.append((px + nx * off * side + rng.uniform(-20, 20),
                              py + ny * off * side + rng.uniform(-20, 20), size, col))
            self._trees[i] = t
            if len(self._trees) > 1800:
                for k in [k for k in self._trees if k < i - 300]:
                    del self._trees[k]
        return t


# ----------------------------------------------------------------------------
# Traffic: cars, vans and bikes (same way and oncoming) + crashed wrecks
# ----------------------------------------------------------------------------
def vehicle_colors(paint):
    return {"body": paint[0], "accent": paint[1], "glass": (34, 46, 84), "dark": (22, 18, 34),
            "rim": (176, 176, 198), "tail": (230, 36, 60), "head": (255, 244, 190),
            "rider": (36, 36, 52), "helmet": paint[1]}


class Vehicle:
    def __init__(self, vt, paint, lane, u, speed):
        self.vt = vt
        self.kind = vt["kind"]
        self.L, self.Wd = vt["L"], vt["Wd"]
        self.hl, self.hw = self.L * 0.62, self.Wd * 0.62
        self.m = vt["m"]
        self.cols = vehicle_colors(paint)
        self.lane = lane
        self.side = 1 if lane > 0 else -1
        self.dir = self.side
        self.u = float(u)
        self.speed = speed
        self.cruise = speed
        self.off = 0.0
        self.lat = 0.0
        self.x = self.y = self.a = 0.0
        self.vx = self.vy = 0.0
        self.om = 0.0
        self.state = 0            # 0 driving, 1 crashed wreck
        self.t = 0.0
        self.brk = False
        self.lcd = random.uniform(1.0, 3.0)
        self.nm = False
        self.prel = None
        self.phase = random.uniform(0, 6.28)
        self.horn = 0.0
        self.idx = int(u)


class Traffic:
    def __init__(self, road):
        self.road = road
        self.v = []
        self.cool = 0.0

    @staticmethod
    def lane_off(lane_abs, h):
        if lane_abs == 1 or h < 88.0:
            return Road.LANE * 0.5
        return (Road.LANE + h) * 0.5

    def geom(self, v, dt=0.0):
        road = self.road
        u = v.u
        i = int(u)
        road.ensure(i + 3)
        fr = u - i
        (x0, y0), (x1, y1) = road.pts[i], road.pts[i + 1]
        px, py = x0 + (x1 - x0) * fr, y0 + (y1 - y0) * fr
        sn, cs, h = road.sn[i], road.cs[i], road.hw[i]
        goal = self.lane_off(abs(v.lane), h)
        if dt:
            v.off += (goal - v.off) * min(1.0, 2.5 * dt)
        else:
            v.off = goal
        lat = v.off
        if v.kind == "bike":
            lat += 3.0 * math.sin(v.t * 1.9 + v.phase)
        lat *= v.side
        v.lat = lat
        v.x, v.y = px - sn * lat, py + cs * lat
        th = math.atan2(sn, cs)
        v.a = th if v.dir > 0 else th + math.pi
        sp = v.speed * v.dir
        v.vx, v.vy = cs * sp, sn * sp
        v.idx = i

    def spawn(self, ci, spawn_ahead, prefill=False):
        road = self.road
        for _ in range(6):
            bike = random.random() < 0.28
            vt = BIKE_TYPE if bike else random.choice(CAR_TYPES)
            lane = random.choice((-2, -1, -1, 1, 1, 2))
            side = 1 if lane > 0 else -1
            i = ci + (random.randint(30, spawn_ahead) if prefill else spawn_ahead + random.randint(0, 8))
            road.ensure(i + 4)
            h = road.hw[i]
            if h < 88.0:
                lane = side
            off = self.lane_off(abs(lane), h) * side
            if any(abs(o.u - i) < 12 and abs(o.lat - off) < 30 for o in self.v):
                continue
            sp = random.uniform(170, 300) if side > 0 else random.uniform(230, 380)
            if bike:
                sp *= 1.25
            v = Vehicle(vt, random.choice(TRAFFIC_PAINTS), lane, i, sp)
            self.geom(v)
            self.v.append(v)
            return v
        return None

    def prefill(self, world, n):
        for _ in range(n):
            self.spawn(world.car.idx, world.ahead_spawn, True)

    def update(self, dt, world):
        road, car = self.road, world.car
        ci = car.idx
        vs = self.v
        self.cool -= dt
        if len(vs) < world.max_traffic and self.cool <= 0:
            self.spawn(ci, world.ahead_spawn)
            self.cool = 0.35
        step = Road.STEP
        for v in vs:
            v.t += dt
            if v.state == 0:
                self.drive(v, dt, vs, car)
            else:
                v.x += v.vx * dt
                v.y += v.vy * dt
                v.a += v.om * dt
                k = max(0.0, 1.0 - 1.4 * dt)
                v.vx *= k
                v.vy *= k
                v.om *= max(0.0, 1.0 - 1.1 * dt)
                v.idx = road.locate(v.x, v.y, v.idx)
                v.u = float(v.idx)
                px, py = road.pts[v.idx]
                v.lat = (v.x - px) * -road.sn[v.idx] + (v.y - py) * road.cs[v.idx]
                v.speed = math.hypot(v.vx, v.vy)
        lim = ci + world.ahead_spawn + 50
        self.v = [v for v in vs if not (v.u < ci - 40 or v.u < 2 or v.u > lim or (v.state and v.t > 12.0))]

    def drive(self, v, dt, vs, car):
        road = self.road
        step = Road.STEP
        sgn = v.dir
        gap, spd = 1e9, 0.0
        for o in vs:
            if o is v:
                continue
            if o.state == 0 and o.dir != v.dir:
                continue
            du = (o.u - v.u) * sgn * step
            if 0 < du < 200 and abs(o.lat - v.lat) < (v.Wd + o.Wd) * 0.75 + 6:
                g = du - (v.L + o.L) * 0.75
                if g < gap:
                    gap, spd = g, (o.speed if o.state == 0 else 0.0)
        target = v.cruise
        if gap < 150:
            target = min(target, spd * 0.9 if gap > 40 else spd * 0.5)
        dv = target - v.speed
        v.brk = dv < -5
        v.speed += clamp(dv, -260 * dt, 90 * dt)
        if v.speed < 0:
            v.speed = 0.0
        i = int(v.u)
        h = road.hw[i]
        if abs(v.lane) == 2 and h < 88.0:                       # outer lane ends: merge in
            v.lane = v.side
        v.lcd -= dt
        if gap < 110 and v.lcd <= 0 and h > 88.0:                # blocked: try the other lane
            nl = v.side * (2 if abs(v.lane) == 1 else 1)
            noff = self.lane_off(abs(nl), h) * v.side
            if not any(o is not v and o.dir == v.dir and abs(o.u - v.u) < 10
                       and abs(o.lat - noff) < 30 for o in vs):
                v.lane = nl
            v.lcd = 3.0
        v.u += sgn * v.speed * dt / step
        self.geom(v, dt)
        # honk at a player who tailgates fast
        v.horn -= dt
        if v.dir > 0 and v.horn <= 0:
            dx, dy = car.x - v.x, car.y - v.y
            if dx * dx + dy * dy < 90 * 90 and car.speed > v.speed + 100:
                fx, fy = math.cos(v.a), math.sin(v.a)
                if dx * fx + dy * fy < 0 and random.random() < 0.5:
                    self.honk = True
                    v.horn = 5.0
                    return
            v.horn = 0.3


def autopilot(world):
    """Returns (steer, gas). Follows the road in the right-hand lanes and dodges traffic."""
    car, road = world.car, world.road
    ci = car.idx
    j = ci + 22
    road.ensure(j + 4)
    h = road.hw[j]
    cands = [Road.LANE * 0.5]
    if h > 88.0:
        cands.append((Road.LANE + h) * 0.5)
    best, best_clear = cands[0], -1.0
    for off in cands:
        clear = 700.0
        for v in world.traffic.v:
            du = (v.u - ci) * Road.STEP
            if -30 < du < 700 and abs(v.lat - off) < 30 and (v.state or v.dir > 0):
                clear = min(clear, max(0.0, du))
        if abs(off - world.ap_off) < 1.0:
            clear += 120.0
        if clear > best_clear:
            best_clear, best = clear, off
    world.ap_off = best
    px, py = road.pts[j]
    tx, ty = px - road.sn[j] * best, py + road.cs[j] * best
    err = math.remainder(math.atan2(ty - car.y, tx - car.x) - car.a, TAU)
    steer = max(-1.0, min(1.0, err * 2.4))
    gas = 1.0
    mine = road.off_center(car)
    fwd = car.fwd
    for v in world.traffic.v:
        du = (v.u - ci) * Road.STEP
        if 0 < du < 650 and abs(v.lat - mine) < 34 and (v.state or v.dir > 0):
            allowed = (v.speed if not v.state else 0.0) + max(0.0, du - 70.0) * 0.75
            if fwd > allowed:
                gas = -0.6
            elif fwd > allowed - 40 and gas > 0.0:
                gas = 0.0
    return steer, gas


# ----------------------------------------------------------------------------
# World: one run (road + car + traffic + effects + scoring)
# ----------------------------------------------------------------------------
class World:
    def __init__(self, car_id, paint_id, auto=False, state=None, q=None):
        q = q or QUALITY[0]
        self.car_id, self.paint_id = car_id, paint_id
        self.spec = CARS[car_id]
        self.paint = PAINTS[paint_id]
        self.road = Road()
        p = self.road.pts[0]
        off = Road.LANE * 0.5
        self.car = Car(self.spec, p[0] - self.road.sn[0] * off, p[1] + self.road.cs[0] * off, self.road.th[0])
        self.cam = self.car.a
        self.steer = 0.0
        self.auto = auto
        self.ap_off = off
        self.score = 0.0
        self.chain = 0.0
        self.combo = 1.0
        self.best_chain = 0.0
        self.dist = 0.0
        self.t = 0.0
        self.gas = 0.0
        self.roll = self.pitch = 0.0
        self.cdist = 245.0
        self.shake = 0.0
        self.kick = 0.0
        self.flash = 0.0
        self.slow = 0.0
        self.hit_cd = 0.0
        self.dmg = 0.0
        self.crashes = 0
        self.nearmiss = 0
        self.drift_deg = 0.0
        self.offroad = False
        self.stuck = 0.0
        self.lane_msg = ""
        self.lane_t = 0.0
        self.popups, self.smoke, self.fx, self.events = [], [], [], []
        self.skids = deque(maxlen=520)
        self.last_w = [None, None]
        self.traffic = Traffic(self.road)
        self.traffic.honk = False
        self.set_quality(q)
        if state:
            self.restore(state)
        self.traffic.prefill(self, self.max_traffic * 2 // 3)

    def set_quality(self, q):
        self.max_smoke = q["smoke"]
        self.max_traffic = q["traffic"]
        self.max_fx = q["parts"]
        self.ahead_spawn = int(q["ahead"] * 0.8)
        if self.skids.maxlen != q["skids"]:
            self.skids = deque(self.skids, maxlen=q["skids"])

    # -- save / restore -------------------------------------------------------
    def snapshot(self):
        c = self.car
        return dict(car=self.car_id, paint=self.paint_id, x=c.x, y=c.y, a=c.a,
                    vx=c.vx, vy=c.vy, idx=c.idx, cam=self.cam, steer=self.steer,
                    score=self.score, combo=self.combo, best_chain=self.best_chain,
                    dist=self.dist, t=self.t)

    def restore(self, s):
        c = self.car
        self.road.ensure(int(s["idx"]) + 200)
        c.x, c.y, c.a = s["x"], s["y"], s["a"]
        c.vx, c.vy, c.idx = s["vx"], s["vy"], int(s["idx"])
        self.cam, self.steer = s["cam"], s["steer"]
        self.score, self.combo = s["score"], s["combo"]
        self.best_chain, self.dist, self.t = s["best_chain"], s["dist"], s["t"]

    @property
    def dist_m(self):
        return self.dist * 0.0833

    # -- update ---------------------------------------------------------------
    def update(self, dt, ctrl, frozen=False):
        road, car = self.road, self.car
        road.nearest(car)
        if self.slow > 0:
            self.slow -= dt
            dt *= 0.3
        if not frozen:
            target, gas, hb = ctrl
            if self.auto:
                target, gas = autopilot(self)
                hb = abs(target) >= 1.0 and car.fwd > 260
            if gas > 0:
                gas *= 1.0 - 0.3 * self.dmg
            self.gas = gas
            self.t += dt
            n = max(1, int(math.ceil(dt / (1 / 120))))
            sub = dt / n
            lim = road.hw[car.idx] + road.CURB
            for _ in range(n):
                self.steer += (target - self.steer) * min(1.0, 9 * sub)
                car.update(self.steer, gas, hb, sub)
                self.offroad = abs(road.off_center(car)) > lim
                if self.offroad:
                    k = 1 - min(1.0, 1.8 * sub)
                    car.vx *= k
                    car.vy *= k
            self.dist += car.speed * dt
            self.traffic.update(dt, self)
            if self.traffic.honk:
                self.traffic.honk = False
                self.events.append(("horn",))
            self.collide(dt)
            self.scoring(dt)
            self.effects(dt)
            if self.auto:
                self.stuck = self.stuck + dt if car.speed < 40 else 0.0
            self.lane_t -= dt
            if self.lane_t <= 0:
                self.lane_t = 0.3
                i = car.idx
                road.ensure(i + 50)
                now4, nxt4 = road.hw[i] > 88.0, road.hw[i + 40] > 88.0
                self.lane_msg = "" if now4 == nxt4 else (
                    "ROAD WIDENS  -  4 LANES AHEAD" if nxt4 else "ROAD NARROWS  -  2 LANES AHEAD")
        self.camera(dt)

    # -- collisions -------------------------------------------------------------
    def collide(self, dt):
        car, spec = self.car, self.spec
        self.hit_cd -= dt
        fx, fy = math.cos(car.a), math.sin(car.a)
        ahl, ahw = spec["L"] * 0.62, spec["Wd"] * 0.62
        pm = spec["Wd"] / 25.0
        for v in self.traffic.v:
            dx, dy = v.x - car.x, v.y - car.y
            d2 = dx * dx + dy * dy
            if d2 > 140 * 140:
                v.prel = None
                continue
            rel = dx * fx + dy * fy
            lat = -dx * fy + dy * fx
            pr, v.prel = v.prel, rel
            rr = ahl + v.hl + ahw + v.hw
            hit = None
            if d2 < rr * rr:
                hit = obb_sat(car.x, car.y, car.a, ahl, ahw, v.x, v.y, v.a, v.hl, v.hw)
            if hit:
                self.hit(v, hit, pm, dx, dy)
            elif (pr is not None and pr > 0 >= rel and abs(lat) < 70 and not v.nm
                  and v.state == 0 and car.speed > 150):
                v.nm = True
                self.nearmiss += 1
                bonus = int((40 + car.speed * 0.12) * self.combo)
                self.score += bonus
                self.popups.append(["NEAR MISS +{}".format(bonus), 1.2, (60, 220, 255)])
                self.events.append(("near",))

    def hit(self, v, hit, pm, dx, dy):
        car = self.car
        depth, nx, ny = hit
        vn = (car.vx - v.vx) * nx + (car.vy - v.vy) * ny      # closing speed along the normal
        tot = pm + v.m
        car.x -= nx * depth * v.m / tot
        car.y -= ny * depth * v.m / tot
        v.x += nx * depth * pm / tot
        v.y += ny * depth * pm / tot
        if vn <= 0:
            return
        j = 1.3 * vn / (1.0 / pm + 1.0 / v.m)
        car.vx -= j / pm * nx
        car.vy -= j / pm * ny
        was_driving = v.state == 0
        v.vx += j / v.m * nx
        v.vy += j / v.m * ny
        rz = 0.5 * (dx * ny - dy * nx)
        car.a += clamp(rz * j * 0.0009 / pm, -0.8, 0.8)
        v.om += clamp(-rz * j * 0.004 / v.m, -7.0, 7.0) + random.uniform(-1, 1) * min(3.0, vn / 150)
        if was_driving:
            v.state = 1
            v.t = 0.0
            v.brk = True
        sev = vn
        if sev < 25 or self.hit_cd > 0:
            return
        self.hit_cd = 0.22
        self.crashes += 1
        self.chain = 0.0
        self.combo = 1.0
        self.dmg = min(1.0, self.dmg + sev / 1100.0)
        self.flash = min(1.0, sev / 420.0)
        self.kick = min(16.0, sev / 32.0)
        if sev > 260:
            self.slow = 0.22
        self.popups.append(["CRASH!", 1.2, (255, 80, 90)])
        self.events.append(("crash", sev))
        self.crash_fx((car.x + v.x) * 0.5, (car.y + v.y) * 0.5, sev, v.cols["body"])

    def crash_fx(self, x, y, sev, col):
        uni, rnd = random.uniform, random.random
        room = self.max_fx - len(self.fx)
        for _ in range(min(room, min(36, 6 + int(sev / 14)))):
            a = rnd() * TAU
            sp = uni(60, 120 + sev * 0.6)
            self.fx.append([x, y, uni(5, 18), math.cos(a) * sp, math.sin(a) * sp, uni(80, 300),
                            uni(0.4, 0.9), 0.9, 0, (255, 220, 120), 1])
        for _ in range(min(max(0, self.max_fx - len(self.fx)), min(14, 2 + int(sev / 45)))):
            a = rnd() * TAU
            sp = uni(40, 90 + sev * 0.4)
            c = col if rnd() < 0.6 else (30, 28, 40)
            self.fx.append([x, y, uni(6, 20), math.cos(a) * sp, math.sin(a) * sp, uni(100, 320),
                            uni(0.9, 1.6), 1.6, 1, c, uni(2.0, 5.0)])
        for _ in range(2 + int(sev / 90)):
            if len(self.smoke) < self.max_smoke + 10:
                self.smoke.append([x + uni(-8, 8), y + uni(-8, 8), 6.0, uni(-30, 30), uni(-30, 30),
                                   uni(25, 55), 1.0, uni(9, 16), 2])

    def scoring(self, dt):
        car = self.car
        drifting = car.slip > 110 and car.speed > 130
        if drifting:
            self.combo = min(5.0, self.combo + 0.6 * dt)
            gain = car.slip * car.speed * 0.0009 * self.combo * dt
            self.chain += gain
            self.score += gain
        else:
            if self.chain > 40:
                self.popups.append(["+{:,}".format(int(self.chain)), 1.6, (255, 200, 40)])
                self.events.append(("pop",))
            self.best_chain = max(self.best_chain, self.chain)
            self.chain = 0
            self.combo = max(1.0, self.combo - 1.5 * dt)
        if car.speed > 40 and car.fwd > 0:
            d = abs(math.remainder(math.atan2(car.vy, car.vx) - car.a, TAU))
            self.drift_deg += (math.degrees(d) - self.drift_deg) * min(1.0, 10 * dt)
        else:
            self.drift_deg += (0 - self.drift_deg) * min(1.0, 10 * dt)

    def effects(self, dt):
        car, sp = self.car, self.spec
        fx, fy = math.cos(car.a), math.sin(car.a)
        rx, ry = -fy, fx
        wf = -0.31 * sp["L"] * CAR_SCALE
        wr = 0.5 * sp["Wd"] * CAR_SCALE
        skidding = car.slip > 90
        rnd, uni = random.random, random.uniform
        for n, sd in enumerate((-1, 1)):
            px = car.x + fx * wf + rx * wr * sd
            py = car.y + fy * wf + ry * wr * sd
            if skidding:
                prev = self.last_w[n]
                if prev is not None:
                    self.skids.append((prev[0], prev[1], px, py))
                self.last_w[n] = (px, py)
                if rnd() < 0.6 and len(self.smoke) < self.max_smoke:
                    self.smoke.append([px, py, 2.0, uni(-20, 20), uni(-20, 20), uni(15, 40),
                                       1.0, uni(7, 14), 0])
            else:
                self.last_w[n] = None
                if self.offroad and car.speed > 100 and rnd() < 0.5 and len(self.smoke) < self.max_smoke:
                    self.smoke.append([px, py, 2.0, uni(-30, 30), uni(-30, 30), uni(10, 30),
                                       1.0, uni(8, 15), 1])
        if self.dmg > 0.25:
            self.dmg = max(0.0, self.dmg - 0.01 * dt)
            if rnd() < 0.3 * self.dmg and len(self.smoke) < self.max_smoke:
                hx_ = car.x + fx * sp["L"] * 0.6
                hy_ = car.y + fy * sp["L"] * 0.6
                self.smoke.append([hx_, hy_, 8.0, uni(-12, 12), uni(-12, 12), uni(25, 50),
                                   1.0, uni(6, 11), 2])
        elif self.dmg > 0:
            self.dmg = max(0.0, self.dmg - 0.01 * dt)
        for p in self.smoke:
            p[0] += p[3] * dt
            p[1] += p[4] * dt
            p[2] += p[5] * dt
            p[6] -= dt * 1.4
        self.smoke = [p for p in self.smoke if p[6] > 0]
        if self.fx:
            for p in self.fx:
                p[0] += p[3] * dt
                p[1] += p[4] * dt
                p[2] += p[5] * dt
                p[5] -= 700 * dt
                if p[2] < 0:
                    p[2] = 0.0
                    p[5] *= -0.35
                    p[3] *= 0.6
                    p[4] *= 0.6
                p[6] -= dt
            self.fx = [p for p in self.fx if p[6] > 0]
        for p in self.popups:
            p[1] -= dt
        self.popups = [p for p in self.popups if p[1] > 0]
        self.flash = max(0.0, self.flash - dt * 2.5)

    def camera(self, dt):
        car = self.car
        tgt = car.a
        if car.speed > 90 and car.fwd > 0:
            d = math.remainder(math.atan2(car.vy, car.vx) - car.a, TAU)
            tgt = car.a + clamp(d, -1.2, 1.2) * 0.55
        self.cam += math.remainder(tgt - self.cam, TAU) * (1 - math.exp(-4.5 * dt))
        k3 = 1 - math.exp(-3 * dt)
        k8 = 1 - math.exp(-8 * dt)
        self.cdist += (235 + 70 * min(1.0, car.speed / 600) - self.cdist) * k3
        fwdf = clamp(car.fwd / 330, 0, 1)
        roll_t = -(self.steer * fwdf * 0.10 + car.lat * 0.0007)
        pitch_t = -0.05 * self.gas
        self.roll += (clamp(roll_t, -0.3, 0.3) - self.roll) * k8
        self.pitch += (pitch_t - self.pitch) * k8
        sh = 0.0
        if self.offroad:
            sh += 2.2 * min(1.0, car.speed / 400)
        if car.slip > 150:
            sh += 0.9
        self.shake += (sh - self.shake) * k8
        self.kick *= math.exp(-6 * dt)


# ----------------------------------------------------------------------------
# Vehicle models (little 3D boxes drawn with the painter's algorithm)
# ----------------------------------------------------------------------------
def _frustum(faces, bf0, bf1, br0, br1, tf0, tf1, tr0, tr1, z0, z1, sk, tk):
    b = [(bf0, br0, z0), (bf0, br1, z0), (bf1, br1, z0), (bf1, br0, z0)]
    t = [(tf0, tr0, z1), (tf0, tr1, z1), (tf1, tr1, z1), (tf1, tr0, z1)]
    faces.append(([b[0], b[1], t[1], t[0]], "back", sk, False))
    faces.append(([b[1], b[2], t[2], t[1]], "right", sk, False))
    faces.append(([b[2], b[3], t[3], t[2]], "front", sk, False))
    faces.append(([b[3], b[0], t[0], t[3]], "left", sk, False))
    faces.append(([t[0], t[1], t[2], t[3]], "top", tk, False))


def build_car_model(L, Wd, bh, cab, wing, lod=0):
    cb, cf, ch = cab
    hl, hw = L / 2.0, Wd / 2.0
    zb = 5.0 if lod == 0 else 2.0
    zt = zb + bh
    faces = []
    fr = _frustum
    if lod == 0:                                    # wheels + rims
        for wf in (-0.31 * L, 0.31 * L):
            for sd in (-1, 1):
                rc = sd * (hw + 0.5)
                fr(faces, wf - 7, wf + 7, rc - 3.2, rc + 3.2, wf - 6, wf + 6, rc - 3.2, rc + 3.2,
                   0, 11, "dark", "dark")
                if sd == 1:
                    q = [(wf - 3.6, rc + 3.3, 2.5), (wf + 3.6, rc + 3.3, 2.5),
                         (wf + 3.6, rc + 3.3, 8.5), (wf - 3.6, rc + 3.3, 8.5)]
                    faces.append((q, "right", "rim", True))
                else:
                    q = [(wf + 3.6, rc - 3.3, 2.5), (wf - 3.6, rc - 3.3, 2.5),
                         (wf - 3.6, rc - 3.3, 8.5), (wf + 3.6, rc - 3.3, 8.5)]
                    faces.append((q, "left", "rim", True))
    fr(faces, -hl, hl, -hw, hw, -hl + 1.5, hl - 1.5, -hw + 1.2, hw - 1.2, zb, zt, "body", "body")
    fr(faces, cb, cf, -hw * 0.84, hw * 0.84, cb + ch * 0.55, cf - ch * 0.7,
       -hw * 0.62, hw * 0.62, zt, zt + ch, "glass", "body")
    if lod == 0:                                    # stripes
        sr = hw * 0.11

        def stripe(f0, f1, z):
            faces.append(([(f0, -sr, z), (f0, sr, z), (f1, sr, z), (f1, -sr, z)], "top", "accent", True))
        stripe(-hl + 2, cb, zt + 0.15)
        stripe(cf, hl - 2, zt + 0.15)
        stripe(cb + ch * 0.55, cf - ch * 0.7, zt + ch + 0.15)
    if wing and lod < 2:                            # rear wing
        for sd in (-1, 1):
            rc = sd * hw * 0.5
            fr(faces, -hl + 1, -hl + 4, rc - 1, rc + 1, -hl + 1, -hl + 4, rc - 1, rc + 1,
               zt - 1, zt + 7, "dark", "dark")
        fr(faces, -hl - 3, -hl + 7, -hw - 1, hw + 1, -hl - 3, -hl + 7, -hw - 1, hw + 1,
           zt + 7, zt + 9.5, "accent", "accent")
    if lod < 2:                                     # lights
        zl0, zl1 = zb + bh * 0.45, zb + bh * 0.80
        f = -hl + 0.4
        for r0, r1 in ((-(hw - 1.5), -(hw - 7)), (hw - 7, hw - 1.5)):
            faces.append(([(f, r0, zl0), (f, r1, zl0), (f, r1, zl1), (f, r0, zl1)], "back", "tail", True))
        f = hl - 0.4
        for r0, r1 in ((-(hw - 1.5), -(hw - 7)), (hw - 7, hw - 1.5)):
            faces.append(([(f, r1, zl0), (f, r0, zl0), (f, r0, zl1), (f, r1, zl1)], "front", "head", True))
    return faces


def build_bike_model(L, lod=0):
    faces = []
    fr = _frustum
    hl = L / 2.0
    if lod == 0:
        for wf in (-0.36 * L, 0.36 * L):
            fr(faces, wf - 5, wf + 5, -1.6, 1.6, wf - 4, wf + 4, -1.6, 1.6, 0, 10, "dark", "dark")
    zb = 5.0 if lod == 0 else 1.0
    fr(faces, -0.3 * L, 0.3 * L, -2.2, 2.2, -0.28 * L, 0.28 * L, -1.6, 1.6, zb, zb + 6, "body", "body")
    fr(faces, -4, 8, -2.4, 2.4, -3, 7, -2.0, 2.0, zb + 6, zb + 10, "accent", "accent")
    fr(faces, -9, -1, -3.5, 3.5, -8, -2, -3.0, 3.0, zb + 6, zb + 19, "rider", "rider")
    fr(faces, -6, -1.5, -2.6, 2.6, -5.5, -2, -2.2, 2.2, zb + 19, zb + 25, "helmet", "helmet")
    if lod < 2:
        fr(faces, 7, 9, -6, 6, 7, 9, -6, 6, zb + 10, zb + 11.5, "dark", "dark")
        f = -hl + 0.3
        faces.append(([(f, -1.6, zb + 2), (f, 1.6, zb + 2), (f, 1.6, zb + 5), (f, -1.6, zb + 5)],
                      "back", "tail", True))
        f = hl - 0.3
        faces.append(([(f, 1.6, zb + 4), (f, -1.6, zb + 4), (f, -1.6, zb + 7), (f, 1.6, zb + 7)],
                      "front", "head", True))
    return faces


MODELS = {}


def get_model(vt, lod):
    key = (vt["name"], lod)
    m = MODELS.get(key)
    if m is None:
        if vt["kind"] == "bike":
            m = build_bike_model(vt["L"], lod)
        else:
            m = build_car_model(vt["L"], vt["Wd"], vt["bh"], vt["cab"], vt["wing"], lod)
        MODELS[key] = m
    return m


# ----------------------------------------------------------------------------
# Renderer
# ----------------------------------------------------------------------------
GLOWC = ((255, 235, 170), (255, 40, 40), (255, 150, 210), (255, 250, 225))


class Renderer:
    def __init__(self, screen, env, genv):
        self.sf = screen
        self.env, self.genv = env, genv
        self.detail = 1.0
        self.glows = []
        pick = "impact,arialblack,arial,helvetica"
        self.f_title = pygame.font.SysFont(pick, 150, bold=True)
        self.f_xl = pygame.font.SysFont(pick, 130, bold=True)
        self.f_l = pygame.font.SysFont(pick, 64, bold=True)
        self.f_m = pygame.font.SysFont(pick, 44, bold=True)
        self.f_btn = pygame.font.SysFont(pick, 30, bold=True)
        self.f_s = pygame.font.SysFont("arial", 18, bold=True)
        self.f_xs = pygame.font.SysFont("arial", 14, bold=True)
        self.tcache, self.pcache, self.scache, self.gcache = {}, {}, {}, {}
        self.PW = int(F0 * TAU)
        self.make_sky_assets()
        self.vig = self.make_vignette()
        self.cam = (0, 0, 1, 0, 0, W / 2, HOR, F0)

    # -- cached text / panels ---------------------------------------------------
    def text(self, font, s, color, pos, anchor="topleft", shadow=True, alpha=255):
        key = (id(font), s, color, shadow)
        ent = self.tcache.get(key)
        if ent is None:
            base = font.render(s, True, color)
            w, h = base.get_size()
            if shadow:
                surf = pygame.Surface((w + 3, h + 3), pygame.SRCALPHA)
                surf.blit(font.render(s, True, (16, 8, 36)), (3, 3))
                surf.blit(base, (0, 0))
            else:
                surf = base
            if len(self.tcache) > 400:
                for k in list(self.tcache)[:150]:           # drop the oldest, keep the rest
                    del self.tcache[k]
            ent = self.tcache[key] = (surf, w, h)
        surf, w, h = ent
        rect = pygame.Rect(0, 0, w, h)
        setattr(rect, anchor, (int(pos[0]), int(pos[1])))
        if alpha < 255:
            surf.set_alpha(alpha)
            self.sf.blit(surf, rect.topleft)
            surf.set_alpha(255)
        else:
            self.sf.blit(surf, rect.topleft)
        return rect

    def panel(self, rect, color=(14, 8, 34), alpha=160, radius=14, border=None, bw=2):
        rect = pygame.Rect(rect)
        key = (rect.w, rect.h, color, alpha, radius, border, bw)
        surf = self.pcache.get(key)
        if surf is None:
            surf = pygame.Surface(rect.size, pygame.SRCALPHA)
            pygame.draw.rect(surf, color + (alpha,), surf.get_rect(), border_radius=radius)
            if border:
                pygame.draw.rect(surf, border + (255,), surf.get_rect(), bw, border_radius=radius)
            if len(self.pcache) > 200:
                self.pcache.clear()
            self.pcache[key] = surf
        self.sf.blit(surf, rect.topleft)

    # -- sky, sun, moon, stars, clouds, mountains ------------------------------------
    def build_bg(self, env):
        if env.bg is None:
            env.bg = pygame.Surface((W, H))
        col = pygame.Surface((1, H))
        sa = col.set_at
        sky = env.sky
        for y in range(HOR):
            t = y / HOR
            if t < 0.5:
                c = mix(sky[0], sky[1], t / 0.5)
            elif t < 0.8:
                c = mix(sky[1], sky[2], (t - 0.5) / 0.3)
            else:
                c = mix(sky[2], sky[3], (t - 0.8) / 0.2)
            sa((0, y), c)
        gavg = mix(env.g[0], env.g[1], 0.5)
        chf = CH * F0
        for y in range(HOR, H):
            dy = y - HOR
            if dy < 56:
                c = mix(env.hz, env.fogcol, dy / 56.0)
            else:
                c = fog_mix(gavg, chf / dy, env.fogcol)
            sa((0, y), c)
        pygame.transform.scale(col, (W, H), env.bg)
        env.bgb = env.bucket

    def make_sky_assets(self):
        PW = self.PW
        rng = random.Random(11)
        self.stars = []
        for _ in range(260):
            self.stars.append((rng.randrange(PW), rng.randrange(int(HOR * 0.62)), rng.randint(150, 255)))
        self.NJ = PW // 8
        self.mh = []
        for base, var in ((36, 28), (20, 22), (9, 12)):
            comps = [(n, var / (n / 4.0) ** 0.7, rng.uniform(0, TAU)) for n in (4, 9, 19, 41)]
            hs = []
            for j in range(self.NJ):
                x = j * 8
                h = base + sum(a * math.sin(TAU * n * x / PW + ph) for n, a, ph in comps)
                hs.append(max(5.0, h))
            self.mh.append(hs)
        # sprites
        R, S = 78, 2 * (78 + 70)
        sun = pygame.Surface((S, S), pygame.SRCALPHA)
        cx = cy = S // 2
        for r in range(R + 70, R, -6):
            a = int(40 * (1 - (r - R) / 70) ** 1.5)
            pygame.draw.circle(sun, (255, 100, 170, a), (cx, cy), r)
        for y in range(-R, R):
            half = int(math.sqrt(R * R - y * y))
            if y > 0 and (y % 16) < 1 + (y / R) * 7:
                continue
            col = mix((255, 236, 110), (255, 60, 150), (y + R) / (2 * R))
            pygame.draw.line(sun, col + (255,), (cx - half, cy + y), (cx + half, cy + y))
        self.sun_retro = sun.convert_alpha()
        plain = pygame.Surface((S, S), pygame.SRCALPHA)
        for r in range(R + 60, 40, -5):
            a = int(60 * (1 - (r - 40) / (R + 20)) ** 1.6) if r > 46 else 255
            pygame.draw.circle(plain, (255, 244, 200, clamp(a, 0, 255)), (cx, cy), r)
        pygame.draw.circle(plain, (255, 252, 226, 255), (cx, cy), 44)
        self.sun_plain = plain.convert_alpha()
        moon = pygame.Surface((S, S), pygame.SRCALPHA)
        for r in range(70, 34, -4):
            pygame.draw.circle(moon, (170, 180, 255, int(46 * (1 - (r - 34) / 36))), (cx, cy), r)
        pygame.draw.circle(moon, (228, 232, 250, 255), (cx, cy), 34)
        for dx, dy, rr in ((-10, -8, 7), (9, 6, 9), (-4, 14, 5)):
            pygame.draw.circle(moon, (200, 205, 230, 255), (cx + dx, cy + dy), rr)
        self.moon = moon.convert_alpha()
        self.clouds = []
        for tint in ((255, 255, 255), (255, 190, 215)):
            row = []
            for w_, h_ in ((170, 54), (120, 40), (210, 62)):
                sp = pygame.Surface((w_, h_), pygame.SRCALPHA)
                for _ in range(7):
                    ew = rng.randint(w_ // 4, w_ // 2)
                    eh = rng.randint(h_ // 3, h_ // 2 + 4)
                    ex = rng.randint(0, w_ - ew)
                    ey = h_ - eh - rng.randint(0, h_ // 3)
                    pygame.draw.ellipse(sp, tint + (225,), (ex, ey, ew, eh))
                row.append(sp.convert_alpha())
            self.clouds.append(row)
        self.cloud_list = [(rng.randrange(PW), rng.randint(40, 210), rng.randrange(3), rng.uniform(3, 9))
                           for _ in range(7)]

    def make_vignette(self):
        v = pygame.Surface((W, H), pygame.SRCALPHA)
        steps = 30
        for i in range(steps):
            a = int(150 * (1 - i / steps) ** 2.2)
            pygame.draw.rect(v, (10, 4, 28, a), (i * 3, i * 3, W - i * 6, H - i * 6), 3)
        d = 90
        strips = [((0, 0), v.subsurface((0, 0, W, d)).copy()),
                  ((0, H - d), v.subsurface((0, H - d, W, d)).copy()),
                  ((0, d), v.subsurface((0, d, d, H - 2 * d)).copy()),
                  ((W - d, d), v.subsurface((W - d, d, d, H - 2 * d)).copy())]
        return [(p, s.convert_alpha()) for p, s in strips]

    def draw_vig(self):
        for pos, s in self.vig:
            self.sf.blit(s, pos)

    def draw_sky(self, env, ang, t):
        sf = self.sf
        if env.bgb != env.bucket:
            self.build_bg(env)
        sf.blit(env.bg, (0, 0))
        PW = self.PW
        base = int(W / 2 - ang * F0) % PW
        if env.stars > 0.04:
            st = env.stars
            set_at = sf.set_at
            for px, py, b in self.stars:
                sx = (px + base) % PW
                if sx < W:
                    v = int(b * st)
                    set_at((sx, py), (v, v, min(255, v + 30)))
        sf.set_clip((0, 0, W, HOR))
        sy = env.sun_y()
        my = env.moon_y()
        cl = env.cloud
        if cl > 0.03:
            kk = clamp(env.nt * 1.6, 0.0, 1.0)
            for xp, y, vi, spd in self.cloud_list:
                sx = (xp + base + t * spd) % PW
                if sx > PW - 230:
                    sx -= PW
                if sx < W:
                    for ti, al in ((0, cl * (1 - kk)), (1, cl * kk)):
                        if al > 0.03:
                            sp = self.clouds[ti][vi]
                            sp.set_alpha(int(210 * al))
                            sf.blit(sp, (sx, y))
        if sy is not None and sy < HOR + 110:
            xp = int(PW * 0.27)
            sx = (xp + base) % PW
            if sx > PW - 200:
                sx -= PW
            if -160 < sx < W + 160:
                ap = clamp((HOR - sy - 120) / 80.0, 0.0, 1.0)
                S2 = self.sun_retro.get_width() // 2
                if ap < 1.0:
                    self.sun_retro.set_alpha(int(255 * (1 - ap)))
                    sf.blit(self.sun_retro, (sx - S2, sy - S2))
                if ap > 0.0:
                    self.sun_plain.set_alpha(int(255 * ap))
                    sf.blit(self.sun_plain, (sx - S2, sy - S2))
        if my is not None:
            xp = int(PW * 0.62)
            sx = (xp + base) % PW
            if sx > PW - 200:
                sx -= PW
            if -160 < sx < W + 160:
                S2 = self.moon.get_width() // 2
                sf.blit(self.moon, (sx - S2, my - S2))
        sf.set_clip(None)
        mh, NJ = self.mh, self.NJ
        x0 = base % 8 - 8
        xs = range(x0, W + 16, 8)
        for li in range(3):
            hs = mh[li]
            pts = [(x, HOR - hs[((x - base) // 8) % NJ]) for x in xs]
            pts.append((W + 16, HOR))
            pts.append((x0, HOR))
            pygame.draw.polygon(sf, env.mount[li], pts)

    def draw_menu_scene(self, t):
        """Sky + mountains + scrolling neon grid (garage)."""
        sf, env = self.sf, self.genv
        self.draw_sky(env, t * 0.05 + 0.4, t)
        sf.fill((30, 18, 60), (0, HOR + 60, W, H - HOR - 60))
        phase = (t * 0.5) % 1.0
        for k in range(0, 22):
            d = 150 * 1.28 ** (k - phase)
            y = HOR + F0 * CH / d
            if y > H:
                continue
            c = mix((255, 70, 170), (40, 24, 80), clamp((d - 150) / 1800, 0, 1))
            pygame.draw.line(sf, c, (0, y), (W, y), 1 if d > 500 else 2)
        dn, df = 140.0, 3200.0
        yn, yf = HOR + F0 * CH / dn, HOR + F0 * CH / df
        for j in range(-14, 15):
            c = (90, 50, 150) if j else (255, 110, 190)
            pygame.draw.line(sf, c, (W / 2 + j * 110 * F0 / df, yf), (W / 2 + j * 110 * F0 / dn, yn), 1)

    # -- 3D world -----------------------------------------------------------------
    def set_camera(self, world):
        car, a = world.car, world.cam
        c, s = math.cos(a), math.sin(a)
        d = world.cdist
        sh = world.shake + world.kick
        ox = math.sin(world.t * 43) * sh
        oy = math.sin(world.t * 61 + 1) * sh
        self.cam = (car.x - c * d, car.y - s * d, c, s, a, W / 2 + ox, HOR + oy, F0)

    def draw_world(self, world, q):
        env = self.env
        self.set_camera(world)
        self.glows = []
        self.draw_sky(env, world.cam, world.t)
        self.draw_road(world, q, env)
        self.draw_skids(world, env)
        self.draw_items(world, q, env)
        self.draw_fx(world)
        spd = world.car.speed
        if spd > 380:
            self.draw_streaks(min(1.0, (spd - 380) / 250))

    def _rowpts(self, d):
        cf, cr, nf, nr, h = d
        o = (-(h + CURB_W), -h, -3.0, 3.0, h, h + CURB_W)
        return [cr + nr * x for x in o], [cf + nf * x for x in o]

    def _clip(self, rr0, rf0, rr1, rf1, hx, hy, F):
        A, B = [], []
        CHF = CH * F
        for j in range(6):
            r0, f0, r1, f1 = rr0[j], rf0[j], rr1[j], rf1[j]
            if f0 < NEAR and f1 < NEAR:
                return None
            if f0 < NEAR:
                t = (NEAR - f0) / (f1 - f0)
                r0 += (r1 - r0) * t
                f0 = NEAR
            elif f1 < NEAR:
                t = (NEAR - f1) / (f0 - f1)
                r1 += (r0 - r1) * t
                f1 = NEAR
            A.append((hx + r0 * F / f0, hy + CHF / f0))
            B.append((hx + r1 * F / f1, hy + CHF / f1))
        return A, B

    def draw_road(self, world, q, env):
        sf, road, car = self.sf, world.road, world.car
        cx, cy, c, s, ang, hx, hy, F = self.cam
        ci = car.idx
        i0 = max(0, ci - 14)
        i1 = ci + int(q["ahead"] * self.detail)
        road.ensure(i1 + 6)
        pts, sns, css, hws = road.pts, road.sn, road.cs, road.hw
        CHF = CH * F
        CURB = road.CURB
        rows = []
        i = i0
        while i <= i1:                       # level of detail: fewer, longer segments far away
            rows.append(i)
            d = i - ci
            step = 1 if d < 48 else 2 if d < 92 else 4
            i = (i + step) // step * step
        n = len(rows)
        SC, RD, FN = [None] * n, [None] * n, [0.0] * n
        for k in range(n):
            i = rows[k]
            px, py = pts[i]
            dx, dy = px - cx, py - cy
            cf = dx * c + dy * s
            cr = dy * c - dx * s
            sn, cs_ = sns[i], css[i]
            nf = -sn * c + cs_ * s
            nr = sn * s + cs_ * c
            h = hws[i]
            o0 = h + CURB
            f0, f1, f2, f3, f4, f5 = (cf - nf * o0, cf - nf * h, cf - nf * 3.0,
                                      cf + nf * 3.0, cf + nf * h, cf + nf * o0)
            RD[k] = (cf, cr, nf, nr, h)
            mn = min(f0, f1, f2, f3, f4, f5)
            FN[k] = mn
            if mn >= NEAR:
                SC[k] = [(hx + (cr - nr * o0) * F / f0, hy + CHF / f0),
                         (hx + (cr - nr * h) * F / f1, hy + CHF / f1),
                         (hx + (cr - nr * 3.0) * F / f2, hy + CHF / f2),
                         (hx + (cr + nr * 3.0) * F / f3, hy + CHF / f3),
                         (hx + (cr + nr * h) * F / f4, hy + CHF / f4),
                         (hx + (cr + nr * o0) * F / f5, hy + CHF / f5)]
        poly = pygame.draw.polygon
        lane = Road.LANE
        for k in range(n - 2, -1, -1):
            A, B = SC[k], SC[k + 1]
            if A is None or B is None:
                ra = self._rowpts(RD[k])
                rb = self._rowpts(RD[k + 1])
                res = self._clip(ra[0], ra[1], rb[0], rb[1], hx, hy, F)
                if res is None:
                    continue
                A, B = res
            i = rows[k]
            step = rows[k + 1] - i
            fn = FN[k] if FN[k] < FN[k + 1] else FN[k + 1]
            if fn < NEAR:
                fn = NEAR
            lv = int(fn * 0.0625)
            L = env.lut(lv if lv < NLV else NLV - 1)
            if fn < GROUND_FAR:
                ga = L[(i >> 2) & 1]
                poly(sf, ga, ((-30, A[0][1]), A[0], B[0], (-30, B[0][1])))
                poly(sf, ga, ((W + 30, A[5][1]), A[5], B[5], (W + 30, B[5][1])))
            cc = L[2 + (((i >> 1) if step <= 2 else (i >> 2)) & 1)]
            poly(sf, cc, (A[0], B[0], B[1], A[1]))
            poly(sf, cc, (A[4], B[4], B[5], A[5]))
            poly(sf, L[4 + ((i // 3) & 1 if step == 1 else 0)], (A[1], B[1], B[4], A[4]))
            wide = hws[i] > 62.0
            if wide:                                          # solid yellow centre divider
                poly(sf, L[7], (A[2], B[2], B[3], A[3]))
                if step == 1 and fn < 1000 and (i // 3) % 2 == 0:
                    d0, d1 = RD[k], RD[k + 1]
                    for side in (-1, 1):                       # dashed lane dividers
                        pa = []
                        for d in (d0, d1):
                            for o in (side * (lane - 1.3), side * (lane + 1.3)):
                                rf = d[0] + d[2] * o
                                if rf < NEAR:
                                    break
                                pa.append((hx + (d[1] + d[3] * o) * F / rf, hy + CHF / rf))
                            else:
                                continue
                            break
                        if len(pa) == 4:
                            poly(sf, L[6], (pa[0], pa[1], pa[3], pa[2]))
            elif step == 1 and (i // 3) % 2 == 0 and fn < 1200:
                poly(sf, L[6], (A[2], B[2], B[3], A[3]))

    def draw_skids(self, world, env):
        cx, cy, c, s, ang, hx, hy, F = self.cam
        CHF = CH * F
        line = pygame.draw.line
        col = scale_col((22, 18, 38), 0.4 + 0.6 * env.light)
        sf = self.sf
        for x0, y0, x1, y1 in world.skids:
            dx, dy = x0 - cx, y0 - cy
            f0 = dx * c + dy * s
            ex, ey = x1 - cx, y1 - cy
            f1 = ex * c + ey * s
            if f0 < NEAR or f1 < NEAR or f0 > 1000:
                continue
            r0, r1 = dy * c - dx * s, ey * c - ex * s
            line(sf, col, (hx + r0 * F / f0, hy + CHF / f0),
                 (hx + r1 * F / f1, hy + CHF / f1), max(1, int(8 * F / f0)))

    def smoke_sprite(self, rad, kind):
        key = (rad, kind)
        sp = self.scache.get(key)
        if sp is None:
            col = ((225, 215, 235), (178, 142, 120), (74, 68, 86))[kind]
            sp = pygame.Surface((rad * 2 + 2, rad * 2 + 2), pygame.SRCALPHA)
            for k in range(rad, 0, -2):
                a = int(30 + 225 * (1 - k / rad) ** 0.7)
                pygame.draw.circle(sp, col + (a,), (rad + 1, rad + 1), k)
            self.scache[key] = sp
        return sp

    def glow_sprite(self, rad, kind, lvl):
        key = (rad, kind, lvl)
        sp = self.gcache.get(key)
        if sp is None:
            base = GLOWC[kind]
            k = (0.35, 0.65, 1.0)[lvl]
            sp = pygame.Surface((rad * 2, rad * 2))
            for r_ in range(rad, 0, -max(1, rad // 8)):
                a = ((1 - r_ / rad) ** 1.6) * k
                pygame.draw.circle(sp, (int(base[0] * a), int(base[1] * a), int(base[2] * a)),
                                   (rad, rad), r_)
            if len(self.gcache) > 300:
                self.gcache.clear()
            self.gcache[key] = sp
        return sp

    def proj_pt(self, ox, oy, a, f, r, z, S, pitch=0.0, roll=0.0):
        cx, cy, c, s, ang, hx, hy, F = self.cam
        fx, fy = math.cos(a), math.sin(a)
        f2 = (f + z * pitch) * S
        r2 = (r + z * roll) * S
        wx, wy = ox + fx * f2 - fy * r2, oy + fy * f2 + fx * r2
        dx, dy = wx - cx, wy - cy
        d = dx * c + dy * s
        if d < NEAR:
            return None
        sc = F / d
        return (hx + (dy * c - dx * s) * sc, hy + (CH - z * S) * sc, d)

    def add_glow(self, sx, sy, d, world_r, kind):
        rad = int(clamp(world_r * F0 / d, 4, 44)) // 2 * 2
        if rad >= 4 and -60 < sx < W + 60:
            self.glows.append((sx, sy, rad, kind))

    def draw_items(self, world, q, env):
        sf, road, car = self.sf, world.road, world.car
        cx, cy, c, s, ang, hx, hy, F = self.cam
        CHF = CH * F
        ahead = int(q["ahead"] * self.detail)
        i0 = max(0, car.idx - 16)
        i1 = car.idx + ahead
        items = []
        step = q["tree_step"] + (1 if self.detail < 0.7 else 0)
        for i in range((i0 // step) * step, i1, step):
            for tx, ty, size, col in road.trees(i):
                dx, dy = tx - cx, ty - cy
                f = dx * c + dy * s
                if f < NEAR * 2 or f > FAR:
                    continue
                sc = F / f
                sx = hx + (dy * c - dx * s) * sc
                if sx < -120 or sx > W + 120:
                    continue
                items.append((f, 0, (sx, hy + CHF / f, sc, size, col)))
        hws, sns, css = road.hw, road.sn, road.cs
        for i in range(((i0 + 4) // 5) * 5, i1, 5):
            px, py = road.pts[i]
            off = hws[i] + road.CURB + 26
            nx, ny = -sns[i], css[i]
            for side in (-1, 1):
                dx, dy = px + nx * off * side - cx, py + ny * off * side - cy
                f = dx * c + dy * s
                if f < NEAR * 2 or f > FAR * 0.9:
                    continue
                sc = F / f
                sx = hx + (dy * c - dx * s) * sc
                if -40 < sx < W + 40:
                    items.append((f, 1, (sx, hy + CHF / f, sc)))
        for p in world.smoke:
            dx, dy = p[0] - cx, p[1] - cy
            f = dx * c + dy * s
            if f < NEAR:
                continue
            sc = F / f
            items.append((f, 2, (hx + (dy * c - dx * s) * sc, hy + (CH - p[2]) * sc,
                                 p[7] * (2 - p[6]) * sc, p[6], p[8])))
        for v in world.traffic.v:
            dx, dy = v.x - cx, v.y - cy
            f = dx * c + dy * s
            if f < NEAR * 2 or f > FAR * 0.95:
                continue
            if abs(dy * c - dx * s) * F / f > W * 0.8:
                continue
            items.append((f, 4, v))
        dx, dy = car.x - cx, car.y - cy
        items.append((dx * c + dy * s, 3, None))
        items.sort(key=itemgetter(0), reverse=True)
        night = env.night_lvl
        for f, kind, d in items:
            if kind == 0:
                self.draw_tree(*d, f, env)
            elif kind == 1:
                self.draw_pole(*d, f, env)
            elif kind == 2:
                sx, sy, rad, life, sk = d
                rad = int(clamp(rad, 2, 90) // 3 * 3) or 3
                sp = self.smoke_sprite(rad, sk)
                sp.set_alpha(int(150 * life))
                sf.blit(sp, (sx - rad, sy - rad))
            elif kind == 4:
                self.draw_vehicle(d, f, env)
            else:
                self.draw_car(world, env)
        if night:
            lvl = night - 1
            for sx, sy, rad, gk in self.glows:
                sf.blit(self.glow_sprite(rad, gk, lvl), (sx - rad, sy - rad),
                        special_flags=pygame.BLEND_RGB_ADD)

    def draw_tree(self, sx, sy, sc, size, col, f, env):
        sf = self.sf
        k = size * sc
        if k < 2.5:
            return
        fg = env.fg
        col = env.tree(col)
        dark = fg(scale_col(col, 0.72), f)
        col = fg(col, f)
        pygame.draw.ellipse(sf, fg(scale_col((28, 20, 52), env.objk), f), (sx - k * 0.5, sy - k * 0.1, k, k * 0.2))
        if k > 14:
            pygame.draw.rect(sf, fg(scale_col((34, 24, 58), env.objk), f),
                             (sx - k * 0.06, sy - k * 0.28, k * 0.12, k * 0.3))
        tiers = ((0.2, 0.95, 0.5), (0.55, 1.4, 0.38)) if k > 14 else ((0.1, 1.1, 0.5),)
        for z0, z1, hw in tiers:
            by, ay = sy - z0 * k, sy - z1 * k
            pygame.draw.polygon(sf, col, ((sx, ay), (sx - hw * k, by), (sx + hw * k, by)))
            pygame.draw.polygon(sf, dark, ((sx, ay), (sx, by + k * 0.04), (sx + hw * k, by)))

    def draw_pole(self, sx, sy, sc, f, env):
        sf = self.sf
        fg = env.fg
        top = sy - 95 * sc
        pygame.draw.line(sf, fg(scale_col((40, 30, 70), env.objk), f), (sx, sy), (sx, top), max(1, int(3 * sc)))
        r = max(2, int(6 * sc))
        bulb = mix((235, 235, 245), (255, 120, 200), env.nt)
        pygame.draw.circle(sf, fg(mix((130, 130, 140), (130, 40, 120), env.nt), f), (sx, top), int(r * 1.8))
        pygame.draw.circle(sf, fg(bulb, f), (sx, top), r)
        if env.night_lvl and f < 1100:
            self.add_glow(sx, top, f, 40, 2)

    def draw_fx(self, world):
        if not world.fx:
            return
        cx, cy, c, s, ang, hx, hy, F = self.cam
        sf = self.sf
        line = pygame.draw.line
        for p in world.fx:
            x, y, z, vx, vy, vz, life, ml, kind, col, size = p
            dx, dy = x - cx, y - cy
            f = dx * c + dy * s
            if f < NEAR:
                continue
            sc = F / f
            sx, sy = hx + (dy * c - dx * s) * sc, hy + (CH - z) * sc
            if kind == 0:
                ex, ey, ez = dx - vx * 0.04, dy - vy * 0.04, z - vz * 0.04
                f2 = ex * c + ey * s
                if f2 < NEAR:
                    continue
                sc2 = F / f2
                col = mix((255, 110, 40), (255, 235, 150), clamp(life / ml, 0, 1))
                line(sf, col, (sx, sy), (hx + (ey * c - ex * s) * sc2, hy + (CH - ez) * sc2), 2)
            else:
                r = max(1, int(size * sc))
                pygame.draw.rect(sf, col, (sx - r, sy - r, 2 * r, 2 * r))

    def draw_streaks(self, k):
        sf = self.sf
        rnd = random.random
        for _ in range(int(16 * k)):
            a = rnd() * TAU
            r0 = 260 + rnd() * 260
            c, s = math.cos(a), math.sin(a)
            x0, y0 = W / 2 + c * r0, HOR + 200 + s * r0 * 1.2
            ln = 40 + rnd() * 60
            pygame.draw.line(sf, (170, 140, 210), (x0, y0), (x0 + c * ln, y0 + s * ln * 1.2), 1)

    # -- vehicles --------------------------------------------------------------------
    def draw_model(self, ox, oy, a, S, pitch, roll, model, colors, lk, tail, outline):
        cx, cy, c, s, ang, hx, hy, F = self.cam
        fx, fy = math.cos(a), math.sin(a)
        dx0, dy0 = ox - cx, oy - cy
        d0 = dx0 * c + dy0 * s
        l0 = dy0 * c - dx0 * s
        Af = (fx * c + fy * s) * S
        Ar = (fx * s - fy * c) * S
        Cf = (fy * c - fx * s) * S
        out = []
        for pts, kind, ck, bias in model:
            pp = []
            dsum = 0.0
            for f, r, z in pts:
                f2 = f + z * pitch
                r2 = r + z * roll
                d = d0 + f2 * Af + r2 * Ar
                if d < NEAR:
                    break
                sc = F / d
                pp.append((hx + (l0 + f2 * Cf + r2 * Af) * sc, hy + (CH - z * S) * sc))
                dsum += d
            else:
                (x0, y0), (x1, y1), (x2, y2), (x3, y3) = pp
                area = x0 * y1 - x1 * y0 + x1 * y2 - x2 * y1 + x2 * y3 - x3 * y2 + x3 * y0 - x0 * y3
                if area < 0:
                    out.append((dsum * 0.25 - (6 if bias else 0), pp, kind, ck))
        self.render_faces(out, colors, lk, tail, outline)

    def render_faces(self, out, colors, lk, tail, outline):
        out.sort(key=itemgetter(0), reverse=True)
        sf, poly = self.sf, pygame.draw.polygon
        for _, pp, kind, ck in out:
            col = colors[ck]
            if ck == "tail":
                shaded = tail
            elif ck == "head":
                shaded = col
            elif ck == "rim":
                shaded = scale_col(col, lk)
            else:
                shaded = scale_col(col, SHADE[kind] * lk)
            poly(sf, shaded, pp)
            if outline and ck == "body":
                poly(sf, scale_col(col, 0.5 * lk), pp, 1)

    def ground_poly(self, ox, oy, a, hl, hw, k, color, S):
        pp = [self.proj_pt(ox, oy, a, f * k, r * k, 0.0, S)
              for f, r in ((-hl, -hw), (-hl, hw), (hl, hw), (hl, -hw))]
        if None not in pp:
            pygame.draw.polygon(self.sf, color, [(p[0], p[1]) for p in pp])

    def draw_vehicle(self, v, f, env):
        lod = 0 if f < 300 else 1 if f < 700 else 2
        lk = env.objk
        tail = (255, 120, 130) if v.brk else (230, 36, 60)
        if lod < 2:
            self.ground_poly(v.x, v.y, v.a, v.L / 2 + 3, v.Wd / 2 + 2, 1.05, scale_col((20, 14, 38), 0.6 + 0.4 * lk), CAR_SCALE)
        self.draw_model(v.x, v.y, v.a, CAR_SCALE, 0.0, 0.0, get_model(v.vt, lod), v.cols, lk, tail, lod == 0)
        if env.night_lvl and lod < 2:
            fx, fy = math.cos(v.a), math.sin(v.a)
            cx, cy, c, s = self.cam[:4]
            back = (fx * c + fy * s) > 0
            hl = v.L / 2.0
            if back:
                rs = (0.0,) if v.kind == "bike" else (-v.Wd / 2 + 3, v.Wd / 2 - 3)
                for r in rs:
                    p = self.proj_pt(v.x, v.y, v.a, -hl, r, 8.0, CAR_SCALE)
                    if p:
                        self.add_glow(p[0], p[1], p[2], 16, 1)
            else:
                rs = (0.0,) if v.kind == "bike" else (-v.Wd / 2 + 3, v.Wd / 2 - 3)
                for r in rs:
                    p = self.proj_pt(v.x, v.y, v.a, hl, r, 8.0, CAR_SCALE)
                    if p:
                        self.add_glow(p[0], p[1], p[2], 22, 3)

    def draw_car(self, world, env):
        car = world.car
        spec = car.spec
        paint = world.paint
        lk = env.objk * (1.0 - 0.25 * world.dmg)
        glow = 1.0 if car.slip > 90 else 0.5
        hl, hw = spec["L"] / 2 + 4, spec["Wd"] / 2 + 3
        ground = env.a[0]
        ug = mix(paint[2], ground, max(0.1, 0.78 - 0.25 * glow - 0.35 * env.nt))
        self.ground_poly(car.x, car.y, car.a, hl, hw, 1.35, ug, CAR_SCALE)
        self.ground_poly(car.x, car.y, car.a, hl, hw, 1.05, (20, 14, 38), CAR_SCALE)
        model = spec.get("_model")
        if model is None:
            model = spec["_model"] = build_car_model(spec["L"], spec["Wd"], spec["bh"], spec["cab"], spec["wing"])
        colors = {"body": paint[1], "accent": paint[2], "glass": (34, 46, 84), "dark": (22, 18, 34),
                  "rim": (176, 176, 198), "tail": (230, 36, 60), "head": (255, 244, 190)}
        tail = (255, 120, 130) if world.gas < 0 else (230, 36, 60)
        self.draw_model(car.x, car.y, car.a, CAR_SCALE, world.pitch, world.roll, model, colors, lk, tail, True)
        if env.night_lvl:                              # headlight pools + tail glow
            for fd, wr in ((90, 38), (170, 52), (270, 66)):
                p = self.proj_pt(car.x, car.y, car.a, fd, 0.0, 0.0, 1.0)
                if p:
                    self.add_glow(p[0], p[1], p[2], wr, 0)
            for sd in (-1, 1):
                p = self.proj_pt(car.x, car.y, car.a, -spec["L"] / 2, sd * (spec["Wd"] / 2 - 4), 9.0, CAR_SCALE)
                if p:
                    self.add_glow(p[0], p[1], p[2], 14, 1)

    def draw_car_preview(self, cx, cy, scale, yaw, spec, paint):
        sf = self.sf
        cyw, syw = math.cos(yaw), math.sin(yaw)
        cp, sp = math.cos(0.42), math.sin(0.42)
        D = 170.0

        def P(f, r, z):
            zc = z - 8
            f2 = f * cyw - r * syw
            r2 = f * syw + r * cyw
            depth = f2 * cp - zc * sp + D
            up = f2 * sp + zc * cp
            k = scale / depth
            return (cx + r2 * k, cy - up * k, depth)

        ring = [P(math.cos(a) * 62, math.sin(a) * 62, 0) for a in [i * TAU / 48 for i in range(48)]]
        pygame.draw.polygon(sf, (30, 18, 62), [(p[0], p[1]) for p in ring])
        pygame.draw.polygon(sf, paint[2], [(p[0], p[1]) for p in ring], 3)
        ring2 = [P(math.cos(a) * 48, math.sin(a) * 48, 0) for a in [i * TAU / 48 for i in range(48)]]
        pygame.draw.polygon(sf, (110, 70, 190), [(p[0], p[1]) for p in ring2], 1)
        L, Wd = spec["L"], spec["Wd"]
        hl, hw = L / 2.0 + 4, Wd / 2.0 + 3
        for k, col in ((1.35, mix(paint[2], (30, 18, 62), 0.53)), (1.05, (20, 14, 38))):
            pp = [P(f * k, r * k, 0) for f, r in ((-hl, -hw), (-hl, hw), (hl, hw), (hl, -hw))]
            pygame.draw.polygon(sf, col, [(p[0], p[1]) for p in pp])
        model = spec.get("_model")
        if model is None:
            model = spec["_model"] = build_car_model(L, Wd, spec["bh"], spec["cab"], spec["wing"])
        colors = {"body": paint[1], "accent": paint[2], "glass": (34, 46, 84), "dark": (22, 18, 34),
                  "rim": (176, 176, 198), "tail": (230, 36, 60), "head": (255, 244, 190)}
        out = []
        for pts, kind, ck, bias in model:
            pp, dsum = [], 0.0
            for f, r, z in pts:
                p = P(f, r, z)
                pp.append((p[0], p[1]))
                dsum += p[2]
            area = 0.0
            for i in range(4):
                x0, y0 = pp[i]
                x1, y1 = pp[(i + 1) & 3]
                area += x0 * y1 - x1 * y0
            if area < 0:
                out.append((dsum / 4 - (6 if bias else 0), pp, kind, ck))
        self.render_faces(out, colors, 1.0, colors["tail"], True)


CURB_W = Road.CURB


# ----------------------------------------------------------------------------
# Menu widget (keyboard + mouse)
# ----------------------------------------------------------------------------
class Menu:
    def __init__(self, cx, y0, w=380, h=56, gap=12):
        self.cx, self.y0, self.w, self.h, self.gap = cx, y0, w, h, gap
        self.sel = 0
        self.items = []
        self.rects = []
        self.sfx = None

    def set(self, items):
        self.items = items
        self.rects = [pygame.Rect(self.cx - self.w // 2, self.y0 + i * (self.h + self.gap), self.w, self.h)
                      for i in range(len(items))]
        self.sel = int(clamp(self.sel, 0, max(0, len(items) - 1)))
        if items and not items[self.sel][2]:
            self.move(1)

    def move(self, d):
        n = len(self.items)
        for _ in range(n):
            self.sel = (self.sel + d) % n
            if self.items[self.sel][2]:
                return

    def event(self, e):
        old = self.sel
        res = None
        if e.type == pygame.KEYDOWN:
            if e.key in (pygame.K_UP, pygame.K_w):
                self.move(-1)
            elif e.key in (pygame.K_DOWN, pygame.K_s):
                self.move(1)
            elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                if self.items and self.items[self.sel][2]:
                    res = self.items[self.sel][0]
        elif e.type == pygame.MOUSEMOTION:
            for i, r in enumerate(self.rects):
                if r.collidepoint(e.pos) and self.items[i][2]:
                    self.sel = i
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            for i, r in enumerate(self.rects):
                if r.collidepoint(e.pos) and self.items[i][2]:
                    self.sel = i
                    res = self.items[i][0]
        if self.sfx:
            if res:
                self.sfx("select")
            elif self.sel != old:
                self.sfx("tick")
        return res

    def draw(self, r, t):
        for i, (key, label, en) in enumerate(self.items):
            rect = self.rects[i]
            sel = i == self.sel
            if sel:
                pulse = 0.5 + 0.5 * math.sin(t * 6)
                rect = rect.inflate(14, 4)
                r.panel(rect, (70, 18, 84), 225, 18, (255, int(90 + 70 * pulse), 200), 3)
                col = (255, 255, 255)
                for sd in (-1, 1):
                    x = rect.centerx + sd * (rect.w // 2 - 22)
                    pygame.draw.polygon(r.sf, (255, 214, 64), (
                        (x - sd * 6, rect.centery - 8), (x - sd * 6, rect.centery + 8),
                        (x - sd * 4, rect.centery)))
            else:
                r.panel(rect, (14, 8, 34), 160, 16, (110, 80, 170) if en else (60, 50, 80), 2)
                col = (225, 215, 240) if en else (110, 100, 130)
            r.text(r.f_btn, label, col, rect.center, "center", shadow=en)


# ----------------------------------------------------------------------------
# Application: state machine + HUD + screens
# ----------------------------------------------------------------------------
class App:
    def __init__(self):
        try:
            pygame.mixer.pre_init(22050, -16, 1, 512)
        except Exception:
            pass
        pygame.init()
        flags = pygame.SCALED | pygame.RESIZABLE
        try:
            self.screen = pygame.display.set_mode((W, H), flags, vsync=1)
        except Exception:
            try:
                self.screen = pygame.display.set_mode((W, H), flags)
            except Exception:
                self.screen = pygame.display.set_mode((W, H))
        pygame.display.set_caption("DRIFT 3D - Python")
        self.clock = pygame.time.Clock()
        self.store = Store()
        self.audio = Audio(self.store.data["sound"])
        self.env = Env(START_TOD)
        self.genv = Env(START_TOD, fixed=True)
        self.r = Renderer(self.screen, self.env, self.genv)
        self.show_fps = False
        self.fade = 1.0
        self.time = 0.0
        self.detail = 1.0
        self.ema = 0.008
        self.nframe = 0
        self.cd_last = None
        self.dim = pygame.Surface((W, H))
        self.dim.fill((10, 4, 30))
        self.dim.set_alpha(135)
        self.black = pygame.Surface((W, H))
        self.flash_surf = pygame.Surface((W, H))
        self.flash_surf.fill((255, 60, 50))
        self.gauge = [arc_poly(118, H - 112, 78, 96, 0.75 * math.pi + 1.5 * math.pi * i / 30 + 0.02,
                               0.75 * math.pi + 1.5 * math.pi * (i + 1) / 30 - 0.02) for i in range(30)]
        disc = pygame.Surface((224, 224), pygame.SRCALPHA)
        pygame.draw.circle(disc, (14, 8, 34, 165), (112, 112), 108)
        pygame.draw.circle(disc, (110, 80, 170, 255), (112, 112), 108, 2)
        self.disc = disc.convert_alpha()

        self.menu = Menu(W // 2, 240, 380, 54, 12)
        self.pause_menu = Menu(W // 2, 380)
        self.back_menu = Menu(W // 2, 800, 300, 56)
        self.res_menu = Menu(W // 2, 690)
        self.garage_menu = Menu(W // 2 + 150, 810, 250, 56)
        for m in (self.menu, self.pause_menu, self.back_menu, self.res_menu, self.garage_menu):
            m.sfx = self.audio.play
        self.world = None
        self.cd = 0.0
        self.result = None
        self.g_idx, self.g_paint = self.store.data["car"], self.store.data["paint"]
        self.new_demo()
        self.state = "menu"
        self.menu.sel = 1 if self.store.has_save() else 0
        self.audio.start_loops()

    # -- helpers -------------------------------------------------------------------
    @property
    def q(self):
        return QUALITY[self.store.data["quality"]]

    def apply_quality(self):
        for w in (self.world, self.demo):
            if w:
                w.set_quality(self.q)

    def new_demo(self):
        self.demo = World(self.store.data["car"], self.store.data["paint"], auto=True, q=self.q)
        self.demo_age = 0.0

    def goto(self, st):
        self.state = st
        self.fade = 1.0

    def start_run(self, state=None):
        d = self.store.data
        if state:
            self.world = World(state["car"], state["paint"], state=state, q=self.q)
            self.env.set(state.get("tod", START_TOD))
            self.cd = 1.4
        else:
            self.world = World(d["car"], d["paint"], q=self.q)
            self.env.set(START_TOD)
            self.cd = 3.4
        self.cd_last = None
        self.goto("play")

    def snapshot(self):
        snap = self.world.snapshot()
        snap["tod"] = self.env.tod
        return snap

    def finish_run(self):
        w = self.world
        score = int(w.score)
        rank = self.store.add_score(score, w.spec["name"], w.dist_m, max(w.best_chain, w.chain))
        self.store.clear_save()
        self.result = dict(score=score, dist=w.dist_m, chain=max(w.best_chain, w.chain),
                           t=w.t, rank=rank, car=w.spec["name"], crashes=w.crashes, near=w.nearmiss)
        return rank

    def toggle_sound(self):
        on = not self.store.data["sound"]
        self.store.data["sound"] = on
        self.store.save()
        self.audio.set_on(on)
        if on:
            self.audio.play("select")

    def quit(self):
        if self.state in ("play", "pause") and self.world is not None and self.cd <= 0.4 \
                and self.world.score >= 1:
            self.store.set_save(self.snapshot())
        pygame.quit()
        sys.exit()

    # -- events --------------------------------------------------------------------
    def handle(self, e):
        if e.type == pygame.QUIT:
            self.quit()
        if e.type == pygame.KEYDOWN:
            if e.key == pygame.K_F11:
                pygame.display.toggle_fullscreen()
            elif e.key == pygame.K_f and self.state != "garage":
                self.show_fps = not self.show_fps
            elif e.key == pygame.K_m:
                self.toggle_sound()
        getattr(self, "ev_" + self.state)(e)

    def ev_menu(self, e):
        key = self.menu.event(e)
        if key == "new":
            self.store.clear_save()
            self.start_run()
        elif key == "cont":
            self.start_run(self.store.data["save"])
        elif key == "garage":
            self.g_idx, self.g_paint = self.store.data["car"], self.store.data["paint"]
            self.garage_menu.sel = 0
            self.goto("garage")
        elif key == "scores":
            self.back_menu.sel = 0
            self.goto("scores")
        elif key == "quality":
            self.store.data["quality"] = (self.store.data["quality"] + 1) % len(QUALITY)
            self.store.save()
            self.apply_quality()
        elif key == "sound":
            self.toggle_sound()
        elif key == "help":
            self.back_menu.sel = 0
            self.goto("help")
        elif key == "exit":
            self.quit()

    def ev_scores(self, e):
        if (e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE) or self.back_menu.event(e):
            self.goto("menu")

    ev_help = ev_scores

    def ev_garage(self, e):
        n, np_ = len(CARS), len(PAINTS)
        old = (self.g_idx, self.g_paint)
        if e.type == pygame.KEYDOWN:
            if e.key in (pygame.K_LEFT, pygame.K_a):
                self.g_idx = (self.g_idx - 1) % n
            elif e.key in (pygame.K_RIGHT, pygame.K_d):
                self.g_idx = (self.g_idx + 1) % n
            elif e.key in (pygame.K_UP, pygame.K_w):
                self.g_paint = (self.g_paint - 1) % np_
            elif e.key in (pygame.K_DOWN, pygame.K_s):
                self.g_paint = (self.g_paint + 1) % np_
            elif e.key == pygame.K_ESCAPE:
                self.goto("menu")
                return
            elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.audio.play("select")
                self.garage_select()
                return
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            if pygame.Rect(10, 250, 70, 100).collidepoint(e.pos):
                self.g_idx = (self.g_idx - 1) % n
            elif pygame.Rect(W - 80, 250, 70, 100).collidepoint(e.pos):
                self.g_idx = (self.g_idx + 1) % n
            for i in range(np_):
                if self.swatch_rect(i).collidepoint(e.pos):
                    self.g_paint = i
        if (self.g_idx, self.g_paint) != old:
            self.audio.play("tick")
        key = None
        if e.type in (pygame.MOUSEMOTION, pygame.MOUSEBUTTONDOWN):
            key = self.garage_menu.event(e)
        if key == "select":
            self.garage_select()
        elif key == "back":
            self.goto("menu")

    def swatch_rect(self, i):
        n = len(PAINTS)
        x0 = W // 2 - (n * 52) // 2
        return pygame.Rect(x0 + i * 52, 742, 44, 44)

    def garage_select(self):
        d = self.store.data
        d["car"], d["paint"] = self.g_idx, self.g_paint
        self.store.save()
        self.new_demo()
        self.goto("menu")

    def ev_play(self, e):
        if e.type != pygame.KEYDOWN:
            return
        if e.key == pygame.K_ESCAPE:
            self.pause_menu.sel = 0
            self.goto("pause")
        elif e.key == pygame.K_p:
            self.world.auto = not self.world.auto
        elif e.key == pygame.K_r:
            self.finish_run()
            self.start_run()

    def ev_pause(self, e):
        if e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE:
            self.goto("play")
            return
        key = self.pause_menu.event(e)
        if key == "resume":
            self.goto("play")
        elif key == "restart":
            self.finish_run()
            self.start_run()
        elif key == "save":
            self.store.set_save(self.snapshot())
            self.new_demo()
            self.menu.sel = 1
            self.goto("menu")
        elif key == "end":
            self.finish_run()
            self.res_menu.sel = 0
            self.new_demo()
            self.goto("results")

    def ev_results(self, e):
        key = self.res_menu.event(e)
        if key == "again":
            self.start_run()
        elif key == "menu":
            self.menu.sel = 0
            self.goto("menu")

    # -- update --------------------------------------------------------------------
    def update(self, dt):
        self.time += dt
        self.fade = max(0.0, self.fade - dt * 3.5)
        st = self.state
        if st != "pause":
            self.env.advance(dt)
        if st == "play":
            self.update_play(dt)
        elif st in ("menu", "scores", "help", "results"):
            d = self.demo
            d.update(dt, (0, 1.0, False))
            self.demo_age += dt
            if d.stuck > 2.5 or self.demo_age > 120:
                self.new_demo()
        self.update_audio(dt)

    def update_audio(self, dt):
        a = self.audio
        self.demo.events.clear()
        if not a.ok:
            if self.world:
                self.world.events.clear()
            return
        a.music_tick(dt, {"play": 0.5, "pause": 0.2}.get(self.state, 0.32))
        w = self.world
        if self.state == "play" and w is not None:
            a.drive(self.cd <= 0.4, w.car.speed, w.gas, w.car.slip, w.offroad)
            for ev in w.events:
                k = ev[0]
                if k == "crash":
                    sev = ev[1]
                    a.play("crash" if sev > 120 else "bump", min(1.0, 0.4 + sev / 500.0))
                elif k == "near":
                    a.play("near", 0.7)
                elif k == "horn":
                    a.play("horn", 0.5)
                elif k == "pop":
                    a.play("pop", 0.6)
        else:
            a.drive(False, 0, 0, 0, False)
        if w is not None:
            w.events.clear()

    def update_play(self, dt):
        w = self.world
        if self.cd > 0:
            self.cd -= dt
            cd = self.cd
            lbl = "3" if cd > 2.4 else "2" if cd > 1.4 else "1" if cd > 0.4 else "GO!"
            if cd > 0 and lbl != self.cd_last:
                self.cd_last = lbl
                self.audio.play("go" if lbl == "GO!" else "beep", 0.8)
        keys = pygame.key.get_pressed()
        target = (keys[pygame.K_d] or keys[pygame.K_RIGHT]) - (keys[pygame.K_a] or keys[pygame.K_LEFT])
        gas = 1.0 if (keys[pygame.K_w] or keys[pygame.K_UP]) else 0.0
        if keys[pygame.K_s] or keys[pygame.K_DOWN]:
            gas = -0.6
        hb = bool(keys[pygame.K_SPACE])
        w.update(dt, (float(target), gas, hb), frozen=self.cd > 0.4)

    # -- drawing -------------------------------------------------------------------
    def draw(self):
        r, st = self.r, self.state
        r.detail = self.detail
        if st in ("play", "pause"):
            r.draw_world(self.world, self.q)
            if self.q["vig"]:
                r.draw_vig()
            fl = self.world.flash
            if fl > 0.02:
                self.flash_surf.set_alpha(int(110 * fl))
                self.screen.blit(self.flash_surf, (0, 0))
            self.draw_hud()
            if st == "pause":
                self.screen.blit(self.dim, (0, 0))
                self.draw_pause()
        elif st == "garage":
            self.draw_garage()
        else:
            r.draw_world(self.demo, self.q)
            if self.q["vig"]:
                r.draw_vig()
            self.screen.blit(self.dim, (0, 0))
            getattr(self, "draw_" + st)()
        if self.show_fps:
            r.text(r.f_xs, "{:.0f} FPS  detail {:.0f}%  cpu {:.1f} ms".format(
                self.clock.get_fps(), self.detail * 100, self.ema * 1000), (140, 255, 170), (W - 10, 4), "topright")
        if self.fade > 0:
            self.black.set_alpha(int(255 * self.fade))
            self.screen.blit(self.black, (0, 0))

    def title(self, y, size_font=None):
        r = self.r
        bob = math.sin(self.time * 1.6) * 4
        f = size_font or r.f_title
        r.text(f, "DRIFT", (255, 60, 160), (W // 2 + 6, y + bob + 6), "midtop", shadow=False)
        r.text(f, "DRIFT", (60, 220, 255), (W // 2 - 3, y + bob - 3), "midtop", shadow=False)
        r.text(f, "DRIFT", (255, 255, 255), (W // 2, y + bob), "midtop", shadow=False)

    def draw_menu(self):
        r = self.r
        self.title(30)
        r.text(r.f_s, " ".join("3D  PYTHON  EDITION".replace("  ", " | ")), (225, 150, 190),
               (W // 2, 205), "midtop")
        items = [("new", "NEW GAME", True),
                 ("cont", "CONTINUE" + ("   -   {:,}".format(int(self.store.data["save"]["score"]))
                                       if self.store.has_save() else ""), self.store.has_save()),
                 ("garage", "GARAGE", True),
                 ("scores", "HIGH SCORES", True),
                 ("quality", "GRAPHICS:  " + self.q["name"], True),
                 ("sound", "SOUND:  " + ("ON" if self.store.data["sound"] else "OFF"), True),
                 ("help", "HOW TO PLAY", True),
                 ("exit", "EXIT GAME", True)]
        self.menu.set(items)
        self.menu.draw(r, self.time)
        d = self.store.data
        r.text(r.f_s, "HIGH SCORE  {:,}".format(self.store.best), (255, 214, 64), (W // 2, H - 66), "midtop")
        r.text(r.f_xs, "CAR: {}  /  {}".format(CARS[d["car"]]["name"], PAINTS[d["paint"]][0]),
               (200, 190, 230), (W // 2, H - 36), "midtop")

    def draw_hud(self):
        r, w, sf = self.r, self.world, self.screen
        car = w.car
        env = self.env
        kmh = int(car.speed * 0.3)
        # score
        r.panel((14, 14, 236, 92), (14, 8, 34), 160, 14, (255, 90, 170))
        r.text(r.f_xs, "SCORE", (255, 150, 200), (28, 22))
        r.text(r.f_m, "{:,}".format(int(w.score)), (255, 214, 64), (28, 38))
        r.text(r.f_xs, "BEST {:,}".format(max(self.store.best, int(w.score))), (200, 190, 230), (28, 84))
        # combo
        r.panel((W - 184, 14, 170, 92), (14, 8, 34), 160, 14, (60, 220, 255))
        r.text(r.f_xs, "COMBO", (130, 230, 255), (W - 170, 22))
        r.text(r.f_m, "x{:.1f}".format(w.combo), (255, 255, 255), (W - 170, 38))
        pygame.draw.rect(sf, (40, 30, 80), (W - 170, 88, 142, 8), border_radius=4)
        fw = int(142 * (w.combo - 1) / 4)
        if fw > 1:
            pygame.draw.rect(sf, mix((60, 220, 255), (255, 80, 170), (w.combo - 1) / 4), (W - 170, 88, fw, 8),
                             border_radius=4)
        # damage + time of day
        r.text(r.f_xs, "DAMAGE", (255, 150, 150), (W - 184, 114))
        pygame.draw.rect(sf, (40, 30, 80), (W - 126, 117, 112, 7), border_radius=3)
        dw = int(112 * clamp(w.dmg, 0, 1))
        if dw > 1:
            pygame.draw.rect(sf, mix((255, 214, 64), (255, 60, 60), clamp(w.dmg, 0, 1)), (W - 126, 117, dw, 7),
                             border_radius=3)
        day = env.nt < 0.5
        pygame.draw.circle(sf, (255, 214, 90) if day else (225, 230, 250), (W - 176, 142), 6)
        r.text(r.f_xs, env.label, (225, 215, 240), (W - 164, 135))
        if w.auto:
            r.panel((W // 2 - 60, 16, 120, 30), (60, 20, 90), 200, 15, (255, 214, 64))
            r.text(r.f_xs, "AUTOPILOT", (255, 214, 64), (W // 2, 31), "center", shadow=False)
        if w.t < 14 and self.cd <= 0:
            a = int(255 * clamp((14 - w.t) / 3, 0, 1))
            r.text(r.f_xs, "W gas   S brake   A/D steer   SPACE handbrake   P auto   M sound   ESC pause",
                   (225, 215, 240), (W // 2, 250), "midtop", alpha=a)
        if w.lane_msg:
            a = int(140 + 115 * math.sin(self.time * 8))
            r.text(r.f_s, w.lane_msg, (255, 214, 64), (W // 2, 205), "center", alpha=clamp(a, 0, 255))
        if w.chain > 40:
            r.text(r.f_m, "+{:,}   x{:.1f}".format(int(w.chain), w.combo), (255, 214, 64), (W // 2, 160), "center")
        for txt, life, col in w.popups:
            r.text(r.f_m, txt, col, (W // 2, 540 - (1.6 - life) * 70), "center",
                   alpha=int(255 * min(1.0, life * 2)))
        # speedometer
        sf.blit(self.disc, (118 - 112, H - 112 - 112))
        frac = clamp(kmh / 240.0, 0, 1)
        lit = int(frac * 30 + 0.5)
        for i, p in enumerate(self.gauge):
            c = mix((60, 220, 255), (255, 80, 170), i / 29) if i < lit else (40, 32, 70)
            pygame.draw.polygon(sf, c, p)
        r.text(r.f_l, str(kmh), (255, 255, 255), (118, H - 124), "center")
        r.text(r.f_xs, "KM/H", (225, 215, 240), (118, H - 80), "center")
        # drift angle
        r.panel((W - 204, H - 110, 190, 96), (14, 8, 34), 160, 14, (255, 90, 170))
        r.text(r.f_xs, "DRIFT ANGLE", (255, 150, 200), (W - 190, H - 102))
        r.text(r.f_m, "{}°".format(int(w.drift_deg)), (255, 255, 255), (W - 190, H - 86))
        pygame.draw.rect(sf, (40, 30, 80), (W - 190, H - 40, 162, 8), border_radius=4)
        aw = int(162 * clamp(w.drift_deg / 70, 0, 1))
        if aw > 1:
            pygame.draw.rect(sf, mix((255, 214, 64), (255, 80, 120), clamp(w.drift_deg / 70, 0, 1)),
                             (W - 190, H - 40, aw, 8), border_radius=4)
        r.text(r.f_xs, "{:.2f} KM".format(w.dist_m / 1000.0), (200, 190, 230), (W - 190, H - 28))
        # countdown
        if self.cd > 0 and self.state == "play":
            cd = self.cd
            lbl = "3" if cd > 2.4 else "2" if cd > 1.4 else "1" if cd > 0.4 else "GO!"
            col = (255, 214, 64) if lbl != "GO!" else (80, 255, 170)
            r.text(r.f_xl, lbl, col, (W // 2, 300), "center")

    def draw_pause(self):
        r = self.r
        r.text(r.f_l, "PAUSED", (255, 255, 255), (W // 2, 250), "midtop")
        self.pause_menu.set([("resume", "RESUME", True), ("restart", "RESTART RUN", True),
                             ("save", "SAVE & QUIT TO MENU", True), ("end", "END RUN", True)])
        self.pause_menu.draw(r, self.time)
        r.text(r.f_xs, "ESC to resume  -  END RUN records your score", (200, 190, 230), (W // 2, 700), "midtop")

    def draw_scores(self):
        r = self.r
        r.text(r.f_l, "HIGH SCORES", (255, 214, 64), (W // 2, 40), "midtop")
        r.panel((30, 140, W - 60, 620), (14, 8, 34), 190, 18, (255, 90, 170), 2)
        r.text(r.f_xs, "#", (255, 150, 200), (52, 160))
        r.text(r.f_xs, "SCORE", (255, 150, 200), (92, 160))
        r.text(r.f_xs, "CAR", (255, 150, 200), (260, 160))
        r.text(r.f_xs, "DIST", (255, 150, 200), (400, 160), "topleft")
        r.text(r.f_xs, "DATE", (255, 150, 200), (W - 52, 160), "topright")
        sc = self.store.data["scores"]
        if not sc:
            r.text(r.f_btn, "NO RUNS YET", (225, 215, 240), (W // 2, 400), "center")
            r.text(r.f_s, "Go drift and set the first record!", (200, 190, 230), (W // 2, 445), "center")
        for i, e in enumerate(sc[:10]):
            y = 195 + i * 55
            hi = self.store.last_rank == i + 1
            if hi:
                r.panel((40, y - 6, W - 80, 46), (255, 80, 170), 70, 12, (255, 214, 64), 2)
            col = (255, 214, 64) if i == 0 else (255, 255, 255)
            r.text(r.f_m if i < 3 else r.f_btn, str(i + 1), col, (52, y), shadow=False)
            r.text(r.f_btn, "{:,}".format(e["score"]), col, (92, y + 2))
            r.text(r.f_s, e["car"], (225, 215, 240), (260, y + 8))
            r.text(r.f_s, "{:.2f} km".format(e["dist"] / 1000.0), (225, 215, 240), (400, y + 8))
            r.text(r.f_xs, e["date"][5:], (180, 170, 210), (W - 52, y + 12), "topright")
        self.back_menu.set([("back", "BACK", True)])
        self.back_menu.draw(r, self.time)

    def draw_help(self):
        r = self.r
        r.text(r.f_l, "HOW TO PLAY", (255, 214, 64), (W // 2, 40), "midtop")
        r.panel((30, 140, W - 60, 620), (14, 8, 34), 190, 18, (60, 220, 255), 2)
        rows = [("W / UP", "Gas"), ("S / DOWN", "Brake / reverse"), ("A D / LEFT RIGHT", "Steer"),
                ("SPACE", "Handbrake - hold and steer to slide"), ("P", "Toggle autopilot"),
                ("R", "Restart run (records score)"), ("ESC", "Pause menu"),
                ("M", "Sound on / off"), ("F / F11", "FPS / fullscreen")]
        for i, (k, v) in enumerate(rows):
            y = 165 + i * 38
            r.text(r.f_s, k, (255, 214, 64), (56, y))
            r.text(r.f_s, v, (235, 228, 250), (250, y))
        tips = ["Slide sideways to earn drift points.",
                "Keep sliding to raise the combo up to x5.",
                "Points bank when you straighten out.",
                "Squeeze past traffic for NEAR MISS bonuses.",
                "Crashes wreck your chain and damage the car.",
                "The road narrows to 2 lanes - watch for the warning.",
                "Save & Quit from the pause menu to Continue later."]
        for i, t in enumerate(tips):
            r.text(r.f_s, "-  " + t, (200, 190, 230), (56, 535 + i * 30))
        self.back_menu.set([("back", "BACK", True)])
        self.back_menu.draw(r, self.time)

    def draw_results(self):
        r, res = self.r, self.result
        r.text(r.f_l, "RUN COMPLETE", (255, 255, 255), (W // 2, 90), "midtop")
        r.panel((50, 190, W - 100, 470), (14, 8, 34), 200, 20, (255, 214, 64), 3)
        r.text(r.f_xs, "FINAL SCORE", (255, 150, 200), (W // 2, 215), "midtop")
        r.text(r.f_xl, "{:,}".format(res["score"]), (255, 214, 64), (W // 2, 232), "midtop")
        if res["rank"] == 1:
            r.text(r.f_btn, "NEW HIGH SCORE!", (80, 255, 170), (W // 2, 390), "midtop")
        elif res["rank"]:
            r.text(r.f_btn, "LEADERBOARD  #{}".format(res["rank"]), (60, 220, 255), (W // 2, 390), "midtop")
        else:
            r.text(r.f_s, "Score at least 10 to make the board", (200, 190, 230), (W // 2, 395), "midtop")
        rows = [("CAR", res["car"]), ("DISTANCE", "{:.2f} km".format(res["dist"] / 1000.0)),
                ("BEST CHAIN", "{:,}".format(int(res["chain"]))),
                ("NEAR MISSES / CRASHES", "{} / {}".format(res["near"], res["crashes"])),
                ("TIME", "{}:{:02d}".format(int(res["t"]) // 60, int(res["t"]) % 60))]
        for i, (k, v) in enumerate(rows):
            y = 440 + i * 38
            r.text(r.f_s, k, (200, 190, 230), (84, y))
            r.text(r.f_s, v, (255, 255, 255), (W - 84, y), "topright")
        self.res_menu.set([("again", "PLAY AGAIN", True), ("menu", "MAIN MENU", True)])
        self.res_menu.draw(r, self.time)

    def draw_garage(self):
        r, sf = self.r, self.screen
        r.draw_menu_scene(self.time)
        spec, paint = CARS[self.g_idx], PAINTS[self.g_paint]
        r.text(r.f_l, "GARAGE", (255, 255, 255), (W // 2, 24), "midtop")
        r.draw_car_preview(W // 2, 360, 1000, self.time * 0.7, spec, paint)
        for sd, x in ((-1, 44), (1, W - 44)):
            hot = pygame.Rect(10 if sd < 0 else W - 80, 250, 70, 100).collidepoint(pygame.mouse.get_pos())
            col = (255, 214, 64) if hot else (255, 120, 200)
            pygame.draw.polygon(sf, col, ((x + sd * 14, 300), (x - sd * 14, 270), (x - sd * 14, 330)))
        r.text(r.f_m, spec["name"], paint[1] if paint[1][0] + paint[1][1] > 180 else (255, 255, 255),
               (W // 2, 470), "midtop")
        r.text(r.f_s, spec["tag"], (225, 215, 240), (W // 2, 520), "midtop")
        r.text(r.f_xs, "{} / {}".format(self.g_idx + 1, len(CARS)), (180, 170, 210), (W // 2, 548), "midtop")
        r.panel((90, 574, W - 180, 150), (14, 8, 34), 175, 14, (110, 80, 170))
        for i, (nm, v) in enumerate(zip(STAT_NAMES, spec["stats"])):
            y = 586 + i * 28
            r.text(r.f_xs, nm, (225, 215, 240), (110, y))
            pygame.draw.rect(sf, (40, 30, 80), (230, y + 2, 240, 12), border_radius=6)
            pygame.draw.rect(sf, mix((60, 220, 255), (255, 80, 170), v), (230, y + 2, int(240 * v), 12),
                             border_radius=6)
        for i, p in enumerate(PAINTS):
            rc = self.swatch_rect(i)
            pygame.draw.rect(sf, p[1], rc, border_radius=10)
            pygame.draw.rect(sf, p[2], rc.inflate(-26, -26), border_radius=4)
            if i == self.g_paint:
                pygame.draw.rect(sf, (255, 214, 64), rc.inflate(8, 8), 3, border_radius=13)
        r.text(r.f_xs, "PAINT: " + paint[0] + "   (UP / DOWN)", (200, 190, 230), (W // 2, 792), "midtop")
        self.garage_menu.cx = W // 2
        self.garage_menu.set([("select", "SELECT CAR", True), ("back", "BACK", True)])
        self.garage_menu.rects = [pygame.Rect(W // 2 - 270, 822, 260, 54), pygame.Rect(W // 2 + 10, 822, 260, 54)]
        self.garage_menu.draw(r, self.time)
        if (self.g_idx, self.g_paint) == (self.store.data["car"], self.store.data["paint"]):
            r.text(r.f_xs, "EQUIPPED", (80, 255, 170), (W // 2, 886), "midtop")

    # -- loop ----------------------------------------------------------------------
    def adapt(self, work):
        """Adaptive detail: shave draw distance when frames get expensive, restore when cheap."""
        self.ema += (work - self.ema) * 0.1
        self.nframe += 1
        if self.nframe % 30 == 0:
            if self.ema > 0.0135 and self.detail > 0.45:
                self.detail = max(0.45, self.detail - 0.06)
            elif self.ema < 0.008 and self.detail < 1.0:
                self.detail = min(1.0, self.detail + 0.03)

    def run(self):
        while True:
            if not pygame.display.get_active():           # minimised: idle, no drawing
                for e in pygame.event.get():
                    self.handle(e)
                self.clock.tick(10)
                continue
            cap = FPS if self.state in ("play", "pause") else 45
            dt = min(self.clock.tick(cap) / 1000.0, 1 / 20)
            for e in pygame.event.get():
                self.handle(e)
            t0 = time.perf_counter()
            self.update(dt)
            self.draw()
            self.adapt(time.perf_counter() - t0)
            pygame.display.flip()


if __name__ == "__main__":
    App().run()
