"""Testes do visualizador: mapa (mapgeo) e dados de reprodução (playback)."""

import json
import struct
import zlib

import numpy as np
import pandas as pd

from cs2coach.analysis import analyze, enrich_shots
from cs2coach.mapgeo import DEFAULT_CELL, INCH, PALETTE, SKIP, _cluster, bake, color_for, read_cs2map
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



def test_cor_por_material_nomes_reais_do_active_duty():
    cor = lambda n: PALETTE[color_for(n)][1] if color_for(n) < len(PALETTE) else "padrão"
    veg, metal, agua = "#6f7f4b", "#7d8389", "#4d7a88"
    assert cor("agg_merge_inferno_stone_wall_trim") != veg          # "fern" dentro de "inferno"
    assert cor("agg_merge_streetlight") != veg                       # "tree" dentro de "street"
    assert cor("agg_merge_corrugated_floor_plate") == metal          # não é tapete ("rug")
    assert cor("agg_merge_metal_crate") == metal and cor("agg_merge_ibeams_clean_color") == metal
    assert cor("ancient_fern_nomotion") == veg and cor("ancient_banyan_trunk") == veg
    assert cor("agg_merge_mall_trees_branches") == veg and cor("agg_merge_weeds") == veg
    assert cor("cb_nomerge1_anubis_water_coast.meshset_0") == agua and cor("agg_merge_hr_river_water_1") == agua
    assert cor("plastic_water_jug2") != agua and cor("watering_can_1") != agua
    assert cor("agg_merge_dust_door_46x") == "#8b6a49"               # madeira continua madeira


def test_skip_cartoes_de_efeito_dos_outros_mapas():
    for lixo in ["n0_lr0_c0_s_cb_nomerge1_anubis_dust_002.meshset_0", "n0_lr0_c0_s_cb_nomerge3_dust_001b.meshset_0",
                 "cb_nomerge2_vertigo_glow_01.meshset_0", "overpass_subway_train_1.unnamed_3"]:
        assert SKIP.search(lixo), lixo
    for bom in ["n0_lr0_agg_nomerge_dust_kasbah_ladder_01_fragment0", "agg_merge_dust_shipping_crate_wood_color"]:
        assert not SKIP.search(bom), bom


def test_cluster_igual_ao_unique_por_linhas():
    """As chaves 1D (otimização) dão o mesmo resultado que o np.unique(axis=0) antigo."""
    rng = np.random.default_rng(0)
    cs = rng.uniform(-3000, 3000, (4000, 3)); tris = rng.integers(0, len(cs), (6000, 3))
    pos, t = _cluster(cs, tris, 37.0)
    q = np.floor(cs / 37.0).astype(np.int64)
    uq, inv = np.unique(q, axis=0, return_inverse=True); inv = inv.reshape(-1)
    ref = np.zeros((len(uq), 3)); cnt = np.zeros(len(uq)); np.add.at(ref, inv, cs); np.add.at(cnt, inv, 1)
    ref /= cnt[:, None]
    rt = inv[tris]; rt = rt[(rt[:, 0] != rt[:, 1]) & (rt[:, 1] != rt[:, 2]) & (rt[:, 0] != rt[:, 2])]
    _, keep = np.unique(np.sort(rt, axis=1), axis=0, return_index=True); rt = rt[np.sort(keep)]
    assert np.allclose(pos, ref) and np.array_equal(t, rt)


def _grade(n, passo):
    """Malha de n×n quadrados (2 triângulos cada) com `passo` u de lado, em metros do glTF."""
    xs = np.arange(n + 1) * passo * INCH
    v = np.array([[0.0, y, x] for y in xs for x in xs])           # glTF (x, y, z) → CS (z, x, y): piso em Z = 0
    i = []
    for r in range(n):
        for c in range(n):
            a = r * (n + 1) + c
            i += [a, a + 1, a + n + 1, a + 1, a + n + 2, a + n + 1]
    return v, i


def test_bake_respeita_orcamento_de_triangulos(tmp_path):
    v, i = _grade(40, 4)                                            # 3200 triângulos de 4 u
    glb = tmp_path / "g.glb"
    _write_glb(glb, v, i)
    h_livre = bake(glb, tmp_path / "a.cs2map", "x", cell=3.0, log=lambda *_: None)
    h = bake(glb, tmp_path / "b.cs2map", "x", cell=3.0, max_triangles=1000, log=lambda *_: None)
    assert h_livre["cell"] == 3.0 and h_livre["triangles"] == 3200
    assert 3.0 < h["cell"] <= 6.0 and h["triangles"] < h_livre["triangles"]


def test_vegetacao_simplifica_mais(tmp_path):
    v, i = _grade(30, 4)
    _write_glb(tmp_path / "p.glb", v, i, name="agg_merge_dust_plaster_01")
    _write_glb(tmp_path / "v.glb", v, i, name="agg_merge_palm_frond_01")
    hp = bake(tmp_path / "p.glb", tmp_path / "p.cs2map", "x", cell=DEFAULT_CELL, log=lambda *_: None)
    hv = bake(tmp_path / "v.glb", tmp_path / "v.cs2map", "x", cell=DEFAULT_CELL, log=lambda *_: None)
    assert hv["triangles"] < hp["triangles"]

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
    assert meta["shots"] == [[300, a, [p["key"] for p in meta["players"]].index("b"), 1]]   # tiro → vítima, cabeça (CS-60/61)


def test_playback_zoom_no_flags():
    """Scope (CS-62): o nível de zoom vai nos bits 6–7 do flags, sem mexer em vivo/CT/agachado."""
    m = make_match()
    t = m.ticks
    zoom = np.where((t["player"] == "a") & (t["tick"] >= 200), 2, 0).astype("int8")
    m.ticks = t.assign(health=100, duck=0.0, weapon=pd.Categorical(["AWP"] * len(t)), zoom=zoom)
    meta, frames = build_playback(m, enrich_shots(m), analyze(m))
    data = np.frombuffer(zlib.decompress(frames), "<i2").reshape(meta["frames"], len(meta["players"]), FIELDS)
    a = [p["key"] for p in meta["players"]].index("a")
    fl = meta["fields"].index("flags")
    f = lambda tick: (tick - meta["tick0"]) // meta["step"]
    assert (data[f(250), a, fl] >> 6) & 3 == 2 and data[f(250), a, fl] & 1 == 1
    assert (data[f(150), a, fl] >> 6) & 3 == 0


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


def _raw_grenades():
    """Saída sintética do parse_grenades: uma smoke que voa 10 ticks e fica parada; o mesmo id de
    entidade reaparece depois como flash (reuso de id); e a granada na mão (sem posição)."""
    rows = []
    for t in range(100, 160):                         # smoke de "a": voa até o tick 110, depois fica parada
        x = 100.0 + 10 * min(t, 110) - 1000
        rows.append(("CSmokeGrenadeProjectile", 7, x, 0.0, 50.0, t, 11, "A"))
    for t in range(400, 420):                         # mesmo id 7, outro lançamento (flash de "b")
        rows.append(("CFlashbangProjectile", 7, 0.0, 5.0 * (t - 400), 80.0, t, 22, "B"))
    rows.append(("CSmokeGrenade", 3, np.nan, np.nan, np.nan, 100, 11, "A"))
    return pd.DataFrame(rows, columns=["grenade_type", "grenade_entity_id", "x", "y", "z", "tick", "steamid", "name"])


def _grenade_events():
    ev = lambda rows: pd.DataFrame(rows, columns=["tick", "entityid", "x", "y", "z", "user_steamid", "user_name"])
    return {
        "smokegrenade_detonate": ev([(115, 7, 100.0, 0.0, 50.0, "11", "A"), (500, 9, 0.0, 0.0, 0.0, "11", "A")]),
        "smokegrenade_expired": ev([(115 + 1411, 7, 100.0, 0.0, 50.0, "11", "A"),
                                    (99999, 9, 0.0, 0.0, 0.0, "11", "A")]),    # id 9 reutilizado bem depois
        "inferno_startburn": ev([(200, 30, 1.0, 2.0, 3.0, "22", "B")]),
        "inferno_expire": ev([(649, 30, 1.0, 2.0, 3.0, "22", "B")]),
        "flashbang_detonate": ev([(419, 7, 0.0, 95.0, 80.0, "22", "B")]),
        "round_start": pd.DataFrame({"tick": [0, 900]}),
    }


def test_build_grenades_separa_lancamentos_e_corta_trajetoria():
    from cs2coach.parsing import build_grenades
    ticks = pd.DataFrame({"tick": [100, 400], "player": ["11", "22"], "team": [2, 3]})
    g, paths, fx = build_grenades(_raw_grenades(), _grenade_events(), ticks)
    assert list(g["type"]) == ["smoke", "flash"]                # id 7 reutilizado = 2 lançamentos
    smoke = g.iloc[0]
    assert (smoke.start, smoke.end, smoke.player, smoke.team) == (100, 110, "11", 2)   # cortada ao parar
    assert paths[paths["id"] == smoke.id]["tick"].max() == 110
    assert g.iloc[1].team == 3 and g.iloc[1].end == 419
    s = fx[fx["type"] == "smoke"].reset_index(drop=True)
    assert s.loc[0, "end"] == 115 + 1411
    assert s.loc[1, "end"] == 900                               # sem expired válido: some no reinício do round
    f = fx[fx["type"] == "fire"].iloc[0]
    assert (f.start, f.end, f.player) == (200, 649, "22")
    fl = fx[fx["type"] == "flash"].iloc[0]
    assert fl.start == fl.end == 419


def test_build_grenades_demo_sem_granadas():
    from cs2coach.parsing import build_grenades
    g, paths, fx = build_grenades(pd.DataFrame(), {})
    assert g.empty and paths.empty and fx.empty


def test_playback_granadas_no_meta():
    from cs2coach.parsing import build_grenades
    m = make_match()
    t = m.ticks
    m.ticks = t.assign(health=100, duck=0.0, weapon=pd.Categorical(["AK-47"] * len(t)))
    m.rounds = pd.DataFrame([{"round": 1, "start": 100, "end": 590, "winner": 2}])
    raw = _raw_grenades().assign(steamid=lambda d: d["steamid"].map({11: "a", 22: "b"}))
    m.grenades, m.grenade_paths, m.effects = build_grenades(raw, _grenade_events(), m.ticks)
    meta, _ = build_playback(m, enrich_shots(m), analyze(m))
    sm, fl = meta["grenades"]
    pk = [p["key"] for p in meta["players"]]
    assert sm["type"] == "smoke" and sm["p"] == pk.index("a") and sm["team"] == 2
    assert (sm["t0"], sm["t1"]) == (100, 110)
    pts = np.array(sm["path"]).reshape(-1, 3)
    assert len(pts) == (110 - 100) // meta["step"] + 1        # um ponto a cada STEP ticks
    assert pts[0].tolist() == [100 * 10 + 100 - 1000, 0, 50] and pts[-1, 0] == 100 + 1100 - 1000
    fpts = np.array(fl["path"]).reshape(-1, 3)
    assert fl["t1"] == 419 and fpts[-1].tolist() == [0, 95, 80]   # o último ponto é o do estouro (tick ímpar)
    types = sorted({e["type"] for e in meta["effects"]})
    assert types == ["fire", "flash", "smoke"]
    assert all(set(e) == {"type", "t0", "t1", "x", "y", "z", "p"} for e in meta["effects"])


def test_ensure_map_do_comeco_ao_fim(tmp_path, monkeypatch):
    """ensure_map sem CS2: troca a busca do jogo, o download e a exportação por um glb sintético."""
    import cs2coach.mapgeo as mg
    v, i = _grade(5, 16)
    monkeypatch.setattr(mg, "find_cs2_csgo_dir", lambda *_: tmp_path)
    monkeypatch.setattr(mg, "ensure_vrf", lambda *a, **k: tmp_path / "vrf.exe")
    monkeypatch.setattr(mg, "export_glb", lambda exe, csgo, name, out, log: _write_glb(out, v, i) or out)
    msgs = []
    out = mg.ensure_map("de_teste", tmp_path / "maps", tmp_path / "tools", log=msgs.append)
    h, *_ = read_cs2map(out)
    assert out.exists() and h["triangles"] == 50 and msgs and "Mapa pronto" in msgs[-1]


def test_pick_opponent_vitima_ou_mais_perto_da_mira():
    from cs2coach.playback import pick_opponent
    me = {"X": 0.0, "Y": 0.0, "Z": 0.0, "pitch": 0.0, "yaw": 0.0}          # olhando para +X
    frente = {"player": "f", "X": 1000.0, "Y": 50.0, "Z": 0.0}             # ~3° da mira
    lado = {"player": "l", "X": 0.0, "Y": 300.0, "Z": 0.0}                 # 90°: mais perto, mas fora da mira
    assert pick_opponent(me, [lado, frente]) == "f"
    assert pick_opponent(me, [lado]) is None                               # ninguém até 45°
    assert pick_opponent(me, [lado, frente], victim="l") == "l"            # acertou alguém: é ele
    # pitch positivo = olhando para baixo: inimigo embaixo ganha de um em cima
    baixo = {"player": "b", "X": 500.0, "Y": 0.0, "Z": -300.0}
    cima = {"player": "c", "X": 500.0, "Y": 0.0, "Z": 300.0}
    assert pick_opponent({**me, "pitch": 30.0}, [cima, baixo]) == "b"


def test_playback_erro_tem_adversario():
    m = make_match()
    t = m.ticks
    m.ticks = t.assign(health=100, duck=0.0, weapon=pd.Categorical(["AK-47"] * len(t)))
    meta, _ = build_playback(m, enrich_shots(m), analyze(m))
    keys = [p["key"] for p in meta["players"]]
    assert meta["mistakes"][0]["opp"] == keys.index("b")                   # o tiro acertou "b"


def test_build_bombs_e_meta():
    from cs2coach.parsing import build_bombs
    ev = {
        "bomb_planted": pd.DataFrame({"tick": [500, 100], "user_steamid": ["7656", "7657"], "user_name": ["a", "b"], "site": [184, 185]}),
        "bomb_defused": pd.DataFrame({"tick": [560], "user_steamid": ["7658"], "user_name": ["c"], "site": [184]}),
        "bomb_exploded": pd.DataFrame(columns=["tick", "user_steamid", "user_name"]),
    }
    b = build_bombs(ev)
    assert list(b["tick"]) == [100, 500, 560]                       # em ordem de tempo
    assert list(b["type"]) == ["planted", "planted", "defused"]
    assert b.iloc[2]["player"] == "7658"
    assert build_bombs({}).empty
    m = make_match()
    t = m.ticks
    m.ticks = t.assign(health=100, duck=0.0, weapon=pd.Categorical(["AK-47"] * len(t)))
    m.bombs = pd.DataFrame([{"tick": 200, "type": "planted", "player": "a"}])
    meta, _ = build_playback(m, enrich_shots(m), analyze(m))
    keys = [p["key"] for p in meta["players"]]
    assert meta["bombs"] == [{"t": 200, "type": "planted", "p": keys.index("a")}]


def test_duelos_no_meta():
    """CS-51: duelos por índice de jogador; quem viu primeiro/venceu = −1 quando não há; tiro ausente = None."""
    import numpy as np
    from cs2coach.playback import duel_events
    duels = pd.DataFrame({"round": [3, 4], "start": [100, 900], "end": [180, 950], "a": ["p1", "p1"], "b": ["p2", "p3"],
                          "first_seen_by": ["p2", ""], "winner": ["p1", ""], "a_first_shot_tick": [120.0, np.nan],
                          "b_first_shot_tick": [np.nan, np.nan], "distance": [812.0, 2400.0]})
    idx = {"p1": 0, "p2": 1, "p3": 2}
    ev = duel_events(duels, lambda k: idx.get(k, -1))
    base = {k: ev[0][k] for k in ("round", "t0", "t1", "a", "b", "first", "winner", "a_shot", "b_shot", "dist")}
    assert base == {"round": 3, "t0": 100, "t1": 180, "a": 0, "b": 1, "first": 1, "winner": 0, "a_shot": 120,
                    "b_shot": None, "dist": 812}
    assert (ev[1]["first"], ev[1]["winner"], ev[1]["a_shot"]) == (-1, -1, None)
    assert ev[0]["a_saw"] is None and ev[0]["a_react"] is None          # tabela sem as colunas da CS-45


def test_duelos_cs45_e_erro_no_duelo():
    import numpy as np
    from cs2coach.playback import duel_events, mistake_duel
    duels = pd.DataFrame({"round": [1, 1], "start": [100, 110], "end": [200, 220], "a": ["p1", "p1"], "b": ["p2", "p3"],
                          "first_seen_by": ["p2", "p1"], "winner": ["", ""], "a_first_shot_tick": [130.0, np.nan],
                          "b_first_shot_tick": [np.nan, np.nan], "distance": [800.0, 900.0],
                          "a_saw_tick": [108.0, 110.0], "b_saw_tick": [100.0, np.nan], "a_reaction_ms": [344.0, np.nan],
                          "b_reaction_ms": [np.nan, np.nan], "a_exposed_ms": [469.0, np.nan], "b_exposed_ms": [np.nan, np.nan],
                          "a_aim_yaw_deg": [12.5, 3.0], "a_aim_pitch_deg": [-2.0, 1.0], "b_aim_yaw_deg": [1.5, np.nan],
                          "b_aim_pitch_deg": [0.4, np.nan]})
    idx = {"p1": 0, "p2": 1, "p3": 2}
    ev = duel_events(duels, lambda k: idx.get(k, -1))
    assert (ev[0]["a_saw"], ev[0]["b_saw"], ev[0]["a_react"], ev[0]["a_exp"]) == (108, 100, 344, 469)
    assert (ev[0]["a_yaw"], ev[0]["a_pitch"], ev[1]["b_saw"]) == (12.5, -2.0, None)
    # tiro de p1 no tick 150 cai nos dois duelos: vale o contra o adversário do erro, senão o mais recente
    assert mistake_duel(ev, 0, 150, opp=1) == 0 and mistake_duel(ev, 0, 150, opp=-1) == 1
    assert mistake_duel(ev, 0, 50, opp=1) is None and mistake_duel(ev, 2, 150, opp=0) == 1


def test_prepare_sem_mapa_nao_tem_duelos():
    from cs2coach.viewer import prepare
    from tests.test_replay import make_match
    m = make_match()
    m.ticks = m.ticks.assign(health=100, duck=0.0, weapon=pd.Categorical(["AK-47"] * len(m.ticks)))
    meta = json.loads(prepare(m, None, None)["/api/meta.json"])
    assert meta["duels"] is None and meta["duel_summary"]["match"] is None


def test_erros_de_todos_os_jogadores():
    """CS-54: com o analisado = B, o tiro de A também vira erro no meta (o painel segue o jogador da câmera)."""
    from tests.test_replay import make_match
    m = make_match()
    m.ticks = m.ticks.assign(health=100, duck=0.0, weapon=pd.Categorical(["AK-47"] * len(m.ticks)))
    report = analyze(m, player_filter="B")
    meta, _ = build_playback(m, enrich_shots(m), report)
    names = [p["name"] for p in meta["players"]]
    assert [names[i] for i in meta["focus"]] == ["B"]
    assert [names[x["p"]] for x in meta["mistakes"]] == ["A"]
