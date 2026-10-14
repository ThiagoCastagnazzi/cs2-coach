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
                drop_channels: tuple[tuple[str, str], ...] = (("root_motion", "translation"),),
                rename: dict[int, str] | None = None, anims: dict[str, str] | None = None,
                channel_ok=None) -> dict:
    """glb do Source2Viewer → glb autocontido só com `meshes` (sufixo do nome do nó), cor e animações.

    `rename` = {índice do nó: nome novo}; `anims` = {nome completo: nome novo} (só essas ficam; None = todas,
    com o nome curto). `meshes` vazio = qualquer malha que não seja esqueleto vazio; `meshes=None` = nenhuma
    malha (só nós + animações). `channel_ok(nome_do_nó, path)` filtra canais de animação.
    """
    js, binbuf = _read(src)
    nodes = js["nodes"]
    if meshes is None:
        keep_node = [False] * len(nodes)
    elif meshes:
        keep_node = [("mesh" in n and any(n.get("name", "").endswith("." + m) for m in meshes)) for n in nodes]
    else:
        keep_node = [("mesh" in n and "empty_mesh_reference" not in n.get("name", "")) for n in nodes]
    if meshes is not None and not any(keep_node):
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
        if rename and ni in rename:
            n["name"] = rename[ni]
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
        full = a.get("name", "")
        if anims is not None and full not in anims:
            continue
        chans, samplers, smap = [], [], {}
        for c in a["channels"]:
            if (c["target"].get("node"), c["target"].get("path")) in dropped:
                continue
            if channel_ok and not channel_ok(nodes[c["target"]["node"]].get("name", ""), c["target"].get("path")):
                continue
            si = c["sampler"]
            if si not in smap:
                s = a["samplers"][si]
                samplers.append({"input": acc(s["input"]), "output": acc(s["output"]),
                                 "interpolation": s.get("interpolation", "LINEAR")})
                smap[si] = len(samplers) - 1
            chans.append({"sampler": smap[si], "target": c["target"]})
        if chans:
            out["animations"].append({"name": anims[full] if anims is not None else full.split("/")[-1],
                                      "channels": chans, "samplers": samplers})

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


# --------------------------------------------------------------------------- arma na mão (CS-30)
# Braços de 1ª pessoa vêm do próprio agente; as animações de 1ª pessoa (`animation/anims/viewmodel/...`) mexem
# nos ossos dos braços E nos ossos da arma (esqueleto `animation/skeletons/weapons/<esq>.vnmskel`, com
# `weapon`, `bolt`, `clip`...). A malha da arma (weapons/models/...) usa ossos com os mesmos nomes: renomeando os
# dois lados para `<esq>__<osso>`, o navegador prende a arma no esqueleto certo dos braços.
FIRST_PERSON = ("firstperson_default_gloves_arms", "firstperson_sleeves")
CLIP_KINDS = ("idle", "shoot", "reload", "draw")
# Como a arma vai presa na mão (CS-42): o osso `ag1_hand_r` da arma (no cabo) fica no attachment `weapon_hand_r` do
# agente. Igual no SAS e no Phoenix (`.vmdl` descompilado com o Source2Viewer): osso `hand_R`,
# relative_origin [-2.6, -1.4, 0] pol., relative_angles [0, -180, 0] (yaw = giro em Z, os ossos do glb mantêm os
# eixos do Source). Antes só havia o giro de 180° em Z, sem o deslocamento: a arma ficava ~7 cm fora da palma.
WEAPON_HAND_R_ORIGIN = (-2.6, -1.4, 0.0)
INCH = 0.0254


def weapon_hand_matrix() -> list[float]:
    """Attachment `weapon_hand_r` no espaço do osso `hand_R`: matriz 4×4 em metros, coluna a coluna
    (a ordem do `Matrix4.fromArray` do three.js)."""
    m = [[-1.0, 0.0, 0.0, 0.0], [0.0, -1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]   # 180° em Z
    for r, v in enumerate(WEAPON_HAND_R_ORIGIN):
        m[r][3] = round(v * INCH, 6)
    return [m[r][c] for c in range(4) for r in range(4)]


_K = "knife/knife_{0}/weapon_knife_{0}"
# nome da arma no tick (demoparser2) → (modelo em weapons/models/ sem extensão, pasta das animações de 1ª pessoa)
VIEWMODELS: dict[str, tuple[str, str]] = {
    "AK-47": ("ak47/weapon_rif_ak47", "rifle/rifle_ak"), "AUG": ("aug/weapon_rif_aug", "rifle/rifle_aug"),
    "AWP": ("awp/weapon_snip_awp", "rifle/rifle_awp"), "PP-Bizon": ("bizon/weapon_smg_bizon", "rifle/rifle_bizon"),
    "FAMAS": ("famas/weapon_rif_famas", "rifle/rifle_famas"), "G3SG1": ("g3sg1/weapon_snip_g3sg1", "rifle/rifle_g3sg1"),
    "Galil AR": ("galilar/weapon_rif_galilar", "rifle/rifle_galilar"), "M249": ("m249/weapon_mach_m249", "rifle/rifle_m249"),
    "M4A4": ("m4a4/weapon_rif_m4a4", "rifle/rifle_m4a4"),
    "M4A1-S": ("m4a1_silencer/weapon_rif_m4a1_silencer", "rifle/_default_rifle"),
    "MAC-10": ("mac10/weapon_smg_mac10", "rifle/rifle_mac10"), "MAG-7": ("mag7/weapon_shot_mag7", "rifle/rifle_mag7"),
    "MP5-SD": ("mp5sd/weapon_smg_mp5sd", "rifle/rifle_mp5sd"), "MP7": ("mp7/weapon_smg_mp7", "rifle/rifle_mp7"),
    "MP9": ("mp9/weapon_smg_mp9", "rifle/rifle_mp9"), "Negev": ("negev/weapon_mach_negev", "rifle/rifle_negev"),
    "Nova": ("nova/weapon_shot_nova", "rifle/rifle_nova"), "P90": ("p90/weapon_smg_p90", "rifle/rifle_p90"),
    "Sawed-Off": ("sawedoff/weapon_shot_sawedoff", "rifle/rifle_sawedoff"),
    "SCAR-20": ("scar20/weapon_snip_scar20", "rifle/rifle_scar20"), "SG 553": ("sg556/weapon_rif_sg556", "rifle/rifle_sg556"),
    "SSG 08": ("ssg08/weapon_snip_ssg08", "rifle/rifle_ssg08"), "UMP-45": ("ump45/weapon_smg_ump45", "rifle/rifle_ump45"),
    "XM1014": ("xm1014/weapon_shot_xm1014", "rifle/rifle_xm1014"),
    "CZ75-Auto": ("cz75a/weapon_pist_cz75a", "pistol/pistol_cz75a"),
    "Desert Eagle": ("deagle/weapon_pist_deagle", "pistol/pistol_deagle"),
    "Dual Berettas": ("elite/weapon_pist_elite", "pistol/pistol_elite"),
    "Five-SeveN": ("fiveseven/weapon_pist_fiveseven", "pistol/pistol_fiveseven"),
    "Glock-18": ("glock18/weapon_pist_glock18", "pistol/pistol_glock18"),
    "P2000": ("hkp2000/weapon_pist_hkp2000", "pistol/pistol_hkp2000"), "P250": ("p250/weapon_pist_p250", "pistol/pistol_p250"),
    "R8 Revolver": ("revolver/weapon_pist_revolver", "pistol/pistol_revolver"),
    "Tec-9": ("tec9/weapon_pist_tec9", "pistol/pistol_tec9"), "Zeus x27": ("taser/weapon_pist_taser", "pistol/pistol_taser"),
    "USP-S": ("usp_silencer/weapon_pist_usp_silencer", "pistol/_default_pistol"),
    "C4 Explosive": ("c4/weapon_c4", "equipment/c4"),
    "Smoke Grenade": ("grenade/smokegrenade/weapon_smokegrenade", "grenade/grenade_smokegrenade"),
    "Flashbang": ("grenade/flashbang/weapon_flashbang", "grenade/grenade_flashbang"),
    "High Explosive Grenade": ("grenade/hegrenade/weapon_hegrenade", "grenade/grenade_hegrenade"),
    "Molotov": ("grenade/molotov/weapon_molotov", "grenade/grenade_molotov"),
    "Incendiary Grenade": ("grenade/incendiary/weapon_incendiarygrenade", "grenade/grenade_incendiary"),
    "Decoy Grenade": ("grenade/decoy/weapon_decoy", "grenade/_default_grenade"),
    "knife": (_K.format("default_ct"), "knife/_default_knife"), "knife_t": (_K.format("default_t"), "knife/knife_default_t"),
    "Bayonet": (_K.format("bayonet"), "knife/knife_bayonet"), "Bowie Knife": (_K.format("bowie"), "knife/knife_bowie"),
    "Butterfly Knife": (_K.format("butterfly"), "knife/knife_butterfly"),
    "Classic Knife": (_K.format("css"), "knife/knife_css"), "Falchion Knife": (_K.format("falchion"), "knife/knife_falchion"),
    "Flip Knife": (_K.format("flip"), "knife/knife_flip"), "Gut Knife": (_K.format("gut"), "knife/knife_gut"),
    "Huntsman Knife": (_K.format("tactical"), "knife/knife_tactical"), "Karambit": (_K.format("karambit"), "knife/knife_karambit"),
    "Kukri Knife": (_K.format("kukri"), "knife/knife_kukri"), "M9 Bayonet": (_K.format("m9"), "knife/knife_m9"),
    "Navaja Knife": (_K.format("navaja"), "knife/knife_navaja"), "Nomad Knife": (_K.format("outdoor"), "knife/knife_outdoor"),
    "Paracord Knife": (_K.format("cord"), "knife/knife_cord"), "Shadow Daggers": (_K.format("push"), "knife/knife_push"),
    "Skeleton Knife": (_K.format("skeleton"), "knife/knife_skeleton"),
    "Stiletto Knife": (_K.format("stiletto"), "knife/knife_stiletto"),
    "Survival Knife": (_K.format("canis"), "knife/knife_canis"), "Talon Knife": (_K.format("talon"), "knife/knife_talon"),
    "Ursus Knife": (_K.format("ursus"), "knife/knife_ursus"),
}
_LEG_BONES = ("leg_", "ankle", "ball_", "foot", "toe", "knee", "thigh")


def _fp_channel_ok(name: str, path: str) -> bool:
    """Em 1ª pessoa só aparecem braços e arma: pernas e escala (sempre 1) ficam de fora (~metade do tamanho)."""
    return path != "scale" and not any(b in name.lower() for b in _LEG_BONES)


_CLIP_RULES = {   # (prefixos em ordem de preferência, palavras que excluem)
    "idle": (("idle_", "idle1_"), ("idle2", "slide", "empty", "from_activity", "lgcy")),
    "shoot": (("shoot1_", "light_miss1_", "throw_overhand_", "plant_"), ()),
    "reload": (("reload_",), ("empty", "start", "end", "loop")),
    "draw": (("draw_",), ("silenced", "lookat")),
}


def list_viewmodel_clips(vrf: Path, csgo: Path) -> list[str]:
    """Nomes das animações de 1ª pessoa (arquivos .vnmclip_c do pak01, sem extensão). < 1 s."""
    res = subprocess.run([str(vrf), "-i", str(csgo / "pak01_dir.vpk"), "-l", "-f", "animation/anims/viewmodel/"],
                         capture_output=True, text=True, errors="replace")
    out = []
    for line in res.stdout.splitlines():
        p = line.split(" CRC")[0].strip()
        if p.endswith(".vnmclip_c"):
            out.append(p[: -len(".vnmclip_c")])
    return out


def pick_clips(clips: list[str], folder: str) -> dict[str, str]:
    """{idle, shoot, reload, draw} → nome completo, escolhendo dentro de `viewmodel/<folder>/`."""
    base = f"animation/anims/viewmodel/{folder}/"
    here = [c for c in clips if c.startswith(base) and "/" not in c[len(base):]]
    out = {}
    for kind, (prefixes, bad) in _CLIP_RULES.items():
        for pre in prefixes:
            cand = sorted((c for c in here if c[len(base):].startswith(pre) and not any(b in c[len(base):] for b in bad)),
                          key=len)
            if cand:
                out[kind] = cand[0]
                break
    return out


def _weapon_skeletons(js: dict) -> dict[int, str]:
    """Nó → nome do esqueleto de arma (`ak47`, `galil`...) para todos os descendentes de cada raiz de esqueleto."""
    out: dict[int, str] = {}
    for n in js["nodes"]:
        name = n.get("name", "")
        if name.startswith("animation/skeletons/weapons/") and name.endswith(".vnmskel"):
            skel = name[len("animation/skeletons/weapons/"): -len(".vnmskel")]
            stack = list(n.get("children", []))
            while stack:
                c = stack.pop()
                out[c] = skel
                stack += js["nodes"][c].get("children", [])
    return out


def _clip_skeleton(js: dict, clip_full: str, owner: dict[int, str]) -> str | None:
    for a in js.get("animations", []):
        if a.get("name") == clip_full:
            hits = [owner[c["target"]["node"]] for c in a["channels"] if c["target"]["node"] in owner]
            return max(set(hits), key=hits.count) if hits else None
    return None


def export_model(vrf: Path, csgo: Path, vmdl: str, out_dir: Path, anims: list[str] | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    glb = out_dir / (Path(vmdl).stem + ".glb")
    cmd = [str(vrf), "-i", str(csgo / "pak01_dir.vpk"), "--vpk_filepath", vmdl, "-o", str(glb),
           "--gltf_export_format", "glb", "--gltf_export_materials"]
    if anims:
        cmd += ["--gltf_export_animations", "--gltf_animation_list", ",".join(anims)]
    cmd.append("-d")
    res = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if res.returncode != 0 or not glb.exists():
        raise RuntimeError(f"Source2Viewer falhou em {vmdl} ({res.returncode}): {res.stdout[-600:]}{res.stderr[-600:]}")
    return glb


def ensure_viewmodels(weapons, models_dir: Path, tools_dir: Path, cs2: str | None = None, vrf: str | None = None,
                      force: bool = False, log=print) -> dict:
    """Braços de 1ª pessoa de cada time + a malha de cada arma de `weapons` (nomes do tick).

    Saída: {"ct": {"arms": glb, "weapons": {nome: {"glb", "anims", "clips": {idle, shoot, reload, draw},
    "skeleton"}}}, "t": ...}. Cache em `models_dir/viewmodels/`: `<agente>_arms.glb` (só malha, sem animação) +
    `<agente>_arms.json`, `<agente>/<modelo>.glb` (só as 4 animações daquela arma; mesma hierarquia de nós, então as
    trilhas casam pelo nome) e `weapons/<modelo>.glb` (malha da arma).
    """
    vm_dir = models_dir / "viewmodels"
    wanted = [w for w in dict.fromkeys(weapons) if w in VIEWMODELS]
    state = {}

    def tools():
        if not state:
            csgo = find_cs2_csgo_dir(cs2)
            if not csgo:
                raise FileNotFoundError("Não achei o CS2 instalado.")
            state["csgo"], state["exe"] = csgo, ensure_vrf(tools_dir, vrf, log)
        return state["exe"], state["csgo"]

    result = {}
    for team, agent in AGENTS.items():
        arms, info_path = vm_dir / f"{agent}_arms.glb", vm_dir / f"{agent}_arms.json"
        if force or not arms.exists() or not info_path.exists():
            exe, csgo = tools()
            clips = list_viewmodel_clips(exe, csgo)
            per_weapon = {w: pick_clips(clips, folder) for w, (_, folder) in VIEWMODELS.items()}
            names = sorted({c for d in per_weapon.values() for c in d.values()})
            log(f"Exportando os braços de 1ª pessoa de {agent} ({len(names)} animações)…")
            with tempfile.TemporaryDirectory() as td:
                raw = export_model(exe, csgo, f"agents/models/{agent}/{agent}.vmdl_c", Path(td), names)
                js, _ = _read(raw)
                owner = _weapon_skeletons(js)
                rename = {i: f"{skel}__{js['nodes'][i].get('name', '')}" for i, skel in owner.items()}
                short = {c: c.split("/")[-1] for c in names}
                compact_glb(raw, arms, meshes=FIRST_PERSON, drop_channels=(), rename=rename, anims={})
                info = {}
                for w, d in per_weapon.items():
                    if not d.get("idle"):
                        continue
                    model = Path(VIEWMODELS[w][0]).name
                    anim_glb = vm_dir / agent / f"{model}.glb"
                    if not anim_glb.exists() or force:
                        compact_glb(raw, anim_glb, meshes=None, drop_channels=(), rename=rename,
                                    anims={v: short[v] for v in d.values()}, channel_ok=_fp_channel_ok)
                    info[w] = {"clips": {k: short[v] for k, v in d.items()},
                               "skeleton": _clip_skeleton(js, d["idle"], owner)}
            info_path.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        info = json.loads(info_path.read_text(encoding="utf-8"))
        result[team] = {"arms": arms, "weapons": {}, "hand": weapon_hand_matrix()}
        for w in wanted:
            if w not in info:
                continue
            model, _ = VIEWMODELS[w]
            skel = info[w]["skeleton"]
            glb = vm_dir / "weapons" / f"{Path(model).name}.glb"
            if force or not glb.exists():
                exe, csgo = tools()
                with tempfile.TemporaryDirectory() as td:
                    # sem --gltf_export_animations o Source2Viewer não exporta o esqueleto (skin) da arma;
                    # pede só a "dropped" (curta) e descarta depois
                    raw = export_model(exe, csgo, f"weapons/models/{model}.vmdl_c", Path(td), ["dropped"])
                    js, _ = _read(raw)
                    mesh_names = [n.get("name", "") for n in js["nodes"] if "mesh" in n]
                    pick = "body_hd" if any(n.endswith(".body_hd") for n in mesh_names) else ""
                    joints = {j for s in js.get("skins", []) for j in s["joints"]}
                    rename = {j: f"{skel}__{js['nodes'][j].get('name', '')}" for j in joints} if skel else None
                    compact_glb(raw, glb, meshes=(pick,) if pick else (), drop_channels=(), rename=rename, anims={})
                log(f"Arma {w}: {glb.name}")
            result[team]["weapons"][w] = {"glb": glb, "anims": vm_dir / agent / f"{Path(model).name}.glb",
                                          "clips": info[w]["clips"], "skeleton": skel}
    return result
