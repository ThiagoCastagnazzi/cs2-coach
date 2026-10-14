"""Modelos dos agentes do CS2 para o visualizador (CS-29), extraídos do jogo instalado no seu PC.

    cs2coach map --agents          (ou automático no `cs2coach view`, uma vez só)

1. Exporta `agents/models/<agente>/<agente>.vmdl_c` de `pak01_dir.vpk` com o Source2Viewer-CLI, com
   materiais e **só as animações de locomoção** (`ANIM_SETS`: parado, andando, correndo e agachado nas
   4 direções, para rifle, pistola e faca). O agente completo traz 2.091 animações e passa de 1 GB.
2. "Enxuga" o glb (`compact_glb`): fica só a malha de 3ª pessoa (corpo + luvas), sai a translação do
   `root_motion` (a posição vem da demo; a rotação fica, ver `compact_glb`), fica só a textura de cor (reduzida a `TEX_SIZE`, JPEG/PNG embutido) e só os
   atributos que o three.js usa. Resultado: um `.glb` autocontido que o `GLTFLoader` lê.

Os modelos ficam em `maps/models/` (fora do git). Arquivos da Valve: não redistribua.
"""

from __future__ import annotations

import io
import json
import struct
import subprocess
import tempfile
from pathlib import Path

from .mapgeo import ensure_vrf, find_cs2_csgo_dir

# Agente padrão de cada time. A demo de teste usa um único modelo por time e o `m_hModel` do pawn é um
# handle de 64 bits que não deu para traduzir em caminho; ver CLAUDE.md.
AGENTS = {"ct": "ctm_sas", "t": "tm_phoenix"}
ANIM_SETS = {"rifle": "rifle/_default_rifle", "pistol": "pistol/_default_pistol", "knife": "knife/_default_knife"}
MOVES = ("run", "walk", "crouch")
DIRS = "nesw"
THIRD_PERSON = ("thirdperson_body", "thirdperson_default_gloves")
KEEP_ATTRS = ("POSITION", "NORMAL", "TEXCOORD_0", "JOINTS_0", "WEIGHTS_0", "JOINTS_1", "WEIGHTS_1")
TEX_SIZE = 1024


def animation_list(sets: dict[str, str] = ANIM_SETS) -> list[str]:
    out = []
    for kind, path in sets.items():
        names = [f"idle_{kind}", f"idle_crouch_{kind}"] + [f"{m}_{d}_{kind}" for m in MOVES for d in DIRS]
        out += [f"animation/anims/world/{path}/{n}" for n in names]
    return out


def export_agent(vrf: Path, csgo: Path, agent: str, out_dir: Path, anims: list[str], log=print) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    glb = out_dir / f"{agent}.glb"
    cmd = [str(vrf), "-i", str(csgo / "pak01_dir.vpk"), "--vpk_filepath", f"agents/models/{agent}/{agent}.vmdl_c",
           "-o", str(glb), "--gltf_export_format", "glb", "--gltf_export_materials", "--gltf_export_animations",
           "--gltf_animation_list", ",".join(anims), "-d"]
    log(f"Exportando o agente {agent} do seu CS2…")
    res = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if res.returncode != 0 or not glb.exists():
        raise RuntimeError(f"Source2Viewer falhou ({res.returncode}): {res.stdout[-800:]}{res.stderr[-800:]}")
    return glb


# --------------------------------------------------------------------------- glTF enxuto

def _read(path: Path):
    data = path.read_bytes()
    clen, _ = struct.unpack("<II", data[12:20])
    js = json.loads(data[20:20 + clen])
    o = 20 + clen
    blen, _ = struct.unpack("<II", data[o:o + 8])
    return js, data[o + 8:o + 8 + blen]


def _image_bytes(src_dir: Path, img: dict, binbuf: bytes, js: dict, alpha: bool, size: int) -> tuple[bytes, str]:
    from PIL import Image  # import tardio (dependência do --textures/agentes)

    if "uri" in img:
        raw = (src_dir / img["uri"]).read_bytes()
    else:
        bv = js["bufferViews"][img["bufferView"]]
        raw = binbuf[bv.get("byteOffset", 0): bv.get("byteOffset", 0) + bv["byteLength"]]
    with Image.open(io.BytesIO(raw)) as im:
        im.load()
        im = im.convert("RGBA" if alpha else "RGB")
        im.thumbnail((size, size), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        if alpha:
            im.save(buf, "PNG", optimize=True)
            return buf.getvalue(), "image/png"
        im.save(buf, "JPEG", quality=85)
        return buf.getvalue(), "image/jpeg"


def compact_glb(src: Path, dst: Path, meshes: tuple[str, ...] = THIRD_PERSON, tex_size: int = TEX_SIZE,
                drop_channels: tuple[tuple[str, str], ...] = (("root_motion", "translation"),)) -> dict:
    """glb do Source2Viewer → glb autocontido só com `meshes` (sufixo do nome do nó), cor e animações."""
    js, binbuf = _read(src)
    nodes = js["nodes"]
    keep_node = [("mesh" in n and any(n.get("name", "").endswith("." + m) for m in meshes)) for n in nodes]
    if not any(keep_node):
        raise RuntimeError(f"Nenhuma malha {meshes} no glb.")

    out = {"asset": {"version": "2.0", "generator": "cs2coach"}, "scene": js.get("scene", 0), "scenes": js["scenes"],
           "accessors": [], "bufferViews": [], "buffers": [{"byteLength": 0}], "meshes": [], "skins": [],
           "materials": [], "textures": [], "images": [], "samplers": [{}], "animations": []}
    blob = bytearray()

    def add_view(data: bytes) -> int:
        while len(blob) % 4:
            blob.append(0)
        out["bufferViews"].append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
        blob.extend(data)
        return len(out["bufferViews"]) - 1

    acc_map: dict[int, int] = {}

    def acc(i: int) -> int:
        """Copia o accessor i (e o trecho do bufferView que ele usa) para a saída."""
        if i in acc_map:
            return acc_map[i]
        a = dict(js["accessors"][i])
        bv = js["bufferViews"][a["bufferView"]]
        comp = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}[a["componentType"]]
        ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[a["type"]]
        stride = bv.get("byteStride") or comp * ncomp
        start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        length = stride * (a["count"] - 1) + comp * ncomp
        view = add_view(binbuf[start:start + length])
        if bv.get("byteStride"):
            out["bufferViews"][view]["byteStride"] = bv["byteStride"]
        a["bufferView"] = view
        a.pop("byteOffset", None)
        out["accessors"].append(a)
        acc_map[i] = len(out["accessors"]) - 1
        return acc_map[i]

    tex_map: dict[int, int] = {}

    def material(mi: int) -> int:
        m = js["materials"][mi]
        alpha = m.get("alphaMode", "OPAQUE") != "OPAQUE"
        pbr = m.get("pbrMetallicRoughness", {})
        nm = {"name": m.get("name", ""), "doubleSided": bool(m.get("doubleSided", False)),
              "pbrMetallicRoughness": {"baseColorFactor": pbr.get("baseColorFactor", [1, 1, 1, 1]),
                                       "metallicFactor": 0.0, "roughnessFactor": 1.0}}
        if alpha:
            nm["alphaMode"] = m["alphaMode"]
            if "alphaCutoff" in m:
                nm["alphaCutoff"] = m["alphaCutoff"]
        bt = pbr.get("baseColorTexture")
        if bt is not None:
            src_img = js["textures"][bt["index"]]["source"]
            key = src_img * 2 + int(alpha)
            if key not in tex_map:
                data, mime = _image_bytes(src.parent, js["images"][src_img], binbuf, js, alpha, tex_size)
                out["images"].append({"bufferView": add_view(data), "mimeType": mime})
                out["textures"].append({"source": len(out["images"]) - 1, "sampler": 0})
                tex_map[key] = len(out["textures"]) - 1
            nm["pbrMetallicRoughness"]["baseColorTexture"] = {"index": tex_map[key]}
        out["materials"].append(nm)
        return len(out["materials"]) - 1

    mat_map: dict[int, int] = {}
    skin_map: dict[int, int] = {}
    new_nodes = []
    for ni, n in enumerate(nodes):
        n = {k: v for k, v in n.items() if k not in ("mesh", "skin", "extras")}
        src_node = nodes[ni]
        if keep_node[ni]:
            m = js["meshes"][src_node["mesh"]]
            prims = []
            for p in m["primitives"]:
                q = {"attributes": {k: acc(v) for k, v in p["attributes"].items() if k in KEEP_ATTRS},
                     "mode": p.get("mode", 4)}
                if "indices" in p:
                    q["indices"] = acc(p["indices"])
                if "material" in p:
                    if p["material"] not in mat_map:
                        mat_map[p["material"]] = material(p["material"])
                    q["material"] = mat_map[p["material"]]
                prims.append(q)
            out["meshes"].append({"name": m.get("name") or src_node.get("name", ""), "primitives": prims})
            n["mesh"] = len(out["meshes"]) - 1
            if "skin" in src_node:
                si = src_node["skin"]
                if si not in skin_map:
                    s = js["skins"][si]
                    ns = {"joints": s["joints"]}
                    if "inverseBindMatrices" in s:
                        ns["inverseBindMatrices"] = acc(s["inverseBindMatrices"])
                    if "skeleton" in s:
                        ns["skeleton"] = s["skeleton"]
                    out["skins"].append(ns)
                    skin_map[si] = len(out["skins"]) - 1
                n["skin"] = skin_map[si]
        new_nodes.append(n)
    out["nodes"] = new_nodes

    # A rotação do root_motion NÃO sai: é ela que converte o Z-cima das animações para o Y-cima do glTF
    # (quaternion constante [-0,5, -0,5, -0,5, 0,5]); sem ela o agente fica deitado. Só a translação sai.
    dropped = {(i, path) for i, n in enumerate(nodes) for name, path in drop_channels if n.get("name") == name}
    for a in js.get("animations", []):
        chans, samplers, smap = [], [], {}
        for c in a["channels"]:
            if (c["target"].get("node"), c["target"].get("path")) in dropped:
                continue
            si = c["sampler"]
            if si not in smap:
                s = a["samplers"][si]
                samplers.append({"input": acc(s["input"]), "output": acc(s["output"]),
                                 "interpolation": s.get("interpolation", "LINEAR")})
                smap[si] = len(samplers) - 1
            chans.append({"sampler": smap[si], "target": c["target"]})
        if chans:
            out["animations"].append({"name": a.get("name", "").split("/")[-1], "channels": chans, "samplers": samplers})

    for k in ("skins", "textures", "images", "materials", "animations"):
        if not out[k]:
            del out[k]
    if "textures" not in out:
        del out["samplers"]
    while len(blob) % 4:
        blob.append(0)
    out["buffers"][0]["byteLength"] = len(blob)
    j = json.dumps(out, separators=(",", ":")).encode()
    j += b" " * (-len(j) % 4)
    body = struct.pack("<II", len(j), 0x4E4F534A) + j + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body)
    tris = sum(out["accessors"][p["indices"]]["count"] // 3 for m in out["meshes"] for p in m["primitives"] if "indices" in p)
    return {"triangles": tris, "animations": len(out.get("animations", [])), "images": len(out.get("images", [])),
            "bytes": dst.stat().st_size}


def ensure_agents(models_dir: Path, tools_dir: Path, cs2: str | None = None, vrf: str | None = None,
                  force: bool = False, log=print) -> dict[str, Path]:
    """`maps/models/<agente>.glb` para cada time (`AGENTS`). Devolve {time: caminho}."""
    want = {team: models_dir / f"{agent}.glb" for team, agent in AGENTS.items()}
    if all(p.exists() for p in want.values()) and not force:
        return want
    csgo = find_cs2_csgo_dir(cs2)
    if not csgo:
        raise FileNotFoundError("Não achei o CS2 instalado. Use --cs2 \"...\\Counter-Strike Global Offensive\\game\\csgo\".")
    exe = ensure_vrf(tools_dir, vrf, log)
    anims = animation_list()
    for team, agent in AGENTS.items():
        if want[team].exists() and not force:
            continue
        with tempfile.TemporaryDirectory() as td:
            raw = export_agent(exe, csgo, agent, Path(td), anims, log)
            info = compact_glb(raw, want[team])
        log(f"Agente {agent} pronto: {info['triangles']:,} triângulos, {info['animations']} animações, "
            f"{info['bytes'] / 1e6:.1f} MB em {want[team]}")
    return want
