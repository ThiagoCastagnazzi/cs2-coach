"""Testes do mapa com texturas (maptex.py) com glb e imagens sintéticas."""

import json
import struct

import numpy as np
import pandas as pd
import pytest

from cs2coach.mapgeo import INCH
from cs2coach.maptex import _cluster_uv, bake_textured, read_cs2tex

Image = pytest.importorskip("PIL.Image")


def _write_glb_tex(path, positions, uvs, indices, image_uri, alpha="OPAQUE", tint=(1, 1, 1, 1),
                   name="agg_merge_dust_plaster_01"):
    pos = np.asarray(positions, np.float32); uv = np.asarray(uvs, np.float32); idx = np.asarray(indices, np.uint32)
    binbuf = pos.tobytes() + uv.tobytes() + idx.tobytes()
    mat = {"name": "materials/x.vmat", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "baseColorFactor": list(tint)}}
    if alpha != "OPAQUE":
        mat["alphaMode"] = alpha
    js = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
        "meshes": [{"name": name, "primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "material": 0}]}],
        "materials": [mat], "textures": [{"source": 0}], "images": [{"uri": image_uri}],
        "buffers": [{"byteLength": len(binbuf)}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": pos.nbytes},
                        {"buffer": 0, "byteOffset": pos.nbytes, "byteLength": uv.nbytes},
                        {"buffer": 0, "byteOffset": pos.nbytes + uv.nbytes, "byteLength": idx.nbytes}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(pos), "type": "VEC3"},
                      {"bufferView": 1, "componentType": 5126, "count": len(uv), "type": "VEC2"},
                      {"bufferView": 2, "componentType": 5125, "count": len(idx), "type": "SCALAR"}],
    }
    j = json.dumps(js).encode(); j += b" " * (-len(j) % 4)
    binbuf += b"\0" * (-len(binbuf) % 4)
    body = struct.pack("<II", len(j), 0x4E4F534A) + j + struct.pack("<II", len(binbuf), 0x004E4942) + binbuf
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body)


def test_cluster_uv_nao_junta_atraves_da_costura():
    # 4 vértices no mesmo ponto: 2 com UV ~0 e 2 com UV ~0,5 (costura) → 2 vértices, não 1
    cs = np.zeros((4, 3)); uv = np.array([[0.0, 0.0], [0.01, 0.0], [0.5, 0.5], [0.51, 0.5]])
    pos, uvm, _ = _cluster_uv(cs, uv, np.zeros((0, 3), np.int64), cell=6.0)
    assert len(pos) == 2
    assert sorted(np.round(uvm[:, 0], 3).tolist()) == [0.005, 0.505]


def test_bake_textured_le_volta(tmp_path):
    img = Image.new("RGBA", (1024, 512), (200, 40, 30, 255))
    img.save(tmp_path / "parede.png")
    s = 1000 * INCH
    _write_glb_tex(tmp_path / "m.glb", [[0, 0, 0], [s, 0, 0], [0, s / 2, s]], [[0, 0], [2, 0], [0, 3]], [0, 1, 2],
                   "parede.png", tint=(0.5, 0.5, 0.5, 1))
    h = bake_textured(tmp_path / "m.glb", tmp_path / "m.cs2tex", "de_x", cell=1.0, tex_size=256, log=lambda *_: None)
    h2, pos, uv, idx, imgs = read_cs2tex(tmp_path / "m.cs2tex")
    assert h2["triangles"] == 1 == h["triangles"]
    assert {tuple(p) for p in pos[idx[0]].tolist()} == {(0, 0, 0), (0, 1000, 0), (1000, 0, 500)}   # mesmos eixos do mapgeo
    assert sorted(map(tuple, uv.round(3).tolist())) == [(0, 0), (0, 3), (2, 0)]                  # UV preservada (repete)
    m = h2["materials"][0]
    assert m["color"] == [0.5, 0.5, 0.5] and m["image"] == 0 and (m["start"], m["count"]) == (0, 1)
    assert h2["images"][0]["w"] == 256 and h2["images"][0]["h"] == 128                           # reduzida
    import io
    with Image.open(io.BytesIO(imgs[0])) as w:
        assert w.format == "WEBP" and w.mode == "RGB"                                             # opaco: sem alpha


def test_bake_textured_mantem_alpha_e_pula_lixo(tmp_path):
    Image.new("RGBA", (64, 64), (0, 255, 0, 0)).save(tmp_path / "folha.png")
    tri = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
    _write_glb_tex(tmp_path / "f.glb", tri, [[0, 0], [1, 0], [0, 1]], [0, 1, 2], "folha.png", alpha="MASK", name="palm_frond")
    bake_textured(tmp_path / "f.glb", tmp_path / "f.cs2tex", "x", cell=0.001, log=lambda *_: None)
    h, *_, imgs = read_cs2tex(tmp_path / "f.cs2tex")
    assert h["materials"][0]["alpha"] == "MASK"
    import io
    with Image.open(io.BytesIO(imgs[0])) as w:
        assert w.mode == "RGBA"
    _write_glb_tex(tmp_path / "b.glb", tri, [[0, 0], [1, 0], [0, 1]], [0, 1, 2], "folha.png",
                   name="n0_lr0_c0_s_cb_bl_mesh_blocklight0_noshadow")
    with pytest.raises(RuntimeError):
        bake_textured(tmp_path / "b.glb", tmp_path / "b.cs2tex", "x", log=lambda *_: None)


def test_viewer_prefere_mapa_com_textura(tmp_path):
    from cs2coach.viewer import prepare
    from tests.test_replay import make_match
    m = make_match()
    m.ticks = m.ticks.assign(health=100, duck=0.0, weapon=pd.Categorical(["AK-47"] * len(m.ticks)))
    m.rounds = pd.DataFrame([{"round": 1, "start": 100, "end": 590, "winner": 2}])
    mapa, tex = tmp_path / "x.cs2map", tmp_path / "x.cs2tex"
    mapa.write_bytes(b"malha"); tex.write_bytes(b"CS2T...")
    files = prepare(m, None, mapa, tex)
    meta = json.loads(files["/api/meta.json"])
    assert meta["has_map_tex"] and not meta["has_map_mesh"] and files["/api/maptex.bin"] == b"CS2T..."
    meta2 = json.loads(prepare(m, None, mapa, None)["/api/meta.json"])
    assert meta2["has_map_mesh"] and not meta2["has_map_tex"]
