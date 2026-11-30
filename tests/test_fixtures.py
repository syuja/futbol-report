import json
from datetime import date
from pathlib import Path

import main

SAMPLE = json.loads((Path(__file__).parent / "data" / "matches_sample.json").read_text())
WINDOW = (date(2026, 11, 28), date(2026, 12, 6))


def block():
    return main.format_fixtures_block(SAMPLE, *WINDOW)


def test_grouped_by_competition_in_configured_order():
    text, _ = block()
    heads = [l for l in text.splitlines() if l.startswith("## ")]
    assert heads == ["## Premier League", "## Serie A"]  # CL rows fall outside window


def test_window_filters_by_et_date_and_counts():
    text, count = block()
    assert "Old vs Match" not in text and "Old 1–1 Match" not in text
    assert "Far vs Future" not in text
    assert count == 9  # 7 SA in window + 2 PL


def test_late_et_kickoff_stays_on_et_date():
    text, _ = block()
    # 03:30 UTC Dec 1 == 10:30 PM ET Nov 30
    pl = text.split("## Serie A")[0]
    assert "### Mon, Nov 30" in pl and "10:30 PM ET — Leeds vs Coventry (Matchday 14)" in pl


def test_finished_row_has_score_and_matchday():
    _, line = main.format_fixture_row(SAMPLE["SA"][0])
    assert line == "- Frosinone 3–0 Parma — FT (Matchday 13)"


def test_live_and_halftime_rows():
    assert main.format_fixture_row(SAMPLE["SA"][1])[1] == "- LIVE: Como 1–0 Juventus (Matchday 13)"
    assert main.format_fixture_row(SAMPLE["SA"][2])[1] == "- HT: Roma 0–0 Monza (Matchday 13)"


def test_scheduled_row_converts_to_et():
    _, line = main.format_fixture_row(SAMPLE["SA"][3])
    assert line == "- 2:45 PM ET — Cagliari vs Milan (Matchday 13)"  # 19:45Z in November


def test_postponed_suspended_cancelled_rows_show_status_not_time():
    lines = [main.format_fixture_row(SAMPLE["SA"][i])[1] for i in (4, 5, 6)]
    assert lines == [
        "- Napoli vs Torino — POSTPONED (Matchday 14)",
        "- Lecce vs Genoa — SUSPENDED (Matchday 14)",
        "- Udinese vs Fiorentina — CANCELLED (Matchday 14)",
    ]


def test_missing_team_names_become_tbd():
    _, line = main.format_fixture_row(SAMPLE["PL"][1])
    assert "TBD vs TBD" in line


def test_cl_league_stage_vs_knockout_labels():
    assert main.format_fixture_row(SAMPLE["CL"][0])[1].endswith("Villarreal vs Ajax (Matchday 6)")
    assert main.format_fixture_row(SAMPLE["CL"][1])[1].endswith("A vs B (Last 16)")


def test_empty_input_returns_empty_block():
    assert main.format_fixtures_block({}, *WINDOW) == ("", 0)


def test_fixture_alert_notes():
    assert main.fixture_alert_notes({}) == []
    allf = main.fixture_alert_notes({c: "boom" for c, _ in main.FIXTURE_COMPETITIONS})
    assert len(allf) == 1 and "unavailable" in allf[0]
    part = main.fixture_alert_notes({"SA": "boom"})
    assert "partial" in part[0] and "SA" in part[0]


def test_alert_with_only_fixture_note():
    text = main.format_failure_alert({}, 4, ["Fixtures unavailable — x"])
    assert "models failed" not in text and "Fixtures unavailable" in text
