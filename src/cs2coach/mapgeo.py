"""Geometria 3D do mapa, extraída do CS2 instalado no seu PC.

Pipeline (roda uma vez por mapa; o resultado fica em cache em `maps/`):

1. Acha a pasta `game/csgo` do CS2 (Steam → libraryfolders.vdf, ou `--cs2`/`CS2_PATH`).
2. Baixa o Source2Viewer-CLI (ValveResourceFormat, open source, MIT) para `tools/`.
3. Exporta `maps/<mapa>.vmap_c` para glTF (.glb) — só geometria.
4. "Assa" o glb num formato próprio e leve (`maps/<mapa>.cs2map`):
   - aplica as transformações dos nós e converte para unidades do CS (polegadas, Z para cima);
   - descarta lixo visual (blocklight, overlays/decals, fios);
   - simplifica por *vertex clustering* (grade de N u), só com numpy — sem dependências novas;
   - dá uma cor por material a partir do nome da malha (reboco, madeira, metal, vegetação...).

Os arquivos do jogo e o mapa gerado ficam **só no seu computador**. Não redistribua.

Formato `.cs2map` (zlib): [u32 tamanho do header][header JSON][posições int16 × 3][cor u8][índices u32 × 3]
"""

from __future__ import annotations

import io
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
import zlib
from pathlib import Path

import numpy as np

VRF_VERSION = "20.0"
VRF_URL = "https://github.com/ValveResourceFormat/ValveResourceFormat/releases/download/{v}/cli-{plat}.zip"
INCH = 0.0254                  # o glTF do Source2Viewer vem em metros
DEFAULT_CELL = 6.0             # tamanho da célula de simplificação (u)
VEG_CELL_MULT = 2.0            # vegetação com célula 2× maior: folhagem com detalhe de 6 u é só ruído aqui
MAX_TRIANGLES = 1_600_000      # ~9,5 MB; acima disso o mapa é simplificado de novo com célula maior
# Fora do mapa visual: luz pré-calculada, decals, fios finos, e "cartões" de efeito (poeira, vapor,
# feixes de luz) que viram velas gigantes sem as texturas transparentes.
SKIP = re.compile(r"blocklight|overlay|wires?_|_wires|wire_attach|insulator|nodraw|clip|trigger|skybox|sky_|"
                  r"lightshaft|light_shaft|godray|_steam_|smoke|fog_|glow|nomerge\d*_(?:[a-z]+_)?dust_\d+[a-z]?\.|"
                  r"subway_train", re.I)   # CS-15: poeira da Anubis, brilho da Vertigo, metrô fora do mapa (Overpass)

# Paleta por palavra-chave no nome da malha (primeira que casar ganha). Cores sRGB.
# Conferida nos 9 mapas do Active Duty (CS-15): `tree` sem borda pegava "streetlight", `fern` pegava "inferno",
# `rug` pegava "corrugated", e metal_crate/metal_door/ibeam caíam em madeira por "crate"/"door"/"beam".
PALETTE: list[tuple[str, str]] = [
    (r"palm|frond|sumac|agave|foliage|grass|leaf|leaves|shrub|hedge|banyan|cypress|juniper|acacia|barberry|"
     r"sagebrush|yucca|(?:^|[^a-z])(?:trees?|plants?|bush|ivy|vines?|weeds?|ferns?|maple|olive|lily|flowers?|trunks?|"
     r"branch(?:es)?)(?:[^a-z]|$)", "#6f7f4b"),   # palavras curtas só inteiras: "fern" está em "inferno"
    (r"(?<![a-z])water(?!_?(?:bottle|jug|can|dispenser|ing|tower))|river_water", "#4d7a88"),
    (r"glass|window_glass|windows?_0", "#3f4b55"),
    (r"metal|steel|iron|corrugated|rusted|ibeam|joist|hvac|duct|conduit|scaffold|machinery|transformer|electric|"
     r"generator|turbine|tank|locomotive|railcar|catenary|forklift|scissor_lift|elevator|vespa|trike|bicycle|bike|"
     r"artillery|cannon|apc|fluorescent|flourescent|light_fixture|lighting|gas_meter|gutter|bollard|cable|fuse|"
     r"rolling_gate|streetlight", "#7d8389"),
    (r"roof_tile|rooftile|tile_roof|terracotta|roof", "#a5674a"),
    (r"awning|fabric|tarp|sack|laundry|cloth|curtain|(?:^|_)rugs?(?:_|$)|carpet|banner|parasol|umbrella|insulation",
     "#b18a5b"),
    (r"wood|plank|door|crate|pallet|ladder|cart|platform|forms|beam|fence_wood|barrel_wood|fruit", "#8b6a49"),
    (r"metal|rollup|garbage|dumpster|ac_unit|oil_drum|drum|pole|bars|chainlink|fence|satellite|lantern|lamp|"
     r"bracket|pipe|vent|rail|grate|sign|car|300d|truck|van|bus|wheel|container", "#7d8389"),
    (r"rock|stone|cliff|boulder|gravel|pebble", "#a39886"),
    (r"concrete|cement|curb|sidewalk|asphalt|road|street", "#9d9a92"),
    (r"plaster|stucco|wall|mudbrick|brick|kasbah|merlon|arch|column|stair|step|tower|block|trim|frame|pillar|ledge",
     "#cdb38f"),
    (r"ground|sand|dirt|terrain|floor|blend|soil|mud", "#c4a77f"),
]
DEFAULT_COLOR = "#b9a283"
VEG = 0                        # índice da vegetação na PALETTE


# --------------------------------------------------------------------------- CS2 / ferramentas

def _exists(p: Path) -> bool:
    try:
        return p.exists()
    except OSError:
        return False


def _as_csgo(c: Path) -> Path | None:
    if _exists(c / "gameinfo.gi"):
        return c
    if _exists(c / "game" / "csgo" / "gameinfo.gi"):
        return c / "game" / "csgo"
    return None


def find_cs2_csgo_dir(explicit: str | None = None) -> Path | None:
    """Pasta `.../Counter-Strike Global Offensive/game/csgo`."""
    for p in (explicit, os.environ.get("CS2_PATH")):
        if p and (found := _as_csgo(Path(p))):
            return found
    steam_roots = [Path(r"C:\Program Files (x86)\Steam"), Path(r"C:\Program Files\Steam"),
                   Path.home() / ".steam/steam", Path.home() / ".local/share/Steam",
                   Path.home() / "Library/Application Support/Steam"]
    libs: list[Path] = []
    for root in steam_roots:
        vdf = root / "steamapps" / "libraryfolders.vdf"
        if _exists(vdf):
            libs.append(root)
            try:
                text = vdf.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                text = ""
            for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                libs.append(Path(m.group(1).replace("\\\\", "\\")))
        elif _exists(root):
            libs.append(root)
    for lib in libs:
        found = _as_csgo(lib / "steamapps" / "common" / "Counter-Strike Global Offensive")
        if found:
            return found
    return None


def _vrf_platform() -> str:
    sysname = platform.system().lower()
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
    return {"windows": f"windows-{arch}", "darwin": f"macos-{arch}"}.get(sysname, f"linux-{arch}")


def ensure_vrf(tools_dir: Path, explicit: str | None = None, log=print) -> Path:
    """Caminho do Source2Viewer-CLI; baixa a versão fixada se ainda não existir."""
    if explicit:
        return Path(explicit)
    plat = _vrf_platform()
    exe = tools_dir / f"vrf-{VRF_VERSION}-{plat}" / ("Source2Viewer-CLI.exe" if plat.startswith("windows") else "Source2Viewer-CLI")
    if exe.exists():
        return exe
    url = VRF_URL.format(v=VRF_VERSION, plat=plat)
    log(f"Baixando Source2Viewer-CLI {VRF_VERSION} ({plat})…")
    with urllib.request.urlopen(url, timeout=120) as r:
        data = r.read()
    exe.parent.mkdir(parents=True, exist_ok=True)
    zipfile.ZipFile(io.BytesIO(data)).extractall(exe.parent)
    if not plat.startswith("windows"):
        exe.chmod(0o755)
    return exe


def export_glb(vrf: Path, csgo: Path, map_name: str, out_glb: Path, log=print) -> Path:
    vpk = csgo / "maps" / f"{map_name}.vpk"
    if not vpk.exists():
        raise FileNotFoundError(f"Mapa não encontrado no CS2: {vpk}")
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(vrf), "-i", str(vpk), "--vpk_filepath", f"maps/{map_name}.vmap_c", "-o", str(out_glb),
           "--gltf_export_format", "glb", "--game", str(csgo / "gameinfo.gi"), "-d"]
    log(f"Exportando {map_name} do seu CS2 (pode levar ~1 min)…")
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not out_glb.exists():
        raise RuntimeError(f"Source2Viewer falhou ({res.returncode}): {res.stdout[-800:]}{res.stderr[-800:]}")
    return out_glb


# --------------------------------------------------------------------------- leitura do glb

_CT = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
_NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def _read_glb(path: Path):
    data = path.read_bytes()
    magic, _, _ = struct.unpack("<III", data[:12])
    if magic != 0x46546C67:
        raise ValueError("Arquivo não é um .glb")
    clen, _ = struct.unpack("<II", data[12:20])
    js = json.loads(data[20:20 + clen])
    off = 20 + clen
    blen, _ = struct.unpack("<II", data[off:off + 8])
    return js, memoryview(data)[off + 8: off + 8 + blen]


def _accessor(js, binbuf, i) -> np.ndarray:
    a = js["accessors"][i]
    bv = js["bufferViews"][a["bufferView"]]
    dt = np.dtype(_CT[a["componentType"]])
    n = _NC[a["type"]]
    item = dt.itemsize * n
    stride = bv.get("byteStride") or item
    base = np.frombuffer(binbuf, dtype=np.uint8, count=bv["byteLength"], offset=bv.get("byteOffset", 0))
    base = base[a.get("byteOffset", 0):]
    rows = np.lib.stride_tricks.as_strided(base, shape=(a["count"], item), strides=(stride, 1))
    return np.ascontiguousarray(rows).view(dt).reshape(a["count"], n)


def _world_matrices(js) -> dict[int, np.ndarray]:
    """Matriz mundo de cada nó (percorre a hierarquia da cena)."""
    out: dict[int, np.ndarray] = {}

    def local(n):
        if "matrix" in n:
            return np.array(n["matrix"], dtype=np.float64).reshape(4, 4).T
        m = np.eye(4)
        if "scale" in n:
            m = np.diag([*n["scale"], 1.0]) @ m
        if "rotation" in n:
            x, y, z, w = n["rotation"]
            r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                          [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                          [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
            rm = np.eye(4); rm[:3, :3] = r
            m = rm @ m
        if "translation" in n:
            t = np.eye(4); t[:3, 3] = n["translation"]
            m = t @ m
        return m

    def walk(i, parent):
        m = parent @ local(js["nodes"][i])
        out[i] = m
        for c in js["nodes"][i].get("children", []):
            walk(c, m)

    roots = js["scenes"][js.get("scene", 0)]["nodes"] if js.get("scenes") else range(len(js["nodes"]))
    for r in roots:
        walk(r, np.eye(4))
    return out


def color_for(name: str) -> int:
    low = name.lower()
    for i, (pat, _) in enumerate(PALETTE):
        if re.search(pat, low):
            return i
    return len(PALETTE)


# --------------------------------------------------------------------------- simplificação + saída

def _cluster(cs: np.ndarray, tris: np.ndarray, cell: float) -> tuple[np.ndarray, np.ndarray]:
    """Vertex clustering: junta vértices na mesma célula (posição = média) e remove triângulos degenerados."""
    # Chaves 1D int64 em vez de np.unique(axis=0): a ordenação de linhas (dtype void) era ~80% do tempo
    # (Inferno: 417 s). A ordem das chaves é a mesma ordem lexicográfica, então o resultado é idêntico.
    q = np.floor(cs / cell).astype(np.int64)
    q -= q.min(axis=0)
    span = q.max(axis=0) + 1
    key = (q[:, 0] * span[1] + q[:, 1]) * span[2] + q[:, 2]
    _, inv = np.unique(key, return_inverse=True)
    inv = inv.reshape(-1)
    n = int(inv.max()) + 1 if len(inv) else 0
    cnt = np.bincount(inv, minlength=n)
    pos = np.stack([np.bincount(inv, cs[:, k], n) for k in range(3)], axis=1) / cnt[:, None]
    t = inv[tris]
    ok = (t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])
    t = t[ok]
    if len(t):
        s = np.sort(t, axis=1)
        if n < 2_000_000:                    # n³ cabe em int64
            _, keep = np.unique((s[:, 0] * n + s[:, 1]) * n + s[:, 2], return_index=True)
        else:
            _, keep = np.unique(s, axis=0, return_index=True)
        t = t[np.sort(keep)]
    return pos, t


def _simplify(js, binbuf, mats, cell: float):
    """Todas as malhas → (posições, cor por vértice, triângulos, nº de triângulos de entrada)."""
    all_pos, all_col, all_idx = [], [], []
    base = 0
    tris_in = 0
    for ni, node in enumerate(js["nodes"]):
        if "mesh" not in node or ni not in mats:
            continue
        mesh = js["meshes"][node["mesh"]]
        name = mesh.get("name", "") or node.get("name", "")
        if SKIP.search(name):
            continue
        M = mats[ni]
        col = color_for(name)
        c = cell * VEG_CELL_MULT if col == VEG else cell
        for prim in mesh["primitives"]:
            if "indices" not in prim or prim.get("mode", 4) != 4:
                continue
            P = _accessor(js, binbuf, prim["attributes"]["POSITION"]).astype(np.float64)
            I = _accessor(js, binbuf, prim["indices"]).reshape(-1, 3).astype(np.int64)
            tris_in += len(I)
            W = P @ M[:3, :3].T + M[:3, 3]
            # glTF do Source2Viewer (Y-cima, metros) → CS (Z-cima, polegadas). Eixo conferido
            # contra posições reais dos jogadores: 97% caem sobre um piso (ver CLAUDE.md).
            cs = np.stack([W[:, 2], W[:, 0], W[:, 1]], axis=1) / INCH
            pos, t = _cluster(cs, I, c)
            if not len(t):
                continue
            used, remap = np.unique(t.reshape(-1), return_inverse=True)
            all_pos.append(pos[used]); all_col.append(np.full(len(used), col, np.uint8))
            all_idx.append(remap.reshape(-1, 3) + base)
            base += len(used)
    if not all_idx:
        raise RuntimeError("Nenhuma geometria aproveitável no glb.")
    return (np.concatenate(all_pos), np.concatenate(all_col),
            np.concatenate(all_idx).astype(np.uint32), tris_in)


def bake(glb: Path, out: Path, map_name: str, cell: float = DEFAULT_CELL,
         max_triangles: int = MAX_TRIANGLES, log=print) -> dict:
    js, binbuf = _read_glb(glb)
    mats = _world_matrices(js)
    c = cell
    while True:   # mapa pesado demais (Ancient: 2,7 M triângulos, 15 MB) → célula 25% maior, até 2×
        pos, col, idx, tris_in = _simplify(js, binbuf, mats, c)
        if len(idx) <= max_triangles or c * 1.25 > cell * 2:
            break
        c = round(c * 1.25, 2)
    pos16 = np.clip(np.round(pos), -32767, 32767).astype("<i2")
    header = {
        "format": "cs2map", "version": 1, "map": map_name, "cell": c,
        "vertices": int(len(pos16)), "triangles": int(len(idx)),
        "palette": [c for _, c in PALETTE] + [DEFAULT_COLOR],
        "bounds": {"min": pos16.min(axis=0).tolist(), "max": pos16.max(axis=0).tolist()},
        "source": f"Source2Viewer {VRF_VERSION}",
    }
    hb = json.dumps(header).encode()
    raw = struct.pack("<I", len(hb)) + hb + pos16.tobytes() + col.tobytes() + idx.astype("<u4").tobytes()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(zlib.compress(raw, 6))
    log(f"Mapa pronto: {header['triangles']:,} triângulos (de {tris_in:,}, célula {c:g} u), "
        f"{out.stat().st_size / 1e6:.1f} MB em {out}")
    return header


def read_cs2map(path: Path) -> tuple[dict, np.ndarray, np.ndarray, np.ndarray]:
    raw = zlib.decompress(path.read_bytes())
    (hl,) = struct.unpack("<I", raw[:4])
    h = json.loads(raw[4:4 + hl]); o = 4 + hl
    nv, nt = h["vertices"], h["triangles"]
    pos = np.frombuffer(raw, "<i2", nv * 3, o).reshape(-1, 3); o += nv * 6
    col = np.frombuffer(raw, np.uint8, nv, o); o += nv
    idx = np.frombuffer(raw, "<u4", nt * 3, o).reshape(-1, 3)
    return h, pos, col, idx


def ensure_map(map_name: str, maps_dir: Path, tools_dir: Path, cs2: str | None = None,
               vrf: str | None = None, cell: float = DEFAULT_CELL, force: bool = False, log=print) -> Path:
    out = maps_dir / f"{map_name}.cs2map"
    if out.exists() and not force:
        return out
    csgo = find_cs2_csgo_dir(cs2)
    if not csgo:
        raise FileNotFoundError("Não achei o CS2 instalado. Use --cs2 \"...\\Counter-Strike Global Offensive\\game\\csgo\".")
    exe = ensure_vrf(tools_dir, vrf, log)
    with tempfile.TemporaryDirectory() as td:
        glb = export_glb(exe, csgo, map_name, Path(td) / f"{map_name}.glb", log)
        bake(glb, out, map_name, cell, log=log)
    return out


if __name__ == "__main__":  # uso direto: python -m cs2coach.mapgeo de_dust2 [--glb arquivo] [--out pasta]
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("map")
    ap.add_argument("--glb", help="usar um .glb já exportado")
    ap.add_argument("--out", default="maps")
    ap.add_argument("--cs2"); ap.add_argument("--vrf"); ap.add_argument("--cell", type=float, default=DEFAULT_CELL)
    a = ap.parse_args()
    if a.glb:
        bake(Path(a.glb), Path(a.out) / f"{a.map}.cs2map", a.map, a.cell)
    else:
        ensure_map(a.map, Path(a.out), Path("tools"), a.cs2, a.vrf, a.cell, force=True)
    sys.exit(0)
