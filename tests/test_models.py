"""Testes dos agentes do CS2 (models.py) com um glb sintético no formato do Source2Viewer."""

import json
import struct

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
