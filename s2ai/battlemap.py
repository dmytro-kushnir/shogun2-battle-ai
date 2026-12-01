"""The battlefield's own terrain from the game's files: the full height map and the buildings of the map a battle is
fought on (Shogun 2 preset maps: battleterrain/presets/<map>/ in the data packs).

The battle-script API does not say which map a battle uses, so the map is recognised from the units: every unit's
altitude (twice a second) is a sample of the ground, and the map whose heights fit those samples is the one
(Sekigahara, 4220 samples: correlation 1.0000, mean error 0.06 m). A battle on a map that is not a preset (campaign
terrain) finds no fit and simply gets no map.

Geometry (checked on hb_sekigahara): height_map_0.dds is an uncompressed 16-bit height field of n x n pixels over the
map's base_terrain_width (definition.xml, 2048 m: 2 m per pixel), centred on (0, 0); pixel row 0 is the map's +y edge
(battle y = the game's z); height = raw * k + b, fitted per battle (Sekigahara k = 0.012966, b = -99.97).
building_list.xml gives each building's position_x / position_z = battle x / y.

Everything derived (the index of all maps, the pictures) stays in runtime/maps (not in git: game data).
Game-specific; the viewer only sees map_info() and the PNG.
"""
from __future__ import annotations

import json
import logging
import math
import re
import struct
import threading
import zlib
from array import array
from pathlib import Path

from .gamedata import _lz4_block

log = logging.getLogger("s2ai.battlemap")

RUNTIME = Path(__file__).resolve().parent.parent / "runtime"
MAPS = RUNTIME / "maps"
INDEX_VERSION = 1
GRID = 33                 # the index keeps GRID x GRID raw heights per map (every 32nd pixel of 1025)
MIN_SAMPLES = 60          # distinct unit positions needed before trying to recognise the map
MAX_ERR_M = 1.5           # mean |error| of the best fit on the coarse grid to accept it
MIN_CORR = 0.98
MARGIN, MIN_CORR_CLEAR = 2.0, 0.90  # or: error at most half the next map's, correlation at least 0.90
PICTURE_PX = 513          # the map picture's size (4 m per pixel on a 2048 m map)
PRESETS = "battleterrain\\presets\\"


# ---------------------------------------------------------------- packs

def _packs() -> list[Path]:
    from .gamepaths import data_dirs
    out = []
    for d in data_dirs():
        out += sorted(d.glob("*.pack"))
    return out


def _pack_index(pack: Path) -> list[tuple[str, int, int, int, bool]]:
    """-> [(name lower-case, offset, size, stored size, lz4)] of a PFHs / PFH3 / PFH4 pack."""
    out = []
    with pack.open("rb") as f:
        hdr = f.read(32)
        magic = hdr[:4]
        if magic not in (b"PFHs", b"PFH3", b"PFH4"):
            return out
        typ, _, psize, count, isize = struct.unpack_from("<5I", hdr, 4)
        f.seek(32 + psize)
        idx = f.read(isize)
    p, off = 0, 32 + psize + isize
    for _ in range(count):
        if magic == b"PFHs":
            eoff, size, stored = struct.unpack_from("<QII", idx, p)
            p += 16 + (8 if typ & 0x40 else 0)
        else:
            size, = struct.unpack_from("<I", idx, p)
            eoff, stored = off, size
            off += size
            p += 4 + (4 if typ & 0x40 else 0)
        end = idx.index(b"\0", p)
        out.append((idx[p:end].decode("latin1").lower(), eoff, size, stored, magic == b"PFHs"))
        p = end + 1
    return out


def _read(pack: Path, entry: tuple) -> bytes:
    _, off, size, stored, lz4 = entry
    with pack.open("rb") as f:
        f.seek(off)
        raw = f.read(stored)
    return _lz4_block(raw, size) if lz4 else raw


def _presets() -> dict[str, dict[str, tuple[Path, tuple]]]:
    """{map name: {file name: (pack, entry)}} for every preset with a height map (later packs win)."""
    maps: dict[str, dict[str, tuple[Path, tuple]]] = {}
    for pack in _packs():
        try:
            entries = _pack_index(pack)
        except (OSError, ValueError, struct.error):
            continue
        for e in entries:
            if e[0].startswith(PRESETS):
                parts = e[0][len(PRESETS):].split("\\")
                if len(parts) == 2:
                    maps.setdefault(parts[0], {})[parts[1]] = (pack, e)
    return {m: f for m, f in maps.items() if "height_map_0.dds" in f}


def _heights(dds: bytes) -> tuple[int, array]:
    """-> (n, raw 16-bit heights row by row) of an uncompressed 16-bit DDS."""
    if dds[:4] != b"DDS ":
        raise ValueError("not a DDS")
    h, w = struct.unpack_from("<II", dds, 12)
    bits, = struct.unpack_from("<I", dds, 88)
    if bits != 16 or h != w:
        raise ValueError(f"unexpected height map ({w}x{h}, {bits} bits)")
    a = array("H")
    a.frombytes(dds[128:128 + w * h * 2])
    return w, a


def _width(files: dict, default: float = 2048.0) -> float:
    if "definition.xml" not in files:
        return default
    pack, e = files["definition.xml"]
    m = re.search(r"base_terrain_width='([\d.]+)'", _read(pack, e).decode("utf-8", "replace"))
    return float(m.group(1)) if m else default


# ---------------------------------------------------------------- the index of all maps

_index_lock = threading.Lock()


def index() -> dict:
    """{map: {"w": metres, "n": pixels, "g": GRID*GRID raw heights}}, built once (about 1.5 min) into runtime/maps."""
    path = MAPS / "index.json"
    with _index_lock:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("v") == INDEX_VERSION:
                return data["maps"]
        except (OSError, ValueError):
            pass
        log.info("battle maps: indexing the game's preset maps once (about a minute)...")
        maps = {}
        for name, files in _presets().items():
            try:
                pack, e = files["height_map_0.dds"]
                n, a = _heights(_read(pack, e))
                step = (n - 1) / (GRID - 1)
                g = [a[round(r * step) * n + round(c * step)] for r in range(GRID) for c in range(GRID)]
                maps[name] = {"w": _width(files), "n": n, "g": g}
            except (OSError, ValueError, struct.error, IndexError) as ex:
                log.debug("map %s skipped: %s", name, ex)
        MAPS.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"v": INDEX_VERSION, "maps": maps}), encoding="utf-8")
        log.info("battle maps: %d maps indexed", len(maps))
        return maps


def _coarse(m: dict, x: float, y: float) -> float | None:
    """Bilinear raw height of the index grid at battle (x, y); None outside the map."""
    w = m["w"]
    u, v = (x + w / 2) / w * (GRID - 1), (w / 2 - y) / w * (GRID - 1)
    if not (0 <= u <= GRID - 1 and 0 <= v <= GRID - 1):
        return None
    c0, r0 = min(int(u), GRID - 2), min(int(v), GRID - 2)
    fu, fv = u - c0, v - r0
    g = m["g"]
    at = lambda r, c: g[r * GRID + c]
    return (at(r0, c0) * (1 - fu) * (1 - fv) + at(r0, c0 + 1) * fu * (1 - fv)
            + at(r0 + 1, c0) * (1 - fu) * fv + at(r0 + 1, c0 + 1) * fu * fv)


def _fit(hs: list[float], zs: list[float]) -> tuple[float, float, float, float]:
    """Least squares z = k*h + b -> (k, b, correlation, mean |error|)."""
    n = len(hs)
    mh, mz = sum(hs) / n, sum(zs) / n
    shh = sum((h - mh) ** 2 for h in hs)
    szz = sum((z - mz) ** 2 for z in zs)
    shz = sum((h - mh) * (z - mz) for h, z in zip(hs, zs))
    if shh <= 0 or szz <= 0:
        return 0.0, mz, 0.0, math.inf
    k = shz / shh
    b = mz - k * mh
    return k, b, shz / math.sqrt(shh * szz), sum(abs(z - (k * h + b)) for h, z in zip(hs, zs)) / n


def recognise(samples: list[tuple[float, float, float]]) -> dict | None:
    """The preset map these (x, y, ground z) samples were taken on -> {map, w, k, b, corr, err} or None."""
    fits = []
    for name, m in index().items():
        pairs = [(h, z) for x, y, z in samples if (h := _coarse(m, x, y)) is not None]
        if len(pairs) < len(samples) * 0.9:
            continue
        k, b, corr, err = _fit([p[0] for p in pairs], [p[1] for p in pairs])
        if k > 0:
            fits.append({"map": name, "w": m["w"], "k": k, "b": b, "corr": corr, "err": err})
    fits.sort(key=lambda f: f["err"])
    best = fits[0] if fits else None
    # the next map with other ground (variants such as *_no_kbs share the height map, so the same error)
    runner = next((f for f in fits[1:] if f["err"] > best["err"] * 1.01 + 1e-6), None) if best else None
    # flat maps (lowlands: 11 m of relief under the units) fit with a lower correlation; a clear lead over
    # every other map is then enough
    clear = runner is None or runner["err"] >= MARGIN * best["err"]
    if best is None or best["err"] > MAX_ERR_M or (best["corr"] < MIN_CORR and not (
            clear and best["corr"] >= MIN_CORR_CLEAR)):
        log.info("battle map: no preset map fits (best %s, next %s)", best, runner)
        return None
    return best


# ---------------------------------------------------------------- picture and buildings

def _png_gray_rgb(w: int, h: int, rgb: bytes) -> bytes:
    raw = bytearray()
    for r in range(h):
        raw.append(0)
        raw += rgb[r * w * 3:(r + 1) * w * 3]

    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


def picture(name: str) -> bytes | None:
    """Shaded relief of the map, PICTURE_PX square, north (+y) up; cached in runtime/maps/<map>.png."""
    if not re.fullmatch(r"[a-z0-9_]+", name or ""):
        return None
    path = MAPS / f"{name}.png"
    if path.exists():
        return path.read_bytes()
    files = _presets().get(name)
    if not files:
        return None
    pack, e = files["height_map_0.dds"]
    n, a = _heights(_read(pack, e))
    p = PICTURE_PX
    step = (n - 1) / (p - 1)
    hs = [[a[round(r * step) * n + round(c * step)] for c in range(p)] for r in range(p)]
    lo = min(min(row) for row in hs)
    hi = max(max(row) for row in hs)
    span = max(1, hi - lo)
    metres_per_raw = 0.013  # about (Sekigahara fit); only for the shading strength
    cell = 2048.0 / (p - 1)
    out = bytearray()
    for r in range(p):
        for c in range(p):
            h = hs[r][c]
            dx = (hs[r][min(c + 1, p - 1)] - hs[r][max(c - 1, 0)]) * metres_per_raw / (2 * cell)
            dy = (hs[max(r - 1, 0)][c] - hs[min(r + 1, p - 1)][c]) * metres_per_raw / (2 * cell)  # +y = up
            shade = max(0.0, min(1.0, 0.55 + (-dx + dy) * 1.6))  # light from the north-west
            k = (h - lo) / span
            f = 0.45 + 0.55 * shade
            out += bytes((int((52 + 120 * k) * f), int((62 + 100 * k) * f), int((44 + 64 * k) * f)))
    png = _png_gray_rgb(p, p, bytes(out))
    MAPS.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)
    return png


def buildings(name: str) -> list[dict]:
    """[{x, y, key}] of the map's own buildings (scenery: houses, temples, farms)."""
    files = _presets().get(name) or {}
    if "building_list.xml" not in files:
        return []
    pack, e = files["building_list.xml"]
    text = _read(pack, e).decode("utf-8", "replace")
    return [{"x": round(float(x), 1), "y": round(float(z), 1), "key": key}
            for key, x, z in re.findall(r"key='([^']+)'\s+position_x='([-\d.]+)'\s+position_y='[-\d.]+'\s+"
                                        r"position_z='([-\d.]+)'", text)]


def outlines(name: str) -> list[dict]:
    """[{kind, pts: [[x, y], ...]}] of the map's outline lists: "go" (go_outlines.xml) and "non_terrain"
    (non_terrain_outlines.xml). What they mean is not probed yet: castles and Hakodate have "go" outlines (a guess:
    impassable areas); the river maps have only "non_terrain" ones (a guess: bridges, fords or water)."""
    files = _presets().get(name) or {}
    out = []
    for kind, f in (("go", "go_outlines.xml"), ("non_terrain", "non_terrain_outlines.xml")):
        if f not in files:
            continue
        text = _read(*files[f]).decode("utf-8", "replace")
        for block in re.findall(r"<OUTLINE>(.*?)</OUTLINE>", text, re.S):
            pts = [[round(float(x), 1), round(float(y), 1)]
                   for x, y in re.findall(r"<position x='([-\d.]+)' y='([-\d.]+)'", block)]
            if len(pts) >= 2:
                out.append({"kind": kind, "pts": pts})
    return out


def map_info(fit: dict) -> dict:
    """What the battle map page needs: the picture's URL and extent, the buildings and the outlines."""
    return {"name": fit["map"], "w": fit["w"], "png": f"/map/{fit['map']}.png", "corr": round(fit["corr"], 4),
            "err": round(fit["err"], 2), "buildings": buildings(fit["map"]), "outlines": outlines(fit["map"])}


# ---------------------------------------------------------------- per battle

class Locator:
    """Collects ground samples from a battle's states and recognises its map once (in a background thread)."""

    def __init__(self, battle_id: str, background: bool = True):
        self.battle_id = battle_id
        self.background = background  # False: the caller runs recognise_now() itself (replays)
        self.samples: dict[tuple[int, int], tuple[float, float, float]] = {}
        self.result: dict | None = None
        self.done = False
        self._busy = False

    def add_state(self, state: dict) -> None:
        if self.done or self._busy:
            return
        for u in state.get("units", []):
            if not u.get("gar") and u.get("z") is not None and not u.get("gone"):
                self.samples.setdefault((round(u["x"] / 10), round(u["y"] / 10)), (u["x"], u["y"], u["z"]))
        if len(self.samples) >= MIN_SAMPLES:
            self._busy = True
            if self.background:
                threading.Thread(target=self._run, daemon=True).start()

    def recognise_now(self) -> dict | None:
        self._run()
        return self.result

    def _run(self) -> None:
        cache = MAPS / f"battle-{self.battle_id}.json"
        try:
            if cache.exists():
                self.result = json.loads(cache.read_text(encoding="utf-8")) or None
                if self.result and "outlines" not in self.result:  # cached before outlines were read
                    self.result["outlines"] = outlines(self.result["name"])
                    cache.write_text(json.dumps(self.result), encoding="utf-8")
            else:
                fit = recognise(list(self.samples.values()))
                self.result = map_info(fit) if fit else None
                MAPS.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps(self.result), encoding="utf-8")
            if self.result:
                log.info("battle map: %s (fit corr %.4f, mean error %.2f m)", self.result["name"],
                         self.result["corr"], self.result["err"])
                picture(self.result["name"])  # made now, so the page gets it at once
        except Exception:  # noqa: BLE001 - the map is a nicety; the battle goes on without it
            log.exception("battle map: recognising the map failed")
        self.done = True
