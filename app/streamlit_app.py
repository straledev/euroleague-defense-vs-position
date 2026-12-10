"""EuroLeague Defense vs Position: Streamlit dashboard.

Reads the tables that `python -m src.build` writes to output/. On Streamlit
Community Cloud they come from the repository itself, which GitHub Actions
updates every day.
"""
import json
from pathlib import Path

import sys

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
sys.path.insert(0, str(ROOT))
from src.matchups import matchup_index, player_matchups  # noqa: E402
SEASON = "2026-27"
POSITIONS = ["Guard", "Forward", "Center"]
WINDOWS = [3, 5, 10]
LABEL = {"Guard": "Guards", "Forward": "Forwards", "Center": "Centers"}

st.set_page_config(page_title="EuroLeague Defense vs Position", page_icon="🏀", layout="wide")


@st.cache_data(ttl=3600)
def load():
    recent = pd.read_csv(OUT / f"dvp_recent_{SEASON}.csv")
    season = pd.read_csv(OUT / f"dvp_{SEASON}.csv")
    by_game = pd.read_csv(OUT / f"dvp_by_game_{SEASON}.csv")
    meta = json.loads((OUT / "meta.json").read_text(encoding="utf-8"))
    return recent, season, by_game, meta


@st.cache_data(ttl=3600)
def load_round():
    """Next fixtures and players' form; empty tables if the build hasn't made them yet."""
    fx, pl = OUT / f"next_round_{SEASON}.csv", OUT / f"players_{SEASON}.csv"
    fixtures = pd.read_csv(fx) if fx.exists() else pd.DataFrame(columns=["round", "home", "away", "date"])
    players = pd.read_csv(pl) if pl.exists() else pd.DataFrame()
    return fixtures, players


def shade(col: pd.Series) -> list[str]:
    """Red = allows more than the league average for that column, blue = less."""
    mean = col.mean()
    styles = []
    for v in col:
        r = v / mean - 1 if mean else 0
        a = min(abs(r) / 0.35, 1) * 0.55
        rgb = "220, 38, 38" if r > 0 else "37, 99, 235"
        styles.append(f"background-color: rgba({rgb}, {a:.2f})")
    return styles


def shade_pct(col: pd.Series) -> list[str]:
    out = []
    for v in col:
        a = min(abs(v) / 40, 1) * 0.55
        rgb = "220, 38, 38" if v > 0 else "37, 99, 235"
        out.append(f"background-color: rgba({rgb}, {a:.2f})")
    return out


recent, season, by_game, meta = load()
names = meta.get("team_names", {})

# ---------------------------------------------------------------- header
st.title("EuroLeague Defense vs Position")
extra = meta.get("games_after_last_complete_round", 0)
rounds = f"rounds 1–{meta['last_complete_round']}" + (f" + {extra} games of round {meta['last_complete_round'] + 1}" if extra else "")
st.caption(
    f"{SEASON} regular season · {meta['games']} games ({rounds}) · data updated "
    f"{meta.get('data_updated_utc', '?')} UTC · positions from EuroLeague Fantasy"
)

# how far above (+) or below (-) the league average each team is against each position,
# averaged over the three windows: the same rule that picks "Weakest vs"
for p in POSITIONS:
    cols = [f"{p.lower()}_last{n}" for n in WINDOWS]
    recent[f"{p.lower()}_pct"] = (recent[cols] / recent[cols].mean()).mean(axis=1).sub(1).mul(100)

c1, c2, c3 = st.columns(3)
for col, pos in zip((c1, c2, c3), POSITIONS):
    r = recent.sort_values(f"{pos.lower()}_pct", ascending=False).iloc[0]
    col.metric(f"Weakest vs {LABEL[pos].lower()}", r["team_name"],
               f"{r[f'{pos.lower()}_pct']:+.0f}% vs league average", delta_color="inverse")

tab_round, tab_form, tab_team, tab_season, tab_method = st.tabs(
    ["This round", "Recent form", "Team detail", "Season (opponent-adjusted)", "Method"])

# ---------------------------------------------------------------- this round
with tab_round:
    fixtures, players = load_round()
    if fixtures.empty or players.empty:
        st.info("The next round's fixtures aren't available yet. They are fetched with the daily update.")
    else:
        index = matchup_index(recent)
        pct = index.pivot(index="defense", columns="position", values="pct")
        team = lambda c: names.get(c, c)
        rnd = int(fixtures["round"].iloc[0])
        when = pd.to_datetime(fixtures["date"], errors="coerce", utc=True).dropna()
        days = (f" · {when.min():%d.%m.}" + (f"–{when.max():%d.%m.}" if when.max().date() != when.min().date() else "")
                if len(when) else "")
        st.subheader(f"Round {rnd}{days} · {len(fixtures)} games")

        # ---- every team's attack against the opponent's defense, by position
        st.markdown("**Matchups by game.** For each team: how the **opponent's defense** does against "
                    "each position over its last 3/5/10 games. **Red** = the opponent allows that position "
                    "more than an average team (a good spot), **blue** = less.")
        rows = []
        for f in fixtures.itertuples():
            for att, dfn, where in ((f.home, f.away, "home"), (f.away, f.home, "away")):
                r = {"Game": f"{team(f.home)} – {team(f.away)}", "Team": f"{team(att)} ({where})"}
                for p in POSITIONS:
                    r[LABEL[p]] = pct.loc[dfn, p] if dfn in pct.index else float("nan")
                best = max(POSITIONS, key=lambda p: r[LABEL[p]] if pd.notna(r[LABEL[p]]) else -1e9)
                r["Best spot"] = LABEL[best]
                rows.append(r)
        grid = pd.DataFrame(rows)
        pos_cols = [LABEL[p] for p in POSITIONS]
        st.dataframe(grid.style.apply(shade_pct, subset=pos_cols).format({c: "{:+.0f}%" for c in pos_cols}),
                     hide_index=True, width="stretch", height=38 * len(grid) + 40)

        # ---- players
        st.markdown("**Player matchups.** Projected points = the player's usual scoring "
                    "(60% last 5 games, 40% season) adjusted by the opponent's figure for his position.")
        c1, c2, c3, c4 = st.columns([2, 1.2, 1.4, 1.4])
        pos_pick = c1.multiselect("Positions", POSITIONS, default=POSITIONS, format_func=lambda p: LABEL[p])
        min_min = c2.slider("Min. minutes (last 5)", 0, 30, 15)
        weight = c3.slider("Trust in defense form", 0, 100, 50, step=10, format="%d%%",
                           help="0% = ignore the opponent, 100% = use its full % above/below average. "
                                "Recent defensive form is partly noise, so 50% is the default.")
        order = c4.radio("Show", ["Best matchups", "Worst matchups"], horizontal=False)

        pm = player_matchups(players, fixtures, index, weight / 100)
        pm = pm[pm["position"].isin(pos_pick) & (pm["min_l5"] >= min_min)]
        pm = pm.sort_values("gain", ascending=(order == "Worst matchups")).head(25)
        table = pd.DataFrame({
            "Player": pm["player"], "Team": pm["team"].map(team), "Pos": pm["position"].map(LABEL),
            "Opponent": pm["opponent"].map(team) + pm["home"].map({True: " (H)", False: " (A)"}),
            "Min L5": pm["min_l5"], "Pts L5": pm["pts_l5"], "Pts season": pm["pts_season"],
            "Opp vs pos": pm["opp_pct"], "Projected": pm["projected"], "Change": pm["gain"],
        })
        st.dataframe(
            table.style.apply(shade_pct, subset=["Opp vs pos"])
                 .format({"Min L5": "{:.1f}", "Pts L5": "{:.1f}", "Pts season": "{:.1f}",
                          "Opp vs pos": "{:+.0f}%", "Projected": "{:.1f}", "Change": "{:+.1f}"}),
            hide_index=True, width="stretch", height=38 * len(table) + 40)
        st.caption("Players who didn't play in any of their team's last 3 games are left out "
                   "(injured, cut or out of the rotation). This is a matchup guide, not a full prediction: "
                   "it doesn't know about injuries, minutes changes or blowouts.")

# ---------------------------------------------------------------- recent form
with tab_form:
    f1, f2 = st.columns([1, 2])
    focus = f1.radio("Show", ["All positions"] + [LABEL[p] for p in POSITIONS], horizontal=True)
    one = next((p for p in POSITIONS if LABEL[p] == focus), None)

    view = recent.copy()

    if one is None:
        st.markdown("Points per game allowed to opposing **guards, forwards and centers** over each team's "
                    "last 3, 5 and 10 games. **Red** = more than the league average for that column, "
                    "**blue** = less. The last column is the position each team is weakest against.")
        first = "Biggest weakness"
        options = [first] + [f"{LABEL[p]} last {n}" for p in POSITIONS for n in WINDOWS]
    else:
        st.markdown(f"Points per game allowed to opposing **{LABEL[one].lower()}** over each team's last 3, 5 "
                    f"and 10 games. The last column says how far above (+) or below (−) the league average "
                    f"the team is against {LABEL[one].lower()}, so the weakest defenses are at the top.")
        first = f"Weakest vs {LABEL[one].lower()}"
        options = [first] + [f"{LABEL[one]} last {n}" for n in WINDOWS]
    sort_by = f2.selectbox("Sort by", options, key=f"sort_{focus}")

    if sort_by == "Biggest weakness":
        view = view.sort_values("weakest_vs_pct", ascending=False)
    elif sort_by.startswith("Weakest vs"):
        view = view.sort_values(f"{one.lower()}_pct", ascending=False)
    else:
        pos_label, _, n = sort_by.rpartition(" last ")
        pos = next(p for p in POSITIONS if LABEL[p] == pos_label)
        view = view.sort_values(f"{pos.lower()}_last{n}", ascending=False)

    shown = POSITIONS if one is None else [one]
    stat_cols = [f"{p.lower()}_last{n}" for p in shown for n in WINDOWS]
    rename = {f"{p.lower()}_last{n}": f"{LABEL[p]} L{n}" for p in POSITIONS for n in WINDOWS}
    rename.update(team_name="Team", games="Games", weakest_vs="Weakest vs", weakest_vs_pct="vs avg %")

    if one is None:
        table = view[["team_name", "games"] + stat_cols + ["weakest_vs", "weakest_vs_pct"]].copy()
        table["weakest_vs"] = table["weakest_vs"].map(LABEL)
        pct_col = "vs avg %"
    else:
        pct_col = f"{LABEL[one]} vs avg %"
        table = view[["team_name", "games"] + stat_cols + [f"{one.lower()}_pct"]].copy()
        rename[f"{one.lower()}_pct"] = pct_col
    table = table.rename(columns=rename)
    styled = (table.style
              .apply(shade, subset=[rename[c] for c in stat_cols])
              .apply(shade_pct, subset=[pct_col])
              .format({rename[c]: "{:.1f}" for c in stat_cols} | {pct_col: "{:+.0f}%"}))
    st.dataframe(styled, hide_index=True, width="stretch", height=740)
    st.caption("Early in the season L10 covers every game played so far.")

# ---------------------------------------------------------------- team detail
with tab_team:
    team = st.selectbox("Team", sorted(recent["team_name"]))
    code = recent.loc[recent["team_name"] == team, "defense"].iloc[0]
    row = recent[recent["defense"] == code].iloc[0]

    m = st.columns(4)
    for i, pos in enumerate(POSITIONS):
        league = recent[f"{pos.lower()}_last5"].mean()
        m[i].metric(f"{LABEL[pos]} allowed, last 5", f"{row[f'{pos.lower()}_last5']:.1f}",
                    f"{row[f'{pos.lower()}_last5'] - league:+.1f} vs league", delta_color="inverse")
    m[3].metric("Weakest vs", LABEL[row["weakest_vs"]], f"{row['weakest_vs_pct']:+.0f}% vs league average",
                delta_color="inverse")

    g = by_game[(by_game["defense"] == code) & (by_game["position"].isin(POSITIONS))]
    games = (g.pivot_table(index=["game_code", "round", "offense"], columns="position",
                           values="pts", aggfunc="sum", fill_value=0)
              .reindex(columns=POSITIONS, fill_value=0).reset_index().sort_values("game_code"))
    # zero-padded round keeps the chart in game order (R01, R02 ... R10)
    games["Game"] = ("R" + games["round"].astype(int).map("{:02d}".format) + " vs "
                     + games["offense"].map(names).fillna(games["offense"]))

    st.markdown(f"**Points allowed by position, game by game**")
    chart = games.set_index("Game")[POSITIONS].rename(columns=LABEL)
    st.bar_chart(chart, stack=False, height=360, color=["#4C78A8", "#F58518", "#54A24B"])

    detail = games[["Game"] + POSITIONS].rename(columns=LABEL).iloc[::-1]
    detail["Total"] = detail[[LABEL[p] for p in POSITIONS]].sum(axis=1)
    st.dataframe(detail, hide_index=True, width="stretch")

# ---------------------------------------------------------------- season
with tab_season:
    st.markdown("Whole season, one row per team and position. **Over expected** compares the points "
                "allowed with what the same players usually score in those minutes, so a team that "
                "faced strong scorers is not marked as a weak defense for that alone. Rank 1 = weakest.")
    pos = st.radio("Position", POSITIONS, format_func=lambda p: LABEL[p], horizontal=True, key="season_pos")
    s = season[season["position"] == pos][[
        "rank", "team_name", "games", "pts_allowed", "pts_index", "pts_per40",
        "pts_over_expected", "pir_allowed", "pir_over_expected", "reb_allowed", "ast_allowed", "fg3m_allowed",
    ]]
    st.dataframe(
        s, hide_index=True, width="stretch", height=740,
        column_config={
            "rank": "Rank", "team_name": "Team", "games": "Games",
            "pts_allowed": st.column_config.NumberColumn("Pts allowed", format="%.1f"),
            "pts_index": st.column_config.NumberColumn("vs league", format="%.2f×"),
            "pts_per40": st.column_config.NumberColumn("Pts / 40 min", format="%.1f"),
            "pts_over_expected": st.column_config.NumberColumn("Pts over expected", format="%+.1f"),
            "pir_allowed": st.column_config.NumberColumn("PIR allowed", format="%.1f"),
            "pir_over_expected": st.column_config.NumberColumn("PIR over expected", format="%+.1f"),
            "reb_allowed": st.column_config.NumberColumn("Reb", format="%.1f"),
            "ast_allowed": st.column_config.NumberColumn("Ast", format="%.1f"),
            "fg3m_allowed": st.column_config.NumberColumn("3PM", format="%.1f"),
        },
    )

# ---------------------------------------------------------------- method
with tab_method:
    st.markdown("""
**Data.** Box scores from [euroleague-fantasy-data](https://github.com/straledev/euroleague-fantasy-data).
Every game there is checked against the official final score before it is published. Positions
(guard, forward, center) are the ones used in the EuroLeague Fantasy game.

**Points allowed.** For each game, the points of all opposing players of one position are added up.
The tables only update when, in every game, the points by position add up exactly to the
opponent's final score.

**Weakest vs.** Guards always score the most, so raw points can't say which position a team
struggles with. Each figure is compared with the league average for the same position and window,
the three windows are averaged, and the position furthest above average is shown.

**Opponent adjustment (season tab).** Each player's expected points are his points per minute in his
*other* games this season, times his minutes in this game, pulled towards the position average when
he has played little.

**This round.** The next round's fixtures come from the EuroLeague API. For every player still in his
team's rotation (minutes in at least one of the team's last 3 games), his usual scoring is 60% his last
5 games and 40% his season average. That is multiplied by 1 + *trust* × the opponent's figure for his
position (the same figure as *Weakest vs*). With the default 50% trust, a defense that allows guards 20%
more than average raises a guard's projection by 10%.

**Caution.** After about 10 games per team, differences of 2–3 points can still be noise.

Code: [euroleague-defense-vs-position](https://github.com/straledev/euroleague-defense-vs-position)
""")