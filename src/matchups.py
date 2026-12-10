"""This round: the next fixtures, how each defense does against each position, and the
players with the best and worst matchups.

The matchup figure is the same one the dashboard uses for "Weakest vs": points the
defense allowed to the position over its last 3, 5 and 10 games, compared with the
league average for that window, averaged over the three windows (+20% = allows 20%
more than an average team).
"""
import json
from urllib.request import Request, urlopen

import pandas as pd

from src.dvp import POS_LABEL, WINDOWS
from src.load import POSITIONS

API = "https://api-live.euroleague.net/v2/competitions/E/seasons/{code}/games?roundNumber={rnd}"
FORM_WEIGHT = 0.6           # player's points: 60% last 5 games, 40% season average


# ---------------------------------------------------------------- fixtures

def _first(row: dict, keys: list[str]):
    for k in keys:
        if row.get(k) not in (None, ""):
            return row[k]
    return None


def fetch_round(season: str, rnd: int) -> pd.DataFrame:
    """Games of one regular-season round from the EuroLeague API (2026-27 -> E2026)."""
    url = API.format(code=f"E{season[:4]}", rnd=rnd)
    with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=30) as r:
        data = json.load(r).get("data", [])
    rows = []
    for g in pd.json_normalize(data).to_dict("records"):
        home = _first(g, ["local.club.code", "home.club.code", "homeCode", "local.code", "home.code"])
        away = _first(g, ["road.club.code", "away.club.code", "awayCode", "road.code", "away.code"])
        if not home or not away:
            raise RuntimeError("Unknown API format: " + ", ".join(g))
        played = g.get("played")
        played = played if isinstance(played, bool) else str(played).lower() == "true"
        rows.append({"round": rnd, "home": home, "away": away, "played": played,
                     "date": _first(g, ["utcDate", "date", "localDate"])})
    return pd.DataFrame(rows, columns=["round", "home", "away", "played", "date"])


def next_round(season: str, last_complete: int) -> pd.DataFrame:
    """The first round after the last complete one that still has games to play."""
    for rnd in range(last_complete + 1, last_complete + 4):
        fx = fetch_round(season, rnd)
        left = fx[~fx["played"]]
        if len(left):
            return left.drop(columns="played").reset_index(drop=True)
    return pd.DataFrame(columns=["round", "home", "away", "date"])


# ---------------------------------------------------------------- matchups

def matchup_index(recent: pd.DataFrame) -> pd.DataFrame:
    """One row per defense x position: % above (+) or below (-) the league average."""
    rows = []
    for p in POSITIONS:
        cols = [f"{POS_LABEL[p]}_last{n}" for n in WINDOWS]
        pct = (recent[cols] / recent[cols].mean()).mean(axis=1).sub(1).mul(100)
        rows.append(pd.DataFrame({"defense": recent["defense"], "position": p, "pct": pct}))
    return pd.concat(rows, ignore_index=True)


def pretty(name: str) -> str:
    """'BUTLER, JARED' -> 'Jared Butler'."""
    last, _, first = str(name).partition(",")
    return f"{first.strip()} {last.strip()}".strip().title()


def player_form(games: pd.DataFrame) -> pd.DataFrame:
    """Recent and season scoring of every player, for players still in the rotation."""
    g = games[games["position"].isin(POSITIONS)].sort_values("game_code")
    team_games = g[["team", "game_code"]].drop_duplicates()
    last3 = team_games.groupby("team").tail(3)
    played = g[g["minutes"] > 0]
    recent = played.merge(last3, on=["team", "game_code"])["player_id"].unique()

    out = []
    for (pid, team), p in played.groupby(["player_id", "team"]):
        l5 = p.tail(5)
        out.append({"player_id": pid, "player": pretty(p["player"].iloc[-1]), "team": team,
                    "position": p["position"].iloc[-1], "games": len(p),
                    "min_l5": l5["minutes"].mean(), "pts_l5": l5["pts"].mean(),
                    "pts_season": p["pts"].mean(), "in_rotation": pid in recent})
    out = pd.DataFrame(out)
    # a player traded mid-season: keep his current club only
    out = out.sort_values("games").drop_duplicates("player_id", keep="last")
    return out[out["in_rotation"]].drop(columns="in_rotation").round(2).reset_index(drop=True)


def player_matchups(players: pd.DataFrame, fixtures: pd.DataFrame, index: pd.DataFrame,
                    weight: float = 0.5) -> pd.DataFrame:
    """Players whose team plays this round, with the opponent's figure for their position.

    projected = (60% last 5 + 40% season points) x (1 + weight x opponent %)
    weight = how much of the defense's recent form to trust (0 = ignore it, 1 = all of it).
    """
    sides = pd.concat([
        fixtures.assign(team=fixtures["home"], opponent=fixtures["away"], home=True),
        fixtures.assign(team=fixtures["away"], opponent=fixtures["home"], home=False),
    ])[["team", "opponent", "home"]]
    m = (players.merge(sides, on="team")
                .merge(index.rename(columns={"defense": "opponent", "pct": "opp_pct"}),
                       on=["opponent", "position"], how="left"))
    m["opp_pct"] = m["opp_pct"].fillna(0.0)
    base = FORM_WEIGHT * m["pts_l5"] + (1 - FORM_WEIGHT) * m["pts_season"]
    m["base_pts"] = base
    m["projected"] = base * (1 + weight * m["opp_pct"] / 100)
    m["gain"] = m["projected"] - base
    return m.sort_values("gain", ascending=False).reset_index(drop=True)