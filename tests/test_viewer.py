"""Testes do visualizador: mapa (mapgeo) e dados de reprodução (playback)."""

import json
import struct
import zlib

import numpy as np
import pandas as pd

from cs2coach.analysis import analyze, enrich_shots
from cs2coach.mapgeo import INCH, bake, color_for, read_cs2map
from cs2coach.playback import FIELDS, MISSING, build_playback
from tests.test_replay import make_match


def _write_glb(path, positions, indices, name="n0_lr0_agg_merge_hr_dust_plaster_01_0_fragment1", matrix=None):
    pos = np.asarray(positions, np.float32); idx = np.asarray(indices, np.uint32)
    binbuf = pos.tobytes() + idx.tobytes()
    js = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, **({"matrix": matrix} if matrix else {})}],
        "meshes": [{"name": name, "primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "buffers": [{"byteLength": len(binbuf)}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": pos.nbytes},
                        {"buffer": 0, "byteOffset": pos.nbytes, "byteLength": idx.nbytes}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(pos), "type": "VEC3"},
                      {"bufferView": 1, "componentType": 5125, "count": len(idx), "type": "SCALAR"}],
    }
    j = json.dumps(js).encode(); j += b" " * (-len(j) % 4)
    binbuf += b"\0" * (-len(binbuf) % 4)
    body = struct.pack("<II", len(j), 0x4E4F534A) + j + struct.pack("<II", len(binbuf), 0x004E4942) + binbuf
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body)


def test_bake_converte_eixos_e_unidades(tmp_path):
    # um triângulo grande em metros, no referencial do glTF do Source2Viewer
    s = 1000 * INCH
    tri = [[0, 0, 0], [s, 0, 0], [0, s / 2, s]]
    glb = tmp_path / "m.glb"; out = tmp_path / "m.cs2map"
    _write_glb(glb, tri, [0, 1, 2])
    h = bake(glb, out, "de_test", cell=1.0, log=lambda *_: None)
    h2, pos, col, idx = read_cs2map(out)
    assert h2["triangles"] == 1 == h["triangles"]
    # glTF (x, y, z) → CS (z, x, y) / polegada
    got = {tuple(p) for p in pos[idx[0]].tolist()}
    assert got == {(0, 0, 0), (0, 1000, 0), (1000, 0, 500)}
    assert h2["palette"][col[0]] == "#cdb38f"   # reboco


def test_bake_descarta_lixo_visual(tmp_path):
    glb = tmp_path / "w.glb"
    _write_glb(glb, [[0, 0, 0], [1, 0, 0], [0, 1, 0]], [0, 1, 2], name="n0_lr0_c0_s_cb_bl_mesh_blocklight0_noshadow")
    try:
        bake(glb, tmp_path / "w.cs2map", "x", log=lambda *_: None)
        assert False, "deveria falhar: nada aproveitável"
    except RuntimeError:
        pass


def test_cor_por_material():
    pal = {"madeira": color_for("dust_door_46x106_06b"), "planta": color_for("palm_frond_01"),
           "metal": color_for("dust_garbage_container_color")}
    assert len(set(pal.values())) == 3


def test_playback_frames_e_eventos():
    m = make_match()
    t = m.ticks
    m.ticks = t.assign(health=100, duck=0.0, weapon=pd.Categorical(["AK-47"] * len(t)))
    m.rounds = pd.DataFrame([{"round": 1, "start": 100, "end": 590, "winner": 2}])
    rep = analyze(m)
    meta, frames = build_playback(m, enrich_shots(m), rep)
    data = np.frombuffer(zlib.decompress(frames), "<i2").reshape(meta["frames"], len(meta["players"]), FIELDS)
    a = [p["key"] for p in meta["players"]].index("a")
    f = (300 - meta["tick0"]) // meta["step"]
    assert data[f, a, 0] == 400 and data[f, a, 3] == 9000          # X e yaw*100
    assert data[f, a, 7] & 1 == 1                                    # vivo
    c = [p["key"] for p in meta["players"]].index("c")
    assert data[f, c, 7] & 1 == 0                                    # morto
    assert meta["mistakes"] and meta["mistakes"][0]["t"] == 300
    assert meta["kills"][0]["v"] == [p["key"] for p in meta["players"]].index("b")
    assert meta["rounds"][0]["n"] == 1


def test_buttons_to_keys_mapeia_bits_do_demoparser():
    from cs2coach.parsing import KEY_NAMES, buttons_to_keys
    bit = {n: 1 << i for i, n in enumerate(KEY_NAMES)}
    # FORWARD(1<<3) + LEFT(1<<9) + "WALK"/IN_SPEED(1<<16) + SCOREBOARD(1<<33, ignorado)
    got = buttons_to_keys(np.array([(1 << 3) | (1 << 9) | (1 << 16) | (1 << 33), 1 | (1 << 2), np.nan]))
    assert got[0] == bit["W"] | bit["A"] | bit["WALK"]
    assert got[1] == bit["FIRE"] | bit["DUCK"]
    assert got[2] == 0                                    # sem dado
    assert got.dtype == np.uint16


def test_playback_teclas_or_no_frame_e_no_erro():
    from cs2coach.parsing import KEY_NAMES
    bit = {n: 1 << i for i, n in enumerate(KEY_NAMES)}
    m = make_match()
    t = m.ticks
    # "a" segura D até o tick 286, toca A só no tick 287 (ímpar: cairia entre dois frames) e atira no 300
    keys = np.where(t["tick"] <= 286, bit["D"], 0)
    keys = np.where(t["tick"] == 287, bit["A"], keys)
    keys = np.where(t["tick"] == 300, bit["FIRE"], keys)
    keys = np.where(t["player"] == "a", keys, 0).astype(np.uint16)
    m.ticks = t.assign(health=100, duck=0.0, weapon=pd.Categorical(["AK-47"] * len(t)), keys=keys)
    m.rounds = pd.DataFrame([{"round": 1, "start": 100, "end": 590, "winner": 2}])
    meta, frames = build_playback(m, enrich_shots(m), analyze(m))
    assert meta["has_keys"] and meta["key_names"] == KEY_NAMES
    data = np.frombuffer(zlib.decompress(frames), "<i2").reshape(meta["frames"], len(meta["players"]), FIELDS)
    a = [p["key"] for p in meta["players"]].index("a")
    k = meta["fields"].index("keys")
    f = lambda tick: (tick - meta["tick0"]) // meta["step"]
    assert data[f(286), a, k] == bit["D"] | bit["A"]          # o toque de 1 tick não se perde
    assert data[f(250), a, k] == bit["D"]
    assert data[f(300), a, k] == bit["FIRE"]
    # no erro, as teclas vêm tick a tick (sem OR) nos 48 ticks antes do tiro
    ks = meta["mistakes"][0]["keys"]
    assert len(ks) == meta["keys_window"] + 1
    assert ks[-1] == bit["FIRE"] and ks[-14] == bit["A"] and ks[-15] == bit["D"]


def test_playback_sem_teclas():
    m = make_match()
    t = m.ticks
    m.ticks = t.assign(health=100, duck=0.0, weapon=pd.Categorical(["AK-47"] * len(t)))
    meta, frames = build_playback(m, enrich_shots(m), analyze(m))
    assert meta["has_keys"] is False and meta["mistakes"][0]["keys"] is None
    data = np.frombuffer(zlib.decompress(frames), "<i2").reshape(meta["frames"], len(meta["players"]), FIELDS)
    assert (data[:, :, meta["fields"].index("keys")] == MISSING).all()
