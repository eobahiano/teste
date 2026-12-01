#!/usr/bin/env python3
"""Triagem de possivel wallhack em demos de CS2 (para revisao humana).

Ideia: se um jogador mantem a mira sobre inimigos que NAO estao visiveis
(nao "spotted") com frequencia muito maior que o resto do lobby, ele vira
candidato a revisao manual. Isto e um FILTRO, nao uma prova: sempre
confirme assistindo a demo (pre-aim por som/callout e legitimo).

Limitacoes conhecidas:
  * Sem a geometria do mapa, a visibilidade vem do estado "spotted" do jogo.
  * Som, util (flash/smoke) e informacao de time geram falsos positivos.
  * Nao foi validado com demos reais de campeonato; calibre os limiares.

Uso:
  python wallhack_review.py partida.dem --out relatorio.csv
  python wallhack_review.py --selftest
"""
from __future__ import annotations

import argparse
import sys

import numpy as np
import pandas as pd

EYE_Z, TARGET_Z = 64.0, 40.0  # alturas aproximadas (olho / centro do corpo)


def view_vectors(pitch: np.ndarray, yaw: np.ndarray) -> np.ndarray:
    p, y = np.radians(pitch), np.radians(yaw)
    return np.stack([np.cos(p) * np.cos(y), np.cos(p) * np.sin(y), -np.sin(p)], axis=1)


def hidden_tracking_samples(df: pd.DataFrame, angle_deg: float, min_dist: float) -> pd.DataFrame:
    """Uma linha por (tick, jogador) com flag: mira < angle_deg de inimigo oculto."""
    d = df[df["is_alive"]].copy()
    a = d.rename(columns=lambda c: f"a_{c}" if c != "tick" else c)
    t = d.rename(columns=lambda c: f"t_{c}" if c != "tick" else c)
    pairs = a.merge(t, on="tick")
    pairs = pairs[pairs["a_team_num"] != pairs["t_team_num"]]
    if pairs.empty:
        return pairs.assign(flag=[])

    eye = np.stack([pairs["a_X"], pairs["a_Y"], pairs["a_Z"] + EYE_Z], axis=1)
    tgt = np.stack([pairs["t_X"], pairs["t_Y"], pairs["t_Z"] + TARGET_Z], axis=1)
    delta = tgt - eye
    dist = np.linalg.norm(delta, axis=1)
    cos = np.einsum("ij,ij->i", view_vectors(pairs["a_pitch"].to_numpy(), pairs["a_yaw"].to_numpy()),
                    delta / np.maximum(dist, 1e-6)[:, None])
    ang = np.degrees(np.arccos(np.clip(cos, -1, 1)))

    pairs = pairs.assign(angle=ang, dist=dist)
    pairs["flag"] = (ang < angle_deg) & (dist > min_dist) & (~pairs["t_spotted"].astype(bool))
    per = (pairs.groupby(["tick", "a_steamid", "a_name"], as_index=False)["flag"].any())
    return per.rename(columns={"a_steamid": "steamid", "a_name": "name"})


def episodes(flags: np.ndarray, min_len: int) -> int:
    """Conta sequencias consecutivas de flags com pelo menos min_len amostras."""
    n = run = 0
    for f in flags:
        run = run + 1 if f else 0
        if run == min_len:
            n += 1
    return n


def analyze(df: pd.DataFrame, angle_deg=3.0, min_dist=300.0, min_run=4,
            z_thresh=3.0, min_episodes=3) -> pd.DataFrame:
    per = hidden_tracking_samples(df, angle_deg, min_dist).sort_values(["steamid", "tick"])
    rows = []
    for (sid, name), g in per.groupby(["steamid", "name"]):
        fl = g["flag"].to_numpy()
        rows.append({"steamid": sid, "name": name, "samples": len(fl),
                     "flagged_rate": fl.mean() if len(fl) else 0.0,
                     "episodes": episodes(fl, min_run)})
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    med = out["flagged_rate"].median()
    mad = (out["flagged_rate"] - med).abs().median() * 1.4826
    mad = max(mad, 1e-3)  # evita divisao por ~0 em lobbies muito uniformes
    out["z"] = (out["flagged_rate"] - med) / mad
    out["review"] = (out["z"] >= z_thresh) & (out["episodes"] >= min_episodes)
    return out.sort_values("z", ascending=False).reset_index(drop=True)


def load_demo(path: str, sample: int) -> pd.DataFrame:
    from demoparser2 import DemoParser

    parser = DemoParser(path)
    base = ["X", "Y", "Z", "pitch", "yaw", "team_num", "is_alive", "name", "steamid"]
    spotted_prop = "CCSPlayerPawn.m_entitySpottedState.m_bSpotted"
    try:
        df = parser.parse_ticks(base + [spotted_prop])
        df = df.rename(columns={spotted_prop: "spotted"})
    except Exception as exc:  # propriedade pode variar entre versoes
        sys.exit(f"Nao consegui ler o estado 'spotted' ({exc}). "
                 "Sem ele a heuristica nao e confiavel; ajuste spotted_prop.")
    df = df.to_pandas() if hasattr(df, "to_pandas") else df
    df = df[df["tick"] % sample == 0].dropna(subset=["X", "Y", "Z", "pitch", "yaw"])
    return df


def selftest() -> None:
    rng = np.random.default_rng(0)
    rows = []
    # 5 ct (ids 1-5) vs 5 tr (ids 6-10) parados; jogador 1 acompanha o inimigo oculto 6.
    pos = {i: (i * 100.0, 0.0, 0.0, 2) for i in range(1, 6)}
    pos.update({i: (i * 100.0, 1500.0, 0.0, 3) for i in range(6, 11)})
    for tick in range(0, 400, 8):
        for i, (x, y, z, team) in pos.items():
            if i == 1 and (tick // 8) % 7 != 6:  # suspeito: mira no alvo 6, com pausas
                dx, dy = pos[6][0] - x, pos[6][1] - y
                yaw, pitch = np.degrees(np.arctan2(dy, dx)), 0.0
                pitch = -np.degrees(np.arcsin((TARGET_Z - EYE_Z) / np.hypot(dx, dy)))
            else:  # demais: mira aleatoria
                yaw, pitch = rng.uniform(-180, 180), rng.uniform(-10, 10)
            rows.append(dict(tick=tick, steamid=i, name=f"p{i}", team_num=team, is_alive=True,
                             X=x, Y=y, Z=z, pitch=pitch, yaw=yaw, spotted=False))
    res = analyze(pd.DataFrame(rows))
    top = res.iloc[0]
    assert top["steamid"] == 1 and top["review"], res
    assert not res.iloc[1:]["review"].any(), res
    print("selftest OK\n", res.head(3).to_string(index=False))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demo", nargs="?")
    ap.add_argument("--out", help="CSV de saida")
    ap.add_argument("--sample", type=int, default=8, help="1 amostra a cada N ticks (default 8)")
    ap.add_argument("--angle", type=float, default=3.0, help="tolerancia da mira em graus")
    ap.add_argument("--min-dist", type=float, default=300.0)
    ap.add_argument("--z", type=float, default=3.0)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not args.demo:
        ap.error("informe a demo ou use --selftest")
    res = analyze(load_demo(args.demo, args.sample), args.angle, args.min_dist, z_thresh=args.z)
    print(res.to_string(index=False))
    if args.out:
        res.to_csv(args.out, index=False)


if __name__ == "__main__":
    main()
