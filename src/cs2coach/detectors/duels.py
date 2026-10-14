"""Tabela de duelos (CS-19).

Um duelo é um par de inimigos (a, b) que passam a se ver: começa quando há linha de visão entre os dois e termina
na morte de um deles, quando a visão some por mais de `duel_gap_ticks` ou no fim do pós-round
(`duel_post_round_ticks` depois do `round_end`: os exit frags contam).

- **Visão:** a cada `duel_step_ticks`, um raio olho↔olho entre cada par de inimigos vivos a até `duel_max_dist`
  (`visibility.py`), sem smoke no caminho. O raio é simétrico: "a cabeça de um aparece para o outro". O início do
  duelo é refinado de `DUEL_REFINE` em `DUEL_REFINE` ticks dentro do passo anterior.
- **Quando cada um viu o outro (CS-45):** `a_saw_tick`/`b_saw_tick` = primeiro tick, do início do duelo até
  `SAW_LOOK` ticks depois (começando `SAW_BEFORE` antes: a cabeça/peito pode aparecer antes do olho), com o outro dentro da tela (até `duel_fov_deg`/2 da mira na horizontal) **e** com linha de
  visão do olho até a cabeça ou o peito dele, sem smoke. Daí: tempo de reação (`*_reaction_ms` = 1º tiro − viu),
  tempo exposto (`*_exposed_ms` = 1º tiro − o outro viu; negativo = atirou antes de ser visto) e o erro da mira até a
  cabeça do outro no tick em que viu (`*_aim_yaw_deg` lateral, `*_aim_pitch_deg` altura: positivo = mira abaixo).
- **Quem viu primeiro:** o menor `*_saw_tick` (empate: a mira mais perto). Sem nenhum dos dois: quem tinha o outro no
  campo de visão no início (`a_angle`, `b_angle` = graus entre a mira e o outro no início).
- **Vencedor:** quem matou o outro durante o duelo (ou até `duel_gap_ticks` depois do último tick visível).
  Morte por outro jogador/granada = duelo sem vencedor.

Função pura sobre DataFrames + o objeto `Visibility` (a malha do mapa); sem I/O.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import DEFAULT_CONFIG, AnalysisConfig
from ..visibility import eye, through_smoke

DUEL_REFINE = 2   # ticks: passo do refinamento do início
SAW_LOOK = 320    # ticks (5 s): até quando, depois do início, procurar o momento em que cada um viu o outro
SAW_BEFORE = 24   # ticks: a visão da cabeça/peito pode abrir antes da linha olho↔olho que marca o início
SAW_ROUNDS = 40   # candidatos testados por lado (em lotes: a maioria resolve no 1º)
COLUMNS = ["round", "start", "end", "a", "b", "first_seen_by", "winner", "a_first_shot_tick", "b_first_shot_tick",
           "distance", "a_angle", "b_angle", "a_saw_tick", "b_saw_tick", "a_reaction_ms", "b_reaction_ms",
           "a_exposed_ms", "b_exposed_ms", "a_aim_yaw_deg", "a_aim_pitch_deg", "b_aim_yaw_deg", "b_aim_pitch_deg"]


def _aim(pitch, yaw) -> np.ndarray:
    p, y = np.radians(np.asarray(pitch, float)), np.radians(np.asarray(yaw, float))
    return np.stack([np.cos(p) * np.cos(y), np.cos(p) * np.sin(y), -np.sin(p)], axis=-1)


def _angle(aim, frm, to) -> np.ndarray:
    """Graus entre a mira e a direção frm→to."""
    d = to - frm
    cos = np.einsum("ij,ij->i", aim, d) / np.maximum(np.linalg.norm(d, axis=1), 1e-6)
    return np.degrees(np.arccos(np.clip(cos, -1, 1)))


def _pairs(ticks: pd.DataFrame, sample: np.ndarray, max_dist: float) -> pd.DataFrame:
    """Pares (a < b) de inimigos vivos nos ticks `sample`, com olhos, ângulos da mira e distância."""
    t = ticks[ticks["alive"] & ticks["tick"].isin(sample) & ticks["team"].isin([2, 3])]
    cols = ["tick", "player", "team", "X", "Y", "Z", "pitch", "yaw", "duck"]
    p = t[cols].merge(t[cols], on="tick", suffixes=("_a", "_b"))
    p = p[(p["team_a"] != p["team_b"]) & (p["player_a"] < p["player_b"])].reset_index(drop=True)
    ea = eye(p["X_a"], p["Y_a"], p["Z_a"], p["duck_a"].fillna(0))
    eb = eye(p["X_b"], p["Y_b"], p["Z_b"], p["duck_b"].fillna(0))
    dist = np.linalg.norm(ea - eb, axis=1)
    keep = dist <= max_dist
    p = p[keep].reset_index(drop=True)
    ea, eb = ea[keep], eb[keep]
    p["dist"] = dist[keep]
    p["ang_a"] = _angle(_aim(p["pitch_a"], p["yaw_a"]), ea, eb)
    p["ang_b"] = _angle(_aim(p["pitch_b"], p["yaw_b"]), eb, ea)
    p.attrs["eyes"] = (ea, eb)
    return p


def _see(p: pd.DataFrame, vis, smokes) -> np.ndarray:
    if not len(p):
        return np.zeros(0, bool)
    ea, eb = p.attrs["eyes"]
    ok = vis.visible(ea, eb)
    if smokes is not None and len(smokes) and ok.any():
        i = np.flatnonzero(ok)
        ok[i] &= ~through_smoke(ea[i], eb[i], p["tick"].values[i], smokes)
    return ok


def build_duels(ticks: pd.DataFrame, shots: pd.DataFrame, deaths: pd.DataFrame, rounds: pd.DataFrame | None,
                vis, smokes: pd.DataFrame | None = None, cfg: AnalysisConfig = DEFAULT_CONFIG,
                hurts: pd.DataFrame | None = None) -> pd.DataFrame:
    """Uma linha por duelo; colunas em `COLUMNS` (`a`/`b`/`first_seen_by`/`winner` = chave do jogador ou "").
    Os ticks de dano (`hurts`) e de morte entram na amostragem: um peek mais curto que o passo, que termina em
    dano/abate, também vira duelo."""
    step, gap = cfg.duel_step_ticks, cfg.duel_gap_ticks
    tk = ticks
    limit = None
    if rounds is not None and len(rounds):
        # do fim do freeze até `duel_post_round_ticks` depois do round_end: o pós-round (exit frag) também tem duelo
        r = rounds.sort_values("start")
        nxt = np.r_[r["start"].values[1:] - 1, np.iinfo(np.int64).max]
        limit = pd.Series(np.minimum(r["end"].values + cfg.duel_post_round_ticks, nxt), index=r["round"].values)
        idx = np.searchsorted(r["start"].values, tk["tick"].values, side="right") - 1
        inside = (idx >= 0) & (tk["tick"].values <= limit.values[np.clip(idx, 0, None)])
        tk = tk[inside].assign(round=r["round"].values[idx[inside]])
    elif "round" not in tk:
        tk = tk.assign(round=0)
    # no tick do abate a vítima já aparece morta: o tick anterior é o último em que os dois estão vivos
    events = [deaths["tick"].values - 1] + ([hurts["tick"].values - 1] if hurts is not None and len(hurts) else [])
    sample = np.unique(np.concatenate([tk["tick"].values[tk["tick"].values % step == 0], *events]))
    p = _pairs(tk, sample, cfg.duel_max_dist)
    p = p[_see(p, vis, smokes)]
    if not len(p):
        return pd.DataFrame(columns=COLUMNS)

    # amostras visíveis seguidas do mesmo par (buracos de até `gap`) = um duelo
    p = p.sort_values(["player_a", "player_b", "tick"]).reset_index(drop=True)
    new = ((p["player_a"] != p["player_a"].shift()) | (p["player_b"] != p["player_b"].shift())
           | (p["tick"].diff() > gap))
    p["duel"] = new.cumsum() - 1
    g = p.groupby("duel")
    d = g.agg(a=("player_a", "first"), b=("player_b", "first"), start=("tick", "min"), last=("tick", "max")).reset_index()

    # início refinado: os ticks do passo anterior, de DUEL_REFINE em DUEL_REFINE
    cand = np.concatenate([d["start"].values - k for k in range(DUEL_REFINE, step, DUEL_REFINE)])
    who = pd.DataFrame({"duel": np.tile(d["duel"].values, (step - 1) // DUEL_REFINE), "tick": cand})
    who = who.merge(d[["duel", "a", "b"]], on="duel")
    fine = _pairs(tk[tk["tick"].isin(np.unique(cand))], np.unique(cand), cfg.duel_max_dist)
    fine = fine.merge(who, left_on=["tick", "player_a", "player_b"], right_on=["tick", "a", "b"])
    if len(fine):
        ea, eb = eye(fine["X_a"], fine["Y_a"], fine["Z_a"], fine["duck_a"].fillna(0)), \
            eye(fine["X_b"], fine["Y_b"], fine["Z_b"], fine["duck_b"].fillna(0))
        fine.attrs["eyes"] = (ea, eb)
        fine = fine[_see(fine, vis, smokes)]
        # só conta se for contíguo ao início (visível de lá até o passo seguinte)
        fine = fine.sort_values(["duel", "tick"], ascending=[True, False])
        first = {}
        for duel, t_ in zip(fine["duel"].values, fine["tick"].values):
            s = first.get(duel, d.at[duel, "start"])
            if s - t_ == DUEL_REFINE:
                first[duel] = t_
        d["start"] = [first.get(i, s) for i, s in zip(d["duel"], d["start"])]

    # estado no início (ângulos/distância) e quem pôs o outro no campo de visão primeiro
    st = _pairs(tk[tk["tick"].isin(d["start"].unique())], d["start"].unique(), np.inf)
    st = d[["duel", "a", "b", "start"]].merge(st, left_on=["start", "a", "b"], right_on=["tick", "player_a", "player_b"],
                                             how="left").set_index("duel")
    half = cfg.duel_fov_deg / 2
    by_duel = dict(tuple(p.groupby("duel")))
    seen = []
    for duel, row in st.iterrows():
        a_in, b_in = row["ang_a"] <= half, row["ang_b"] <= half
        if a_in and b_in:
            seen.append(row["a"] if row["ang_a"] <= row["ang_b"] else row["b"])
        elif a_in or b_in:
            seen.append(row["a"] if a_in else row["b"])
        else:                                   # nenhum olhava: o primeiro a virar a mira durante o duelo
            s = by_duel[duel]
            ia, ib = s.index[s["ang_a"] <= half], s.index[s["ang_b"] <= half]
            ta = s.at[ia[0], "tick"] if len(ia) else np.inf
            tb = s.at[ib[0], "tick"] if len(ib) else np.inf
            seen.append("" if ta == tb == np.inf else (row["a"] if ta <= tb else row["b"]))
    d["first_seen_by"] = seen
    d["distance"] = st["dist"].round().values
    d["a_angle"], d["b_angle"] = st["ang_a"].round(1).values, st["ang_b"].round(1).values

    # fim: morte de um dos dois (até `gap` depois da última visão), senão a última visão; vencedor = quem matou o outro
    d["end"], d["winner"] = d["last"], ""
    if len(deaths):
        de = deaths.sort_values("tick")
        for i, row in d.iterrows():
            m = de[de["victim"].isin([row["a"], row["b"]]) & (de["tick"] >= row["start"])
                   & (de["tick"] <= row["last"] + gap)]
            if len(m):
                k = m.iloc[0]
                d.at[i, "end"] = int(k["tick"])
                other = row["b"] if k["victim"] == row["a"] else row["a"]
                d.at[i, "winner"] = other if k["attacker"] == other else ""
    if limit is not None:
        d["round"] = tk.drop_duplicates("tick").set_index("tick").loc[d["start"], "round"].values
        d["end"] = np.minimum(d["end"].values, limit.loc[d["round"]].values)
    else:
        d["round"] = 0

    # primeiro tiro de cada um dentro do duelo
    for side in ("a", "b"):
        col = []
        for row in d.itertuples(index=False):
            s = shots["tick"][(shots["player"] == getattr(row, side)) & (shots["tick"] >= row.start - DUEL_REFINE)
                              & (shots["tick"] <= row.end)]
            col.append(float(s.min()) if len(s) else np.nan)
        d[f"{side}_first_shot_tick"] = col
    d["start"], d["end"] = d["start"].astype(int), d["end"].astype(int)
    _saw(d, tk, vis, smokes, cfg)
    return d[COLUMNS].sort_values("start").reset_index(drop=True)


def _dense(tk: pd.DataFrame):
    """Por jogador, arrays densos por tick (X, Y, Z, pitch, yaw, duck, vivo) a partir do 1º tick da tabela."""
    t0, t1 = int(tk["tick"].min()), int(tk["tick"].max())
    out = {}
    for p, g in tk.groupby("player"):
        idx = g["tick"].to_numpy() - t0
        arr = np.full((t1 - t0 + 1, 7), np.nan)
        cols = [g["X"], g["Y"], g["Z"], g["pitch"], g["yaw"], g["duck"].fillna(0), g["alive"].astype(float)]
        for k, c in enumerate(cols):
            arr[idx, k] = c.to_numpy(dtype=float)
        out[p] = arr
    return t0, out


def _wrap(deg):
    return (np.asarray(deg) + 180) % 360 - 180


def _saw(d: pd.DataFrame, tk: pd.DataFrame, vis, smokes, cfg) -> None:
    """Colunas `*_saw_tick`, `*_reaction_ms`, `*_exposed_ms`, `*_aim_*_deg` (CS-45), e `first_seen_by` por elas."""
    from ..config import MS_PER_TICK
    from ..visibility import chest, eye
    for c in COLUMNS[12:]:
        d[c] = np.nan
    if not len(d):
        return
    t0, dense = _dense(tk)
    half = cfg.duel_fov_deg / 2

    def at(p, t):
        a = dense[p]
        return a[np.clip(t - t0, 0, len(a) - 1)]

    # candidatos: (lado, tick) do início até SAW_LOOK depois (sem passar do fim), com o outro dentro da tela
    rows = []
    for i, r in enumerate(d.itertuples(index=False)):
        ts = np.arange(r.start - SAW_BEFORE, min(r.end, r.start + SAW_LOOK) + 1)
        for side, me, other in (("a", r.a, r.b), ("b", r.b, r.a)):
            if me not in dense or other not in dense:
                continue
            m, o = at(me, ts), at(other, ts)
            dx, dy = o[:, 0] - m[:, 0], o[:, 1] - m[:, 1]
            yaw_err = np.abs(_wrap(m[:, 4] - np.degrees(np.arctan2(dy, dx))))
            ok = (yaw_err <= half) & (m[:, 6] > 0) & (o[:, 6] > 0)
            if ok.any():
                rows.append((i, side, me, other, ts[ok][:SAW_ROUNDS]))
    saw = {}
    pending = rows
    for k in range(SAW_ROUNDS):
        batch = [(i, side, me, other, ts[k]) for i, side, me, other, ts in pending if k < len(ts) and (i, side) not in saw]
        if not batch:
            break
        tt = np.array([b[4] for b in batch])
        m = np.array([at(b[2], b[4]) for b in batch])
        o = np.array([at(b[3], b[4]) for b in batch])
        e = eye(m[:, 0], m[:, 1], m[:, 2], m[:, 5])
        h, c = eye(o[:, 0], o[:, 1], o[:, 2], o[:, 5]), chest(o[:, 0], o[:, 1], o[:, 2], o[:, 5])
        vis_h, vis_c = vis.visible(e, h), vis.visible(e, c)
        ok = vis_h | vis_c
        if smokes is not None and len(smokes) and ok.any():
            j = np.flatnonzero(ok)
            ok[j] &= ~through_smoke(e[j], h[j], tt[j], smokes)
        for b, good, mm, ee, hh in zip(batch, ok, m, e, h):
            if good:
                dx, dy, dz = hh - ee
                yaw_need = np.degrees(np.arctan2(dy, dx))
                pitch_need = -np.degrees(np.arctan2(dz, np.hypot(dx, dy)))     # pitch do CS: positivo = para baixo
                saw[(b[0], b[1])] = (b[4], abs(float(_wrap(mm[4] - yaw_need))), float(mm[3] - pitch_need))
    ms = MS_PER_TICK
    for (i, side), (t, yaw_err, pitch_err) in saw.items():
        d.iat[i, d.columns.get_loc(f"{side}_saw_tick")] = t
        d.iat[i, d.columns.get_loc(f"{side}_aim_yaw_deg")] = round(yaw_err, 1)
        d.iat[i, d.columns.get_loc(f"{side}_aim_pitch_deg")] = round(pitch_err, 1)
    for side, other in (("a", "b"), ("b", "a")):
        d[f"{side}_reaction_ms"] = ((d[f"{side}_first_shot_tick"] - d[f"{side}_saw_tick"]) * ms).round()
        d[f"{side}_exposed_ms"] = ((d[f"{side}_first_shot_tick"] - d[f"{other}_saw_tick"]) * ms).round()
    # quem viu primeiro: o menor *_saw_tick (empate: a mira mais perto); sem nenhum, fica o critério do início
    sa, sb = d["a_saw_tick"].to_numpy(), d["b_saw_tick"].to_numpy()
    aim = lambda s: np.hypot(d[f"{s}_aim_yaw_deg"].to_numpy(), d[f"{s}_aim_pitch_deg"].to_numpy())
    both = ~np.isnan(sa) & ~np.isnan(sb)
    a_first = (~np.isnan(sa) & np.isnan(sb)) | (both & ((sa < sb) | ((sa == sb) & (aim("a") <= aim("b")))))
    b_first = (np.isnan(sa) & ~np.isnan(sb)) | (both & ~a_first)
    d["first_seen_by"] = np.where(a_first, d["a"], np.where(b_first, d["b"], d["first_seen_by"]))


def duel_stats(duels: pd.DataFrame, player: str | None = None) -> dict:
    """Resumo para o relatório: duelos, vencidos, % vencidos, % em que viu primeiro e % vencidos vendo primeiro."""
    d = duels if player is None else duels[(duels["a"] == player) | (duels["b"] == player)]
    n = len(d)
    pct = lambda a, b: round(100 * a / b, 1) if b else None
    if player is None:
        decided = d[(d["winner"] != "") & (d["first_seen_by"] != "")]
        return {"duels": n, "decided": int((d["winner"] != "").sum()),
                "win_pct_seen_first": pct(int((decided["winner"] == decided["first_seen_by"]).sum()), len(decided))}
    won = int((d["winner"] == player).sum())
    lost = int(((d["winner"] != "") & (d["winner"] != player)).sum())
    first = d[d["first_seen_by"] == player]
    return {"duels": n, "won": won, "lost": lost, "win_pct": pct(won, won + lost),
            "seen_first_pct": pct(len(first), n),
            "win_pct_seen_first": pct(int((first["winner"] == player).sum()),
                                      int((first["winner"] != "").sum()))}
