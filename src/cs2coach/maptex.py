"""Mapa com texturas (opcional), extraído do CS2 instalado no seu PC.

    cs2coach map --textures de_dust2

Complementa o `mapgeo.py` (que gera o `.cs2map` leve, só com cor por material):

1. Exporta o mapa com `--gltf_export_materials`. No VRF 20.0 os shaders atuais do CS2 (VCS v72) não são
   lidos, então canais como rugosidade/AO/tint falham, mas a **textura de cor sai** (Dust2: 714 de 715
   materiais, 99,99% dos triângulos) e o `baseColorFactor` traz o tint do material.
2. Simplifica como o `mapgeo` (vertex clustering), mas um vértice só se junta a outro se a **UV** também
   estiver perto: juntar através de uma costura de UV borraria a textura.
3. Reduz cada textura para `TEX_SIZE` px e grava em WebP (com alpha só onde o material usa transparência).

Formato `.cs2tex`: `b"CS2T"` + [u32 tamanho do header] + [header JSON] + [geometria zlib] + [imagens WebP].
Geometria (descomprimida): posições int16 × 3, UV float32 × 2, índices u32 × 3, ordenados por material
(`materials[i].start/count` em triângulos). Os arquivos do jogo e o mapa gerado ficam **só no seu PC**.
"""

from __future__ import annotations

import io
import json
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

import numpy as np

from .mapgeo import (DEFAULT_CELL, INCH, SKIP, VRF_VERSION, _accessor, _read_glb, _world_matrices,
                     ensure_vrf, find_cs2_csgo_dir)

TEX_SIZE = 512                 # lado máximo das texturas (px): 1024 dobra o tamanho e quase não aparece
TEX_QUALITY = 80               # qualidade WebP
UV_STEP = 1 / 16               # vértices só se juntam se a UV cair no mesmo degrau (1/16 da textura)
MAX_TEX_TRIANGLES = 2_000_000  # acima disso refaz com célula maior (até 2×), como no mapgeo
MAGIC = b"CS2T"


# --------------------------------------------------------------------------- exportação

def export_textured(vrf: Path, csgo: Path, map_name: str, out_dir: Path, log=print) -> Path:
    vpk = csgo / "maps" / f"{map_name}.vpk"
    if not vpk.exists():
        raise FileNotFoundError(f"Mapa não encontrado no CS2: {vpk}")
    out_dir.mkdir(parents=True, exist_ok=True)
    glb = out_dir / f"{map_name}.glb"
    cmd = [str(vrf), "-i", str(vpk), "--vpk_filepath", f"maps/{map_name}.vmap_c", "-o", str(glb),
           "--gltf_export_format", "glb", "--gltf_export_materials", "--game", str(csgo / "gameinfo.gi"), "-d"]
    log(f"Exportando {map_name} com texturas do seu CS2 (pode levar ~1 min)…")
    res = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if res.returncode != 0 or not glb.exists():
        raise RuntimeError(f"Source2Viewer falhou ({res.returncode}): {res.stdout[-800:]}{res.stderr[-800:]}")
    return glb


# --------------------------------------------------------------------------- simplificação com UV

def _cluster_uv(cs: np.ndarray, uv: np.ndarray, tris: np.ndarray, cell: float, uv_step: float = UV_STEP):
    """Vertex clustering por (célula de posição, degrau de UV). Posição e UV = média do grupo."""
    q = np.floor(cs / cell).astype(np.int64)
    q -= q.min(axis=0)
    span = q.max(axis=0) + 1
    _, i1 = np.unique((q[:, 0] * span[1] + q[:, 1]) * span[2] + q[:, 2], return_inverse=True)
    w = np.floor(uv / uv_step).astype(np.int64)
    w -= w.min(axis=0)
    _, i2 = np.unique(w[:, 0] * (int(w[:, 1].max()) + 1) + w[:, 1], return_inverse=True)
    i1, i2 = i1.reshape(-1), i2.reshape(-1)
    _, inv = np.unique(i1 * (int(i2.max()) + 1) + i2, return_inverse=True)
    inv = inv.reshape(-1)
    n = int(inv.max()) + 1
    cnt = np.bincount(inv, minlength=n)
    pos = np.stack([np.bincount(inv, cs[:, k], n) for k in range(3)], axis=1) / cnt[:, None]
    uvm = np.stack([np.bincount(inv, uv[:, k], n) for k in range(2)], axis=1) / cnt[:, None]
    t = inv[tris]
    t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]
    if len(t):
        s = np.sort(t, axis=1)
        if n < 2_000_000:
            _, keep = np.unique((s[:, 0] * n + s[:, 1]) * n + s[:, 2], return_index=True)
        else:
            _, keep = np.unique(s, axis=0, return_index=True)
        t = t[np.sort(keep)]
    return pos, uvm, t


def _material_table(js) -> list[dict]:
    """Por material do glTF: imagem da cor (índice em js['images'] ou -1), cor/tint, alpha e texCoord."""
    out = []
    for m in js.get("materials", []):
        pbr = m.get("pbrMetallicRoughness", {})
        bt = pbr.get("baseColorTexture")
        img = js["textures"][bt["index"]].get("source", -1) if bt else -1
        out.append({"name": m.get("name", ""), "image": img, "texcoord": (bt or {}).get("texCoord", 0),
                    "color": [round(float(c), 3) for c in pbr.get("baseColorFactor", [1, 1, 1, 1])[:3]],
                    "alpha": m.get("alphaMode", "OPAQUE"), "cutoff": float(m.get("alphaCutoff", 0.5))})
    return out


def _simplify_textured(js, binbuf, mats, table, cell):
    """Malhas → por material: listas de (posições, UV, triângulos)."""
    groups: dict[int, list] = {}
    tris_in = 0
    for ni, node in enumerate(js["nodes"]):
        if "mesh" not in node or ni not in mats:
            continue
        mesh = js["meshes"][node["mesh"]]
        name = mesh.get("name", "") or node.get("name", "")
        if SKIP.search(name):
            continue
        M = mats[ni]
        for prim in mesh["primitives"]:
            mi = prim.get("material")
            if "indices" not in prim or prim.get("mode", 4) != 4 or mi is None:
                continue
            if SKIP.search(table[mi]["name"]):
                continue
            uv_key = f"TEXCOORD_{table[mi]['texcoord']}"
            if uv_key not in prim["attributes"]:
                uv_key = "TEXCOORD_0"
            if uv_key not in prim["attributes"]:
                continue
            P = _accessor(js, binbuf, prim["attributes"]["POSITION"]).astype(np.float64)
            UV = _accessor(js, binbuf, prim["attributes"][uv_key]).astype(np.float64)
            I = _accessor(js, binbuf, prim["indices"]).reshape(-1, 3).astype(np.int64)
            tris_in += len(I)
            W = P @ M[:3, :3].T + M[:3, 3]
            cs = np.stack([W[:, 2], W[:, 0], W[:, 1]], axis=1) / INCH     # mesmos eixos do mapgeo
            pos, uv, t = _cluster_uv(cs, UV, I, cell)
            if len(t):
                used, remap = np.unique(t.reshape(-1), return_inverse=True)
                groups.setdefault(mi, []).append((pos[used], uv[used], remap.reshape(-1, 3)))
    return groups, tris_in


def _encode_image(path: Path, keep_alpha: bool, size: int = TEX_SIZE) -> tuple[bytes, int, int]:
    from PIL import Image  # import tardio: só quem pede --textures precisa do Pillow

    with Image.open(path) as im:
        im.load()
        im = im.convert("RGBA" if keep_alpha else "RGB")
        im.thumbnail((size, size), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "WEBP", quality=TEX_QUALITY, method=4)
        return buf.getvalue(), im.width, im.height


def bake_textured(glb: Path, out: Path, map_name: str, cell: float = DEFAULT_CELL,
                  max_triangles: int = MAX_TEX_TRIANGLES, tex_size: int = TEX_SIZE, log=print) -> dict:
    js, binbuf = _read_glb(glb)
    mats = _world_matrices(js)
    table = _material_table(js)
    c = cell
    while True:
        groups, tris_in = _simplify_textured(js, binbuf, mats, table, c)
        n_tri = sum(len(t) for g in groups.values() for _, _, t in g)
        if n_tri <= max_triangles or c * 1.25 > cell * 2:
            break
        c = round(c * 1.25, 2)
    if not groups:
        raise RuntimeError("Nenhuma geometria com material no glb.")

    # imagens usadas (uma vez cada, mesmo se vários materiais dividem a mesma)
    images, img_index = [], {}
    blobs = []
    for mi in sorted(groups):
        src = table[mi]["image"]
        alpha = table[mi]["alpha"] != "OPAQUE"
        key = (src, alpha)
        if src < 0 or key in img_index:
            continue
        uri = js["images"][src].get("uri")
        path = glb.parent / uri if uri else None
        if not path or not path.exists():
            continue
        data, w, h = _encode_image(path, alpha, tex_size)
        img_index[key] = len(images)
        images.append({"w": w, "h": h, "length": len(data), "mime": "image/webp"})
        blobs.append(data)

    pos_l, uv_l, idx_l, materials = [], [], [], []
    base = start = 0
    for mi in sorted(groups):
        tm = table[mi]
        tri_count = 0
        for pos, uv, t in groups[mi]:
            pos_l.append(pos); uv_l.append(uv); idx_l.append(t + base)
            base += len(pos); tri_count += len(t)
        materials.append({"name": tm["name"], "image": img_index.get((tm["image"], tm["alpha"] != "OPAQUE"), -1),
                          "color": tm["color"], "alpha": tm["alpha"], "cutoff": tm["cutoff"],
                          "start": start, "count": tri_count})
        start += tri_count
    pos = np.concatenate(pos_l); uv = np.concatenate(uv_l); idx = np.concatenate(idx_l)
    pos16 = np.clip(np.round(pos), -32767, 32767).astype("<i2")
    geom = zlib.compress(pos16.tobytes() + uv.astype("<f4").tobytes() + idx.astype("<u4").tobytes(), 6)
    off = len(geom)
    for im, data in zip(images, blobs):
        im["offset"] = off
        off += len(data)
    header = {
        "format": "cs2tex", "version": 1, "map": map_name, "cell": c, "tex_size": tex_size,
        "vertices": int(len(pos16)), "triangles": int(len(idx)), "geometry_length": len(geom),
        "bounds": {"min": pos16.min(axis=0).tolist(), "max": pos16.max(axis=0).tolist()},
        "materials": materials, "images": images, "source": f"Source2Viewer {VRF_VERSION}",
    }
    hb = json.dumps(header, ensure_ascii=False).encode()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(MAGIC + struct.pack("<I", len(hb)) + hb + geom + b"".join(blobs))
    log(f"Mapa com texturas pronto: {header['triangles']:,} triângulos (de {tris_in:,}, célula {c:g} u), "
        f"{len(images)} texturas, {out.stat().st_size / 1e6:.1f} MB em {out}")
    return header


def read_cs2tex(path: Path) -> tuple[dict, np.ndarray, np.ndarray, np.ndarray, list[bytes]]:
    raw = Path(path).read_bytes()
    if raw[:4] != MAGIC:
        raise ValueError("Arquivo não é um .cs2tex")
    (hl,) = struct.unpack("<I", raw[4:8])
    h = json.loads(raw[8:8 + hl])
    o = 8 + hl
    g = zlib.decompress(raw[o:o + h["geometry_length"]])
    nv, nt = h["vertices"], h["triangles"]
    pos = np.frombuffer(g, "<i2", nv * 3, 0).reshape(-1, 3)
    uv = np.frombuffer(g, "<f4", nv * 2, nv * 6).reshape(-1, 2)
    idx = np.frombuffer(g, "<u4", nt * 3, nv * 14).reshape(-1, 3)
    imgs = [raw[o + im["offset"]: o + im["offset"] + im["length"]] for im in h["images"]]
    return h, pos, uv, idx, imgs


def ensure_textured_map(map_name: str, maps_dir: Path, tools_dir: Path, cs2: str | None = None,
                        vrf: str | None = None, cell: float = DEFAULT_CELL, force: bool = False, log=print) -> Path:
    out = maps_dir / f"{map_name}.cs2tex"
    if out.exists() and not force:
        return out
    csgo = find_cs2_csgo_dir(cs2)
    if not csgo:
        raise FileNotFoundError("Não achei o CS2 instalado. Use --cs2 \"...\\Counter-Strike Global Offensive\\game\\csgo\".")
    exe = ensure_vrf(tools_dir, vrf, log)
    with tempfile.TemporaryDirectory() as td:   # ~1 GB de PNGs no meio do caminho; some no fim
        glb = export_textured(exe, csgo, map_name, Path(td), log)
        bake_textured(glb, out, map_name, cell, log=log)
    return out
