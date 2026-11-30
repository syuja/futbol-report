import json
from datetime import date
from pathlib import Path

import main

DATA = Path(__file__).parent / "data"
MATCHES = json.loads((DATA / "matches_sample.json").read_text())
STANDINGS = json.loads((DATA / "standings_sample.json").read_text())
WINDOW = (date(2026, 11, 28), date(2026, 12, 6))

ROWS = {c: main.standings_rows(j) for c, j in STANDINGS.items()}
TOP4 = {c: main.top_n_ids(r) for c, r in ROWS.items()}


def find(comp, home, away, stage=None):
    for m in MATCHES:
        if (
            m["competition"]["code"] == comp
            and m["homeTeam"]["shortName"] == home
            and m["awayTeam"]["shortName"] == away
            and (stage is None or m["stage"] == stage)
            and m["utcDate"] > "2026-11-25"
            and m["utcDate"] < "2026-12-10"
        ):
            return m
    raise KeyError((comp, home, away))


def tags(comp, home, away, top4=True, stage=None):
    return main.classify_match(find(comp, home, away, stage), comp, TOP4.get(comp) if top4 else None)


# --- standings ---------------------------------------------------------------
def test_standings_rows_picks_total_table():
    assert len(ROWS["PL"]) == 8 and ROWS["PL"][0]["team"]["shortName"] == "Arsenal"


def test_top_n_ids():
    assert main.top_n_ids(ROWS["PL"]) == {57, 65, 397, 1044}


def test_standings_block_top5_plus_followed_outside():
    text = main.format_standings_block(ROWS)
    pl = text.split("## Serie A")[0]
    assert "- 1 · Arsenal — 29 pts (13 played) ⭐" in pl
    assert "- 5 · Fulham — 20 pts" in pl
    assert "6. Leeds" not in pl and "7. Chelsea" not in pl  # not followed, outside top 5
    # Liverpool (followed) is 8th -> appended after a separator with its position
    assert "- 8 · Liverpool — 16 pts (13 played) ⭐" in pl
    assert "..." not in text  # no gap line: the rank shows the gap
    sa = text.split("## Serie A")[1]
    assert "- 6 · Napoli — 20 pts (13 played) ⭐" in sa  # followed, outside top 5


def test_standings_block_handles_missing_competition():
    text = main.format_standings_block({"PL": ROWS["PL"]})
    assert "## Premier League" in text and "Serie A" not in text
    assert main.format_standings_block({}) == ""


# --- inclusion rules ---------------------------------------------------------------
def test_pl_followed_team():
    assert tags("PL", "Arsenal", "Fulham") == [main.TAG_YOURS]


def test_pl_top4_clash_between_unfollowed_teams():
    assert tags("PL", "Brighton", "Bournemouth") == [main.TAG_TOP4]


def test_pl_one_top4_team_is_not_enough():
    assert tags("PL", "Brighton", "Fulham") == []
    assert tags("PL", "Fulham", "Leeds") == []


def test_top4_rule_needs_standings_but_followed_rule_does_not():
    assert tags("PL", "Brighton", "Bournemouth", top4=False) == []
    assert tags("PL", "Arsenal", "Fulham", top4=False) == [main.TAG_YOURS]


def test_followed_beats_top4_tag():
    # Roma (followed) vs Inter: both would also be top-4 in the sample table
    m = {"homeTeam": {"id": 100}, "awayTeam": {"id": 108}}
    assert main.classify_match(m, "SA", TOP4["SA"]) == [main.TAG_YOURS]


def test_sa_followed_and_top4_rules():
    assert tags("SA", "Como", "Milan") == [main.TAG_YOURS]
    assert tags("SA", "Inter", "Milan") == []  # Milan is 5th


def test_pd_only_when_both_teams_followed():
    assert tags("PD", "Real Madrid", "Barcelona") == [main.TAG_YOURS]
    assert tags("PD", "Real Madrid", "Getafe") == []


def test_cl_league_stage_only_followed():
    assert tags("CL", "Roma", "Ajax") == [main.TAG_YOURS]
    assert tags("CL", "Villarreal", "Ajax") == []


def test_cl_knockout_includes_all_with_tags():
    assert tags("CL", "Bayern", "Chelsea") == [main.TAG_KO]
    assert tags("CL", "Barcelona", "Chelsea") == [main.TAG_YOURS, main.TAG_KO]


def test_unknown_competition_and_missing_teams():
    assert main.classify_match({"homeTeam": None, "awayTeam": None}, "XX") == []
    assert main.classify_match({"homeTeam": {"id": 65}, "awayTeam": None}, "PD") == []


def test_followed_config_is_consistent():
    assert main.FOLLOWED_TEAMS["SA"][0] == 100  # Roma first (priority order)
    assert len(main.ALL_FOLLOWED_IDS) == 10


# --- fixtures block --------------------------------------------------------------------
def block():
    return main.format_fixtures_block(MATCHES, TOP4, *WINDOW)


def test_block_competition_order_and_exclusions():
    text, count = block()
    heads = [l for l in text.splitlines() if l.startswith("## ")]
    assert heads == ["## Premier League", "## Serie A", "## La Liga", "## Champions League"]
    assert "Fulham vs Leeds" not in text  # neither followed nor top-4
    assert "Brighton vs Fulham" not in text
    assert "Real Madrid vs Getafe" not in text
    assert "Villarreal vs Ajax" not in text
    assert "Inter vs Milan" not in text
    assert "Arsenal vs Fulham" not in text and "1–1" not in text  # outside the window
    # PL: 3 (Arsenal FT, Brighton-Bournemouth, Liverpool-Leeds); SA: 3; PD: 1; CL: 3
    assert count == 10


def test_rendered_rows_have_no_reason_tags():
    text, _ = block()
    for tag in (main.TAG_YOURS, main.TAG_TOP4, main.TAG_KO):
        assert f"[{tag}]" not in text
    assert "Brighton vs Bournemouth (Matchday 13) 🔥 MUST WATCH" in text
    assert "Arsenal 2–2 Fulham — FT (Matchday 12)\n" in text + "\n"
    assert "Barcelona vs Chelsea (Last 16) 🔥 MUST WATCH" in text


def test_must_watch_markers_across_block():
    text, _ = block()
    marked = [l for l in text.splitlines() if l.endswith(main.MUST_WATCH)]
    # PL top-4 clash, live Lazio v Inter (followed AND both top 4), PD clash, 2 CL knockouts
    assert len(marked) == 5
    assert all(any(k in l for k in ("Brighton vs Bournemouth", "Lazio 1–0 Inter",
               "Real Madrid vs Barcelona", "Bayern vs Chelsea", "Barcelona vs Chelsea")) for l in marked)
    assert not any(l.endswith(main.MUST_WATCH) for l in text.splitlines() if "Roma vs Ajax" in l)


def test_late_et_kickoff_stays_on_et_date():
    text, _ = block()
    pl = text.split("## Serie A")[0]
    assert "### Mon, Nov 30" in pl and "10:30 PM ET — Liverpool vs Leeds (Matchday 13)" in pl


def test_empty_and_unknown_competitions():
    assert main.format_fixtures_block([], {}, *WINDOW) == ("", 0)
    odd = [{**MATCHES[0], "competition": {"code": "BL1"}}]
    assert main.format_fixtures_block(odd, {}, *WINDOW) == ("", 0)


# --- must-watch marker --------------------------------------------------------------
def mw(comp, home, away, stage=None, **over):
    m = {**find(comp, home, away, stage), **over}
    return main.is_must_watch(m, comp, TOP4.get(comp))


def test_must_watch_pl_sa_both_top4():
    assert mw("PL", "Brighton", "Bournemouth") is True
    assert mw("PL", "Brighton", "Fulham") is False  # one top-4 team
    assert mw("PL", "Liverpool", "Leeds") is False  # followed but not both top-4


def test_must_watch_followed_and_top4_gets_marker():
    # Roma (followed, 2nd) v Inter (3rd): included as "Your team" AND both top 4
    m = {"competition": {"code": "SA"}, "status": "TIMED", "homeTeam": {"id": 100}, "awayTeam": {"id": 108}}
    assert main.classify_match(m, "SA", TOP4["SA"]) == [main.TAG_YOURS]
    assert main.is_must_watch(m, "SA", TOP4["SA"]) is True


def test_must_watch_sa_requires_top4_data():
    assert main.is_must_watch({"status": "TIMED", "homeTeam": {"id": 100}, "awayTeam": {"id": 108}}, "SA", None) is False


def test_must_watch_pd_always_when_upcoming():
    assert mw("PD", "Real Madrid", "Barcelona") is True


def test_must_watch_cl_knockout_only():
    assert mw("CL", "Bayern", "Chelsea") is True
    assert mw("CL", "Barcelona", "Chelsea") is True
    assert mw("CL", "Roma", "Ajax") is False  # league stage, even though followed


def test_must_watch_never_on_finished_or_off_matches():
    for status in ("FINISHED", "AWARDED", "POSTPONED", "SUSPENDED", "CANCELLED"):
        assert mw("PL", "Brighton", "Bournemouth", status=status) is False
        assert mw("PD", "Real Madrid", "Barcelona", status=status) is False
        assert mw("CL", "Bayern", "Chelsea", status=status) is False


def test_must_watch_applies_to_live_matches():
    assert mw("PL", "Brighton", "Bournemouth", status="IN_PLAY") is True
    assert mw("PL", "Brighton", "Bournemouth", status="PAUSED") is True


def test_row_marker_is_appended_at_the_end():
    _, row = main.format_fixture_row(find("PD", "Real Madrid", "Barcelona"), True)
    assert row == "- 3:00 PM ET — Real Madrid vs Barcelona (Matchday 15) 🔥 MUST WATCH"
    _, plain = main.format_fixture_row(find("PD", "Real Madrid", "Barcelona"))
    assert "MUST WATCH" not in plain


# --- row formatting (statuses) ---------------------------------------------------------------
def test_finished_live_scheduled_rows():
    assert main.format_fixture_row(find("PL", "Arsenal", "Fulham"))[1] == "- Arsenal 2–2 Fulham — FT (Matchday 12)"
    assert main.format_fixture_row(find("SA", "Lazio", "Inter"))[1] == "- LIVE: Lazio 1–0 Inter (Matchday 13)"
    assert main.format_fixture_row(find("SA", "Como", "Milan"))[1] == "- 2:45 PM ET — Como vs Milan (Matchday 13)"  # 19:45Z in Nov


def test_halftime_and_off_statuses():
    ht = {**find("SA", "Lazio", "Inter"), "status": "PAUSED"}
    assert main.format_fixture_row(ht)[1].startswith("- HT: Lazio 1–0 Inter")
    for status in ("POSTPONED", "SUSPENDED", "CANCELLED"):
        row = main.format_fixture_row({**find("SA", "Roma", "Napoli"), "status": status})[1]
        assert row == f"- Roma vs Napoli — {status} (Matchday 14)"


def test_missing_team_names_become_tbd():
    m = {"utcDate": "2026-12-02T20:00:00Z", "status": "TIMED", "stage": "REGULAR_SEASON",
         "homeTeam": {"id": 1}, "awayTeam": None, "score": {}}
    assert "TBD vs TBD" in main.format_fixture_row(m)[1]


# --- alerts ---------------------------------------------------------------------------------------
def test_fixture_alert_notes():
    assert main.fixture_alert_notes({}) == []
    n = main.fixture_alert_notes({"matches": "boom"})
    assert len(n) == 1 and "Fixtures unavailable" in n[0] and "search-only" in n[0]
    n = main.fixture_alert_notes({"standings:PL": "x"})
    assert len(n) == 1 and "Standings partial" in n[0] and "PL" in n[0]
    n = main.fixture_alert_notes({"matches": "a", "standings:PL": "x", "standings:SA": "y"})
    assert len(n) == 2 and "Standings unavailable" in n[1]


def test_alert_with_only_fixture_note():
    text = main.format_failure_alert({}, 4, ["Fixtures unavailable — x"])
    assert "models failed" not in text and "Fixtures unavailable" in text


# --- ordering ----------------------------------------------------------------------
def test_rows_sorted_chronologically_with_home_team_tiebreak():
    def mk(utc, home, away, status="TIMED"):
        return {"competition": {"code": "SA"}, "utcDate": utc, "status": status,
                "stage": "REGULAR_SEASON", "matchday": 14,
                "homeTeam": {"id": 110, "shortName": home}, "awayTeam": {"id": 1, "shortName": away},
                "score": {"fullTime": {"home": 1, "away": 0}}}
    ms = [
        mk("2026-12-05T19:00:00Z", "Lazio", "X"),
        mk("2026-12-05T17:00:00Z", "Zeta", "Y"),    # same kickoff as Alpha: home team breaks the tie
        mk("2026-12-05T17:00:00Z", "Alpha", "Y"),
        mk("2026-11-29T17:00:00Z", "Napoli", "Z", status="FINISHED"),  # FT row sorts first
    ]
    text, _ = main.format_fixtures_block(ms, {}, *WINDOW)
    rows = [l for l in text.splitlines() if l.startswith("- ")]
    assert [r.split(" — ")[0] if " — " in r and "FT" not in r else r for r in rows][0].startswith("- Napoli 1–0 Z")
    assert "Alpha vs Y" in rows[1] and "Zeta vs Y" in rows[2] and "Lazio vs X" in rows[3]


def test_no_serie_a_priority_reordering():
    # Lazio (lowest priority) kicks off before Roma (highest) -> stays first
    ms = [
        {"competition": {"code": "SA"}, "utcDate": "2026-12-05T14:00:00Z", "status": "TIMED",
         "stage": "REGULAR_SEASON", "matchday": 14, "homeTeam": {"id": 110, "shortName": "Lazio"},
         "awayTeam": {"id": 1, "shortName": "A"}, "score": {}},
        {"competition": {"code": "SA"}, "utcDate": "2026-12-05T18:00:00Z", "status": "TIMED",
         "stage": "REGULAR_SEASON", "matchday": 14, "homeTeam": {"id": 100, "shortName": "Roma"},
         "awayTeam": {"id": 2, "shortName": "B"}, "score": {}},
    ]
    rows = [l for l in main.format_fixtures_block(ms, {}, *WINDOW)[0].splitlines() if l.startswith("- ")]
    assert "Lazio" in rows[0] and "Roma" in rows[1]


def test_standings_star_replaces_tag_text():
    text = main.format_standings_block(ROWS)
    assert "[Your team]" not in text and "⭐" in text
    assert "- 3 · Brighton — 22 pts (13 played)\n" in text + "\n"  # unfollowed: no star


def test_standings_rows_are_bullets_not_ordered_list():
    text = main.format_standings_block(ROWS)
    rows = [l for l in text.splitlines() if not l.startswith("##") and l.strip()]
    assert rows and all(l.startswith("- ") and " · " in l for l in rows)
    assert not any(l[:1].isdigit() for l in text.splitlines())
    pl = text.split("## Serie A")[0]
    assert [l.split(" · ")[0] for l in pl.splitlines() if l.startswith("- ")] == [
        "- 1", "- 2", "- 3", "- 4", "- 5", "- 8"
    ]
