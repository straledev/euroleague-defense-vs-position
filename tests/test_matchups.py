import pandas as pd

from src.matchups import matchup_index, player_matchups, pretty


def recent():
    cols = {f"{p}_last{n}": v for p, v in (("guard", [50, 30]), ("forward", [30, 30]), ("center", [15, 15]))
            for n in (3, 5, 10)}
    return pd.DataFrame({"defense": ["A", "B"], **cols})


def test_index_is_relative_to_league_average():
    idx = matchup_index(recent()).set_index(["defense", "position"])["pct"]
    assert round(idx[("A", "Guard")]) == 25        # 50 vs league average 40
    assert round(idx[("B", "Guard")]) == -25
    assert idx[("A", "Center")] == 0


def test_projection_uses_opponent_of_the_player():
    players = pd.DataFrame([{"player": "X", "team": "B", "position": "Guard", "min_l5": 30,
                             "pts_l5": 10.0, "pts_season": 10.0}])
    fixtures = pd.DataFrame([{"round": 1, "home": "A", "away": "B", "date": None}])
    m = player_matchups(players, fixtures, matchup_index(recent()), weight=0.5).iloc[0]
    assert m["opponent"] == "A" and not m["home"]
    assert round(m["projected"], 2) == 11.25        # 10 x (1 + 0.5 x 25%)


def test_pretty_name():
    assert pretty("BUTLER, JARED") == "Jared Butler"