"""Testes dos agentes do CS2 (models.py) com um glb sintético no formato do Source2Viewer."""

import json
import struct
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cs2coach.models import animation_list, compact_glb
from cs2coach.weapons import anim_kind

Image = pytest.importorskip("PIL.Image")


def _glb_agente(path, img_uri):
    """Esqueleto (root_motion → pelvis), 2 malhas (corpo de 3ª pessoa e uma 'arma' a descartar),
    1 material com textura e 1 animação com translação + rotação no root_motion e rotação na pelvis."""
    pos = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)
    uv = np.array([[0, 0], [1, 0], [0, 1]], np.float32)
    tan = np.zeros((3, 4), np.float32)
    joints = np.zeros((3, 4), np.uint16); weights = np.tile(np.array([1, 0, 0, 0], np.float32), (3, 1))
    idx = np.array([0, 1, 2], np.uint32)
    ibm = np.tile(np.eye(4, dtype=np.float32).T.reshape(-1), 2)
    t = np.array([0, 1], np.float32)
    rm_t = np.array([[0, 0, 0], [5, 0, 0]], np.float32)
    rm_r = np.array([[-0.5, -0.5, -0.5, 0.5]] * 2, np.float32)
    pv_r = np.array([[0, 0, 0, 1], [0, 0.7071, 0, 0.7071]], np.float32)
    parts = [pos, uv, tan, joints, weights, idx, ibm, t, rm_t, rm_r, pv_r]
    views, buf = [], b""
    for p in parts:
        views.append({"buffer": 0, "byteOffset": len(buf), "byteLength": p.nbytes})
        buf += p.tobytes()
        buf += b"\0" * (-len(buf) % 4)
    A = lambda v, ct, n, tp: {"bufferView": v, "componentType": ct, "count": n, "type": tp}
    acc = [A(0, 5126, 3, "VEC3"), A(1, 5126, 3, "VEC2"), A(2, 5126, 3, "VEC4"), A(3, 5123, 3, "VEC4"),
           A(4, 5126, 3, "VEC4"), A(5, 5125, 3, "SCALAR"), A(6, 5126, 2, "MAT4"), A(7, 5126, 2, "SCALAR"),
           A(8, 5126, 2, "VEC3"), A(9, 5126, 2, "VEC4"), A(10, 5126, 2, "VEC4")]
    prim = {"attributes": {"POSITION": 0, "TEXCOORD_0": 1, "TANGENT": 2, "JOINTS_0": 3, "WEIGHTS_0": 4},
            "indices": 5, "material": 0}
    js = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0, 3, 4]}],
        "nodes": [{"name": "agents\\models\\x\\x.vmdl_c", "children": [1]},
                  {"name": "root_motion", "children": [2]},
                  {"name": "pelvis", "rotation": [0.5, 0.5, 0.5, 0.5]},
                  {"name": "agents\\models\\x\\x.vmdl_c.thirdperson_body", "mesh": 0, "skin": 0},
                  {"name": "animation/skeletons/weapons/ak47.vnmskel.empty_mesh_reference", "mesh": 1, "skin": 1}],
        "meshes": [{"primitives": [prim]}, {"primitives": [prim]}],
        "skins": [{"joints": [1, 2], "inverseBindMatrices": 6}, {"joints": [1, 2], "inverseBindMatrices": 6}],
        "materials": [{"name": "corpo", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}},
                       "normalTexture": {"index": 0}}],
        "textures": [{"source": 0}], "images": [{"uri": img_uri}],
        "animations": [{"name": "animation/anims/world/rifle/_default_rifle/run_n_rifle",
                        "channels": [{"sampler": 0, "target": {"node": 1, "path": "translation"}},
                                     {"sampler": 1, "target": {"node": 1, "path": "rotation"}},
                                     {"sampler": 2, "target": {"node": 2, "path": "rotation"}}],
                        "samplers": [{"input": 7, "output": 8}, {"input": 7, "output": 9}, {"input": 7, "output": 10}]}],
        "buffers": [{"byteLength": len(buf)}], "bufferViews": views, "accessors": acc,
    }
    j = json.dumps(js).encode(); j += b" " * (-len(j) % 4)
    body = struct.pack("<II", len(j), 0x4E4F534A) + j + struct.pack("<II", len(buf), 0x004E4942) + buf
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body)


def _ler(path):
    d = path.read_bytes()
    n = struct.unpack("<I", d[12:16])[0]
    js = json.loads(d[20:20 + n])
    o = 20 + n
    return js, d[o + 8:o + 8 + struct.unpack("<I", d[o:o + 4])[0]]


def test_compact_glb_enxuga_o_agente(tmp_path):
    Image.new("RGB", (2048, 2048), (90, 80, 70)).save(tmp_path / "corpo.png")
    _glb_agente(tmp_path / "x.glb", "corpo.png")
    info = compact_glb(tmp_path / "x.glb", tmp_path / "out.glb", tex_size=256)
    js, binbuf = _ler(tmp_path / "out.glb")
    assert info["triangles"] == 1 and len(js["meshes"]) == 1 and len(js["skins"]) == 1   # a "arma" saiu
    assert [n.get("mesh") for n in js["nodes"]] == [None, None, None, 0, None]
    attrs = js["meshes"][0]["primitives"][0]["attributes"]
    assert "TANGENT" not in attrs and {"POSITION", "TEXCOORD_0", "JOINTS_0", "WEIGHTS_0"} <= set(attrs)
    m = js["materials"][0]
    assert "normalTexture" not in m and m["pbrMetallicRoughness"]["baseColorTexture"] == {"index": 0}
    assert js["images"][0]["mimeType"] == "image/jpeg" and "uri" not in js["images"][0]           # embutida
    a = js["animations"][0]
    assert a["name"] == "run_n_rifle"
    alvos = {(js["nodes"][c["target"]["node"]]["name"], c["target"]["path"]) for c in a["channels"]}
    # a translação do root_motion sai (a posição vem da demo); a rotação fica (converte Z-cima → Y-cima)
    assert alvos == {("root_motion", "rotation"), ("pelvis", "rotation")}
    assert len(binbuf) == js["buffers"][0]["byteLength"]
    for bv in js["bufferViews"]:
        assert bv["byteOffset"] % 4 == 0 and bv["byteOffset"] + bv["byteLength"] <= len(binbuf)


def test_lista_de_animacoes():
    a = animation_list()
    assert len(a) == 42 and len(set(a)) == 42
    assert "animation/anims/world/rifle/_default_rifle/run_n_rifle" in a
    assert "animation/anims/world/knife/_default_knife/idle_crouch_knife" in a


@pytest.mark.parametrize("nome,tipo", [("AK-47", "rifle"), ("AWP", "rifle"), ("MAC-10", "rifle"), ("Glock-18", "pistol"),
                                      ("Desert Eagle", "pistol"), ("knife_t", "knife"), ("Karambit", "knife"),
                                      ("Butterfly Knife", "knife"), ("Smoke Grenade", "pistol"), ("C4 Explosive", "pistol"),
                                      ("Zeus x27", "pistol"), ("", "rifle")])
def test_anim_kind(nome, tipo):
    assert anim_kind(nome) == tipo


def test_viewer_serve_os_agentes(tmp_path):
    from cs2coach.viewer import prepare
    from tests.test_replay import make_match
    m = make_match()
    m.ticks = m.ticks.assign(health=100, duck=0.0, weapon=pd.Categorical(["AK-47"] * len(m.ticks)))
    ct, t = tmp_path / "ct.glb", tmp_path / "t.glb"
    ct.write_bytes(b"glTF-ct"); t.write_bytes(b"glTF-t")
    files = prepare(m, None, None, None, {"ct": ct, "t": t})
    meta = json.loads(files["/api/meta.json"])
    assert meta["agents"] == {"ct": "/api/agent_ct.glb", "t": "/api/agent_t.glb"}
    assert files["/api/agent_t.glb"] == b"glTF-t" and meta["weapon_kind"]["AK-47"] == "rifle"
    # faltando um time → cápsulas
    assert json.loads(prepare(m, None, None, None, {"ct": ct})["/api/meta.json"])["agents"] is None


# ------------------------------------------------------------------ arma na mão (CS-30)

def test_pick_clips_escolhe_idle_tiro_recarga_saque():
    from cs2coach.models import pick_clips
    base = "animation/anims/viewmodel/rifle/rifle_ak/"
    clips = [base + n for n in ("idle_ak", "shoot1_ak", "reload_ak", "draw_ak", "lookat01_draw_ak", "idle2_ak")]
    clips += ["animation/anims/viewmodel/rifle/rifle_ssg08/idle_ssg08_lgcy", "animation/anims/viewmodel/rifle/rifle_ssg08/idle_ssg08",
              "animation/anims/viewmodel/rifle/rifle_xm1014/reload_start_xm1014",
              "animation/anims/viewmodel/knife/knife_default_t/light_miss1_default_t"]
    assert pick_clips(clips, "rifle/rifle_ak") == {k: base + v for k, v in
                                                    {"idle": "idle_ak", "shoot": "shoot1_ak", "reload": "reload_ak",
                                                     "draw": "draw_ak"}.items()}
    assert pick_clips(clips, "rifle/rifle_ssg08")["idle"].endswith("/idle_ssg08")       # sem o _lgcy
    assert "reload" not in pick_clips(clips, "rifle/rifle_xm1014")                       # reload_start não é recarga inteira
    assert pick_clips(clips, "knife/knife_default_t")["shoot"].endswith("light_miss1_default_t")


def test_esqueleto_da_arma_pelo_clipe():
    from cs2coach.models import _clip_skeleton, _weapon_skeletons
    js = {"nodes": [{"name": "animation/skeletons/weapons/ak47.vnmskel", "children": [1]},
                    {"name": "weapon", "children": [2]}, {"name": "clip"},
                    {"name": "animation/skeletons/weapons/glock18.vnmskel", "children": [4]}, {"name": "weapon"},
                    {"name": "hand_R"}],
          "animations": [{"name": "a/idle_ak", "channels": [{"target": {"node": 1}}, {"target": {"node": 2}},
                                                            {"target": {"node": 5}}]}]}
    owner = _weapon_skeletons(js)
    assert owner == {1: "ak47", 2: "ak47", 4: "glock18"}
    assert _clip_skeleton(js, "a/idle_ak", owner) == "ak47" and _clip_skeleton(js, "nao/existe", owner) is None


def test_tabela_de_armas_cobre_os_nomes_da_demo():
    from cs2coach.models import VIEWMODELS
    from cs2coach.weapons import WEAPONS
    faltando = {info.name for info in WEAPONS.values()} - set(VIEWMODELS)
    assert not faltando, faltando
    for nome in ["knife", "knife_t", "Karambit", "Smoke Grenade", "C4 Explosive", "Zeus x27"]:
        assert nome in VIEWMODELS
    assert all(folder.split("/")[0] in {"rifle", "pistol", "knife", "grenade", "equipment"} for _, folder in VIEWMODELS.values())


def test_compact_glb_so_animacoes_e_canais(tmp_path):
    Image.new("RGB", (64, 64)).save(tmp_path / "c.png")
    _glb_agente(tmp_path / "x.glb", "c.png")
    js_in, _ = _ler(tmp_path / "x.glb")
    nome = js_in["animations"][0]["name"]
    compact_glb(tmp_path / "x.glb", tmp_path / "a.glb", meshes=None, drop_channels=(), rename={2: "ak47__pelvis"},
                anims={nome: "idle_ak"}, channel_ok=lambda n, p: p != "translation")
    js, _ = _ler(tmp_path / "a.glb")
    assert "meshes" not in js or not js["meshes"]                                   # só nós + animação
    assert js["nodes"][2]["name"] == "ak47__pelvis"
    a = js["animations"][0]
    assert a["name"] == "idle_ak" and {c["target"]["path"] for c in a["channels"]} == {"rotation"}
    compact_glb(tmp_path / "x.glb", tmp_path / "b.glb", anims={})
    assert "animations" not in _ler(tmp_path / "b.glb")[0]


def test_viewer_serve_a_arma_na_mao_sob_demanda(tmp_path):
    from cs2coach.viewer import prepare
    from tests.test_replay import make_match
    m = make_match()
    m.ticks = m.ticks.assign(health=100, duck=0.0, weapon=pd.Categorical(["AK-47"] * len(m.ticks)))
    f = {}
    for nome in ("ct.glb", "t.glb", "arms_ct.glb", "arms_t.glb", "ak.glb", "ak_ct.glb", "ak_t.glb"):
        f[nome] = tmp_path / nome
        f[nome].write_bytes(nome.encode())
    vm = {team: {"arms": f[f"arms_{team}.glb"],
                 "weapons": {"AK-47": {"glb": f["ak.glb"], "anims": f[f"ak_{team}.glb"],
                                       "clips": {"idle": "idle_ak"}, "skeleton": "ak47"}}} for team in ("ct", "t")}
    files = prepare(m, None, None, None, {"ct": f["ct.glb"], "t": f["t.glb"]}, vm)
    meta = json.loads(files["/api/meta.json"])
    ak = meta["viewmodels"]["t"]["weapons"]["AK-47"]
    assert ak == {"mesh": "/api/vm/weapons/ak.glb", "anims": "/api/vm/t/ak.glb", "clips": {"idle": "idle_ak"}, "skeleton": "ak47"}
    assert meta["viewmodels"]["ct"]["arms"] == "/api/vm/ct/arms.glb"
    assert files["/api/vm/t/ak.glb"] == f["ak_t.glb"]                               # Path: lido só quando pedido
    assert json.loads(prepare(m, None, None, None, None, None)["/api/meta.json"])["viewmodels"] is None


# ------------------------------------------------------------------ encaixe com os modelos de verdade (CS-42)
_VM_DIR = Path(__file__).resolve().parents[1] / "maps" / "models" / "viewmodels"


def _trs(t, r):
    x, y, z, w = r
    m = np.eye(4)
    m[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                 [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                 [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    m[:3, 3] = t
    return m


def _acc(js, buf, i):
    a = js["accessors"][i]
    bv = js["bufferViews"][a["bufferView"]]
    k = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[a["type"]]
    return np.frombuffer(buf, np.float32, a["count"] * k, bv.get("byteOffset", 0) + a.get("byteOffset", 0)).reshape(-1, k)


def _world(js, overrides=None):
    """Matriz de mundo de cada nó (com os valores do 1º quadro de uma animação, se vierem em `overrides`)."""
    nodes = js["nodes"]
    parent = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}
    t = {i: n.get("translation", [0, 0, 0]) for i, n in enumerate(nodes)}
    r = {i: n.get("rotation", [0, 0, 0, 1]) for i, n in enumerate(nodes)}
    for (i, path), v in (overrides or {}).items():
        (t if path == "translation" else r)[i] = v
    memo = {}

    def w(i):
        if i not in memo:
            memo[i] = (w(parent[i]) if i in parent else np.eye(4)) @ _trs(t[i], r[i])
        return memo[i]
    return {n.get("name", ""): w(i) for i, n in enumerate(nodes)}


@pytest.mark.skipif(not (_VM_DIR / "ctm_sas_arms.json").exists(), reason="precisa dos modelos extraídos do CS2")
@pytest.mark.parametrize("arma", ["AK-47", "M4A4", "Glock-18", "Desert Eagle", "knife", "Karambit"])
def test_arma_segue_o_wpn_e_fica_na_mao(arma):
    """CS-43: com o osso `weapon` da arma no `wpn` dos braços (o attachment `weapon` do agente), em todos os quadros do
    idle, do tiro e do saque os dedos da mão direita ficam encostados na malha da arma; parado, o cano das armas de
    fogo aponta para a mira (presa rigidamente à mão, como na CS-42, ele subia ~24°)."""
    from cs2coach.models import VIEWMODELS
    info = json.loads((_VM_DIR / "ctm_sas_arms.json").read_text(encoding="utf-8"))[arma]
    model, skel = Path(VIEWMODELS[arma][0]).name, info["skeleton"]
    if not (_VM_DIR / "weapons" / f"{model}.glb").exists():
        pytest.skip(f"{model}.glb não extraído")
    js, buf = _ler(_VM_DIR / "ctm_sas" / f"{model}.glb")
    wjs, wbuf = _ler(_VM_DIR / "weapons" / f"{model}.glb")
    weapon_rest = _world(wjs)[f"{skel}__weapon"]
    verts = np.concatenate([_acc(wjs, wbuf, p["attributes"]["POSITION"])
                            for n in wjs["nodes"] if "mesh" in n and "skin" in n
                            for p in wjs["meshes"][n["mesh"]]["primitives"]])
    verts = np.c_[verts, np.ones(len(verts))].T
    for kind in ("idle", "shoot", "draw"):
        anim = next(a for a in js["animations"] if a["name"] == info["clips"][kind])
        fim = max(_acc(js, buf, s["input"])[-1, 0] for s in anim["samplers"])
        for t in np.linspace(0, fim, 5):
            quadro = {}
            for c in anim["channels"]:
                if c["target"]["path"] == "scale":
                    continue
                s = anim["samplers"][c["sampler"]]
                ts, vs = _acc(js, buf, s["input"])[:, 0], _acc(js, buf, s["output"])
                i = int(np.clip(np.searchsorted(ts, t, side="right") - 1, 0, len(ts) - 1))
                quadro[(c["target"]["node"], c["target"]["path"])] = vs[i]
            braco = _world(js, quadro)
            malha = (braco["wpn"] @ np.linalg.inv(weapon_rest) @ verts).T[:, :3]
            dedos = np.array([braco[f"finger_{d}_1_R"][:3, 3] for d in ("index", "middle", "ring")])
            dist = np.min(np.linalg.norm(malha[None] - dedos[:, None], axis=2), axis=1)
            assert np.median(dist) * 100 < 4.0, (kind, round(float(t), 2), dist)
            if kind == "idle" and arma not in ("knife", "Karambit"):
                cano = braco["wpn"][:3, :3] @ [1, 0, 0]               # X do osso weapon = cano; frente = +Z
                assert cano[2] > 0.95 and abs(np.degrees(np.arcsin(cano[1]))) < 8
