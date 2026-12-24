"""Corner Lab: builds the Assetto Corsa training track and the app's corner data.

    pip install numpy pillow
    python build_track.py            -> dist/CornerLab.zip

To add or change a corner, edit CORNERS and run it again. The track mesh and the
app's timing data both come from the same centreline, so they cannot disagree.

Coordinates are Assetto Corsa's: metres, +Y up. Heading 0 points along +Z, and a
positive turn is to the left (towards +X).
"""
import io
import json
import math
import shutil
import struct
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).parent
BUILD = ROOT / "build"
DIST = ROOT / "dist"
TRACK_ID = "corner_lab"
VERSION = "0.0.1"

ROAD_HALF = 5.0        # road is 10 m wide
SHOULDER = 4.0         # grass next to the road slopes down to the field over this distance
FIELD_Y = -0.15        # field sits below the road, otherwise the two surfaces flicker
BEHIND_SPAWN = 40.0
ROLL_IN = 60.0         # spawn -> timing line: time for the car to settle after respawning
AFTER_FINISH = 150.0
FIELD_MARGIN = 500.0


def straight(length):
    return length, 0.0, 0.0


def arc(degrees, radius, end_radius=None):
    """Positive degrees = left. A different end_radius gives a tightening/opening corner."""
    sign = math.copysign(1, degrees)
    k0, k1 = 1 / radius, 1 / (end_radius or radius)
    return math.radians(abs(degrees)) / ((k0 + k1) / 2), sign * k0, sign * k1


# approach: spawn -> turn-in. exit: end of corner -> finish line. speed is km/h at spawn.
CORNERS = [
    dict(id="hairpin", name="Hairpin", approach=200, exit=130, speed=100, gear=3,
         tip="Brake in a straight line, then ease off the brake as you turn in.",
         shape=[arc(-180, 15)]),
    dict(id="medium", name="Medium", approach=190, exit=130, speed=130, gear=4,
         tip="One smooth steering input. Hold it steady until you can unwind.",
         shape=[arc(90, 50)]),
    dict(id="sweeper", name="Fast sweeper", approach=200, exit=150, speed=150, gear=4,
         tip="Slow down a little, early. Then stay calm: no sudden lift mid-corner.",
         shape=[arc(-90, 100)]),
    dict(id="tightening", name="Tightening", approach=190, exit=130, speed=120, gear=3,
         tip="Be patient. It gets tighter, so wait before going to the throttle.",
         shape=[arc(130, 60, 25)]),
    dict(id="chicane", name="Chicane", approach=190, exit=130, speed=110, gear=3,
         tip="Give up some of the first corner to get the second one right.",
         shape=[arc(-45, 30), straight(10), arc(45, 30)]),
]


# ---------------------------------------------------------------- geometry

def centreline(segments, step=0.02, keep=1.0):
    """Integrate curvature into points [s, x, z, heading], one per metre."""
    x = z = h = s = 0.0
    out = [(s, x, z, h)]
    per = round(keep / step)
    n = 0
    for length, k0, k1 in segments:
        count = max(1, round(length / step))
        d = length / count
        for i in range(count):
            k = k0 + (k1 - k0) * (i + 0.5) / count
            mid = h + k * d / 2
            x += math.sin(mid) * d
            z += math.cos(mid) * d
            h += k * d
            s += d
            n += 1
            if n % per == 0:
                out.append((s, x, z, h))
    return np.array(out)


def build_corners():
    built, cursor_x = [], 0.0
    for spec in CORNERS:
        segs = [straight(BEHIND_SPAWN + spec["approach"]), *spec["shape"],
                straight(spec["exit"] + AFTER_FINISH)]
        pts = centreline(segs)
        margin = 60.0
        pts[:, 1] += cursor_x + margin - pts[:, 1].min()
        cursor_x = pts[:, 1].max() + margin
        turn_in = BEHIND_SPAWN + spec["approach"]
        corner_end = turn_in + sum(s[0] for s in spec["shape"])
        built.append(dict(spec, pts=pts, spawn=BEHIND_SPAWN, start=BEHIND_SPAWN + ROLL_IN,
                          turn_in=turn_in, corner_end=corner_end,
                          finish=corner_end + spec["exit"]))
    return built


def at(pts, s, lateral=0.0):
    """World x, z, heading at distance s. Positive lateral = left of the centreline."""
    x, z, h = (np.interp(s, pts[:, 0], pts[:, i]) for i in (1, 2, 3))
    return x + math.cos(h) * lateral, z - math.sin(h) * lateral, h


class Mesh:
    def __init__(self, name, material, shadows=False):
        self.name, self.material, self.shadows = name, material, shadows
        self.v, self.i = [], []

    def vert(self, p, n, uv):
        self.v.append((*p, *n, *uv, 1.0, 0.0, 0.0))
        return len(self.v) - 1

    def quad(self, a, b, c, d):
        self.i += [a, b, c, a, c, d]


def ribbon(name, material, pts, lat_r, y_r, lat_l, y_l, u, v_len, v_offset=0.0):
    """Strip following the centreline. lat_r must be to the right of lat_l."""
    m = Mesh(name, material)
    slope = (y_l - y_r) / (lat_l - lat_r)
    norm = math.hypot(1, slope)
    for s, x, z, h in pts:
        c, sn = math.cos(h), math.sin(h)
        n = (-slope * c / norm, 1 / norm, slope * sn / norm)
        for lat, y, uu in ((lat_r, y_r, u[0]), (lat_l, y_l, u[1])):
            m.vert((x + c * lat, y, z - sn * lat), n, (uu, (s + v_offset) / v_len))
    for k in range(len(pts) - 1):
        r0, l0, r1, l1 = 2 * k, 2 * k + 1, 2 * k + 2, 2 * k + 3
        m.quad(r0, r1, l1, l0)
    return m


def field(name, x0, x1, z0, z1, cell=50.0):
    m = Mesh(name, "grass")
    nx, nz = math.ceil((x1 - x0) / cell), math.ceil((z1 - z0) / cell)
    for j in range(nz + 1):
        for i in range(nx + 1):
            x, z = x0 + i * cell, z0 + j * cell
            m.vert((x, FIELD_Y, z), (0, 1, 0), (x / 12, z / 12))
    for j in range(nz):
        for i in range(nx):
            a = j * (nx + 1) + i
            m.quad(a, a + nx + 1, a + nx + 2, a + 1)
    return m


def add_cone(m, x, y, z, height=0.75, radius=0.2, sides=10):
    for k in range(sides):
        a0, a1 = (2 * math.pi * q / sides for q in (k, k + 1))
        am = (a0 + a1) / 2
        n = np.array([math.sin(am), radius / height, math.cos(am)])
        n = n / np.linalg.norm(n)
        p0 = (x + math.sin(a0) * radius, y, z + math.cos(a0) * radius)
        p1 = (x + math.sin(a1) * radius, y, z + math.cos(a1) * radius)
        i0, i1 = m.vert(p0, n, (0.1, 0.98)), m.vert(p1, n, (0.9, 0.98))
        i2 = m.vert((x, y + height, z), n, (0.5, 0.02))
        m.i += [i0, i1, i2]


def build_meshes(corners):
    # Collision comes from the name: "<number><SURFACE KEY>...". Names without a leading
    # number are visual only, so clipping a cone does not wreck the run.
    meshes = []
    for idx, c in enumerate(corners):
        pts, tag = c["pts"], f"{idx}_{c['id']}"
        meshes.append(ribbon(f"1ROAD_{tag}", "road", pts, -ROAD_HALF, 0, ROAD_HALF, 0, (0, 1), 10))
        edge = ROAD_HALF + SHOULDER
        w = SHOULDER / 12
        meshes.append(ribbon(f"1GRASS_{tag}_l", "grass", pts, ROAD_HALF, 0, edge, FIELD_Y - 0.02, (0, w), 12))
        meshes.append(ribbon(f"1GRASS_{tag}_r", "grass", pts, -edge, FIELD_Y - 0.02, -ROAD_HALF, 0, (0, w), 12))

        for label, s in (("start", c["start"]), ("finish", c["finish"])):
            line = np.array([(q, *at(pts, q)) for q in (s, s + 0.6)])
            meshes.append(ribbon(f"LINE_{tag}_{label}", "paint", line,
                                 -ROAD_HALF + .3, .012, ROAD_HALF - .3, .012, (0, 1), 1))

        cones = Mesh(f"CONES_{tag}", "cone", shadows=True)

        def place(s, lateral, count=1):
            for q in range(count):
                x, z, _ = at(pts, s + q * 1.2, lateral)
                add_cone(cones, x, -0.02, z)

        side = ROAD_HALF + 0.7
        for s in (c["start"], c["finish"]):
            for sign in (-1, 1):
                place(s, sign * side, 2)
        # Distance markers before turn-in: 3 cones = 100 m, 2 = 50 m, 1 = turn-in.
        first_turn = math.copysign(1, c["shape"][0][1])
        for metres, count in ((100, 3), (50, 2), (0, 1)):
            place(c["turn_in"] - metres, -first_turn * side, count)
        # One cone on the inside, halfway round each arc, and a tall row round the outside.
        # A flat corner is nearly invisible from the driver's seat without the outside row.
        s = c["turn_in"]
        for length, k0, k1 in c["shape"]:
            if k0:
                place(s + length / 2, math.copysign(side, k0))
                gaps = max(3, round(length / 8))
                for q in range(1, gaps + 1):
                    x, z, _ = at(pts, s + length * q / gaps, -math.copysign(side + 0.5, k0))
                    add_cone(cones, x, -0.03, z, height=1.3, radius=0.3)
            s += length
        meshes.append(cones)

    xs = np.concatenate([c["pts"][:, 1] for c in corners])
    zs = np.concatenate([c["pts"][:, 2] for c in corners])
    meshes.append(field("1GRASS_field", xs.min() - FIELD_MARGIN, xs.max() + FIELD_MARGIN,
                        zs.min() - FIELD_MARGIN, zs.max() + FIELD_MARGIN))
    return meshes


# ---------------------------------------------------------------- textures

def noise(size, seed, cells):
    """Tileable noise: random grids, wrapped, then enlarged and summed."""
    rng = np.random.default_rng(seed)
    total = np.zeros((size, size), np.float32)
    for cell, weight in cells:
        grid = np.pad(rng.random((cell, cell)).astype(np.float32), 2, mode="wrap")
        scale = size // cell
        img = Image.fromarray(grid).resize(((cell + 4) * scale,) * 2, Image.BICUBIC)
        total += (np.asarray(img)[2 * scale:2 * scale + size, 2 * scale:2 * scale + size] - .5) * weight
    return total


def png(array_or_image):
    img = array_or_image
    if not isinstance(img, Image.Image):
        img = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def build_textures():
    size = 1024
    grain = noise(size, 1, ((512, 26), (128, 10), (16, 10)))
    road = np.stack([78 + grain, 79 + grain, 82 + grain], -1)
    edge = int(size * 0.15 / 10)
    inset = int(size * 0.10 / 10)
    for a in (inset, size - inset - edge):
        road[:, a:a + edge] = 215 + grain[:, a:a + edge, None] * .5
    blades = noise(size, 2, ((512, 34), (128, 22), (32, 18), (8, 14)))
    grass = np.stack([74 + blades * .9, 98 + blades, 48 + blades * .6], -1)

    cone = Image.new("RGB", (64, 64), (226, 84, 22))
    ImageDraw.Draw(cone).rectangle((0, 26, 64, 40), fill=(240, 240, 236))
    return {
        "road.png": png(road), "grass.png": png(grass), "cone.png": png(cone),
        "paint.png": png(Image.new("RGB", (16, 16), (225, 225, 222))),
    }


# ---------------------------------------------------------------- KN5 (AC's 3D format, version 5)

MATERIALS = [  # name, texture, ambient, diffuse, specular, specular exponent
    ("road", "road.png", .42, .38, .06, 12),
    ("grass", "grass.png", .42, .38, 0, 1),
    ("paint", "paint.png", .45, .40, .05, 10),
    ("cone", "cone.png", .50, .45, .05, 10),
]


def kn5(textures, meshes, empties):
    out = io.BytesIO()
    w = out.write

    def num(fmt, *vals):
        w(struct.pack("<" + fmt, *vals))

    def text(s):
        b = s.encode()
        num("I", len(b))
        w(b)

    w(b"sc6969")
    num("I", 5)
    num("I", len(textures))
    for name, blob in textures.items():
        num("I", 1)
        text(name)
        num("I", len(blob))
        w(blob)

    num("I", len(MATERIALS))
    for name, tex, amb, dif, spec, exp in MATERIALS:
        text(name)
        text("ksPerPixel")
        num("B?I", 0, False, 0)
        props = dict(ksAmbient=amb, ksDiffuse=dif, ksSpecular=spec, ksSpecularEXP=exp,
                     ksEmissive=0.0, ksAlphaRef=0.0)
        num("I", len(props))
        for key, val in props.items():
            text(key)
            num("10f", val, *([0.0] * 9))
        num("I", 1)
        text("txDiffuse")
        num("I", 0)
        text(tex)

    def node(name, children, matrix):
        num("I", 1)
        text(name)
        num("I?", children, True)
        num("16f", *matrix)

    identity = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
    node(TRACK_ID, len(meshes) + len(empties), identity)
    for name, x, y, z, h in empties:   # rows: right-handed basis with local +Z = forward
        c, s = math.cos(h), math.sin(h)
        node(name, 0, (c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, x, y, z, 1))
    mat_index = {m[0]: i for i, m in enumerate(MATERIALS)}
    for m in meshes:
        verts = np.array(m.v, np.float32)
        idx = np.array(m.i, np.uint32)
        assert len(verts) < 65536 and idx.max() < len(verts), m.name
        lo, hi = verts[:, :3].min(0), verts[:, :3].max(0)
        num("I", 2)
        text(m.name)
        num("I????", 0, True, m.shadows, True, False)
        num("I", len(verts))
        w(verts.astype("<f4").tobytes())
        num("I", len(idx))
        w(idx.astype("<u2").tobytes())
        num("II2f", mat_index[m.material], 0, 0.0, 0.0)
        num("4f", *((lo + hi) / 2), float(np.linalg.norm(hi - lo) / 2))
        num("?", True)
    return out.getvalue()


# ---------------------------------------------------------------- text files

SURFACES = """\
; "extended-" switches on Custom Shaders Patch track physics, needed for the section below.
[SURFACE_0]
KEY=ROAD
FRICTION=0.98
DAMPING=0
WAV=
WAV_PITCH=extended-0
FF_EFFECT=NULL
DIRT_ADDITIVE=0
IS_VALID_TRACK=1
BLACK_FLAG_TIME=0
SIN_HEIGHT=0
SIN_LENGTH=0
IS_PITLANE=0
VIBRATION_GAIN=0
VIBRATION_LENGTH=0

[SURFACE_1]
KEY=GRASS
FRICTION=0.6
DAMPING=0.1
WAV=grass.wav
WAV_PITCH=0
FF_EFFECT=1
DIRT_ADDITIVE=1
IS_VALID_TRACK=0
BLACK_FLAG_TIME=0
SIN_HEIGHT=0.03
SIN_LENGTH=0.5
IS_PITLANE=0
VIBRATION_GAIN=0.2
VIBRATION_LENGTH=0.6

; Lets the Corner Lab app move the car back to the start.
[_SCRIPTING_PHYSICS]
ALLOW_APPS=1
"""


def corner_lua(corners):
    lines = ["-- Generated by build_track.py. Do not edit by hand.",
             f"return {{ track = '{TRACK_ID}', halfWidth = {ROAD_HALF}, corners = {{"]
    for c in corners:
        pts = ",".join(f"{{{s:.3f},{x:.3f},{z:.3f},{h:.5f}}}" for s, x, z, h in c["pts"])
        lines.append(
            f"{{ id='{c['id']}', name='{c['name']}', tip='{c['tip']}', speed={c['speed']}, gear={c['gear']}, "
            f"spawn={c['spawn']:.3f}, start={c['start']:.3f}, finish={c['finish']:.3f}, "
            f"turnIn={c['turn_in']:.3f}, cornerEnd={c['corner_end']:.3f}, bends={sum(1 for a in c['shape'] if a[1])},\n  pts={{{pts}}} }},")
    lines.append("} }")
    return "\n".join(lines) + "\n"


def draw_map(corners, size, line, colour, background=None, labels=False):
    pts = np.concatenate([c["pts"][:, 1:3] for c in corners])
    pad = 40
    lo, hi = pts.min(0) - pad, pts.max(0) + pad
    scale = max((hi - lo) / np.array(size))
    k = 2
    img = Image.new("RGBA", (size[0] * k, size[1] * k), background or (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    off = (np.array(size) - (hi - lo) / scale) / 2
    for c in corners:
        xy = [tuple(((p - lo) / scale + off) * k) for p in c["pts"][:, 1:3]]
        d.line(xy, fill=colour, width=line * k, joint="curve")
    return img.resize(size, Image.LANCZOS), lo - off * scale, scale


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.replace("\n", "\r\n").encode())


def main():
    corners = build_corners()
    meshes = build_meshes(corners)

    empties = []
    for i, c in enumerate(corners[:2]):
        x, z, h = at(c["pts"], c["spawn"])
        for kind in ("AC_PIT", "AC_START", "AC_HOTLAP_START"):
            if kind != "AC_HOTLAP_START" or i == 0:
                empties.append((f"{kind}_{i}", x, 1.0, z, h))
    # AC wants a lap line to exist. It is parked out in the field so its lap timer never triggers.
    x, z = corners[0]["pts"][:, 1].min() - 300, corners[0]["pts"][:, 2].min() - 300
    empties += [("AC_TIME_0_L", x + 5, 1.0, z, 0.0), ("AC_TIME_0_R", x - 5, 1.0, z, 0.0)]

    shutil.rmtree(BUILD, ignore_errors=True)
    track = BUILD / "content" / "tracks" / TRACK_ID
    app = BUILD / "apps" / "lua" / "CornerLab"
    write(track / f"{TRACK_ID}.kn5", kn5(build_textures(), meshes, empties))
    write(track / "data" / "surfaces.ini", SURFACES)

    overhead, origin, scale = draw_map(corners, (1024, 512), 4, (255, 255, 255, 255))
    write(track / "map.png", png_rgba(overhead))
    write(track / "data" / "map.ini",
          f"[PARAMETERS]\nWIDTH=1024\nHEIGHT=512\nMARGIN=0\nSCALE_FACTOR={scale:.6f}\nMAX_SIZE=1600\n"
          f"X_OFFSET={-origin[0]:.4f}\nZ_OFFSET={-origin[1]:.4f}\nDRAWING_SIZE=10\n")
    write(track / "ui" / "outline.png", png_rgba(draw_map(corners, (355, 200), 3, (255, 255, 255, 255))[0]))
    write(track / "ui" / "preview.png",
          png_rgba(draw_map(corners, (355, 200), 4, (235, 235, 230, 255), (62, 84, 46, 255))[0]))
    write(track / "ui" / "ui_track.json", json.dumps({
        "name": "Corner Lab", "description": "Five flat training corners. Use with the Corner Lab app, in Practice.",
        "tags": ["training", "test"], "geotags": ["", ""], "country": "", "city": "",
        "length": str(round(sum(c["finish"] - c["start"] for c in corners))), "width": "10",
        "pitboxes": "2", "run": "", "author": "", "version": VERSION, "year": 2026}, indent=2))

    for f in (ROOT / "app").iterdir():
        write(app / f.name, f.read_bytes())
    write(app / "corners.lua", corner_lua(corners))
    icon = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    d = ImageDraw.Draw(icon)
    d.arc((24, 24, 104, 104), 180, 360, fill="white", width=14)
    d.line((31, 62, 31, 108), fill="white", width=14)
    d.line((97, 62, 97, 108), fill="white", width=14)
    write(app / "icon.png", png_rgba(icon.resize((64, 64), Image.LANCZOS)))

    DIST.mkdir(exist_ok=True)
    with zipfile.ZipFile(DIST / "CornerLab.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(p for p in BUILD.rglob("*") if p.is_file()):
            z.write(f, f.relative_to(BUILD).as_posix())
    for c in corners:
        print(f"{c['name']:13} timed {c['finish'] - c['start']:.0f} m")
    print("wrote", DIST / "CornerLab.zip")


def png_rgba(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


if __name__ == "__main__":
    main()
