import re
from unittest.mock import patch

import pytest

import main

RUN = "20261130_105045"
conv = main.markdown_line_to_html


# --- converter ------------------------------------------------------------------
@pytest.mark.parametrize("hashes", ["#", "##", "###", "####"])
def test_every_heading_level_becomes_bold(hashes):
    assert conv(f"{hashes} Premier League") == "<b>Premier League</b>"


def test_section_headings_get_emoji_prefix():
    assert conv("## Fixtures") == "<b>🏟️ Fixtures</b>"
    assert conv("## standings") == "<b>📊 standings</b>"
    assert conv("## NEWS") == "<b>📰 NEWS</b>"


def test_emoji_not_doubled():
    assert conv("## 🏟️ Fixtures") == "<b>🏟️ Fixtures</b>"
    assert conv("## ⚽ News") == "<b>⚽ News</b>"
    assert conv("## 📰 News") == "<b>📰 News</b>"


def test_other_headings_get_no_emoji():
    assert conv("### Serie A") == "<b>Serie A</b>"


def test_bold_and_italic():
    assert conv("a **bold** and *ital* text") == "a <b>bold</b> and <i>ital</i> text"
    assert conv("**Premier League**") == "<b>Premier League</b>"


def test_bullets():
    assert conv("- item") == "• item"
    assert conv("* item") == "• item"
    assert conv("  - nested") == "  • nested"
    assert conv("*italic first* word") == "<i>italic first</i> word"  # not a bullet


def test_standings_bullet_keeps_rank():
    assert (
        conv("- 8 · Napoli — 19 pts (13 played) ⭐")
        == "• 8 · Napoli — 19 pts (13 played) ⭐"
    )


def test_links():
    out = conv("see [the site](https://example.com/a?b=1&c=2) now")
    assert out == 'see <a href="https://example.com/a?b=1&amp;c=2">the site</a> now'


def test_escapes_html_chars():
    assert conv("A & B <script> 2 > 1") == "A &amp; B &lt;script&gt; 2 &gt; 1"


def test_underscores_untouched():
    assert conv("run 20261130_105045 snake_case_word") == "run 20261130_105045 snake_case_word"
    assert "_" in conv("[x](https://a.b/c_d_e)")


def test_horizontal_rules_dropped():
    assert conv("---") is None and conv("***") is None and conv("___") is None


def test_unmatched_markers_stripped():
    assert conv("a * b ** c") == "a  b  c"
    assert conv("**unclosed bold") == "unclosed bold"
    assert conv("### **Title**") == "<b>Title</b>"
    assert "*" not in conv("*stray")


def test_mid_line_hash_is_not_a_marker():
    assert conv("Matchday #14") == "Matchday #14"


@pytest.mark.parametrize(
    "line",
    [
        "**bold [link** text](https://x.y)",   # bold straddling a link
        "*a **b* c**",                          # interleaved italic/bold
        "**a** *b* [c](https://d.e) **f",
        "<b>raw</b> & **x**",
    ],
)
def test_no_unclosed_or_misnested_tags(line):
    out = conv(line)
    assert main._tags_balanced(out), out


def test_report_to_html_lines_collapses_blanks_and_trims():
    lines = main.report_to_html_lines("\n\n# A\n\n\n- x\n---\n\n")
    assert lines == ["<b>A</b>", "", "• x"]


# --- message structure ------------------------------------------------------------
REPORT = "🕒 Generated: Mon\n\n## Fixtures\n\n### Premier League\n- Sun · A 1–1 B — FT\n\n## News\n- **Big** story (Team)"


def test_message_structure_and_footer():
    html_msg, plain = main.build_telegram_payloads(RUN, REPORT)
    assert html_msg.startswith("<b>⚽ Futbol Report</b>\n\n")
    assert "<b>🏟️ Fixtures</b>" in html_msg and "• <b>Big</b> story (Team)" in html_msg
    assert html_msg.endswith(f'<a href="https://samiryuja.dev/projects/futbol-report?run={RUN}">Compare all 4 models →</a>')
    assert plain.startswith("⚽ Futbol Report") and "<" not in plain
    assert plain.endswith(f"Compare all 4 models → https://samiryuja.dev/projects/futbol-report?run={RUN}")


def test_title_prefix_and_fallback_label():
    html_msg, plain = main.build_telegram_payloads(RUN, REPORT, "qwen/x", True, "[TEST] ")
    assert html_msg.startswith("<b>[TEST] ⚽ Futbol Report</b>\n(Primary model failed")
    assert "qwen/x" in html_msg and "qwen/x" in plain
    no_label = main.build_telegram_payloads(RUN, REPORT, "qwen/x", False)[0]
    assert "Primary model failed" not in no_label


# --- truncation ------------------------------------------------------------------------
BIG = "\n".join(f"- Sat, Dec 5 · 12:00 PM ET — Team{i} vs Other{i} (Matchday 14) 🔥 **bold** [l](https://x.y/{i})" for i in range(400))


def test_truncation_fits_and_marks_ellipsis():
    html_msg, plain = main.build_telegram_payloads(RUN, BIG)
    assert main.visible_len(html_msg) <= 4096 - 20
    assert main._utf16_len(plain) <= 4096 - 20
    assert "\n…\n" in html_msg and "\n…\n" in plain


def test_truncation_stops_on_line_boundary_and_never_splits_tags():
    html_msg, _ = main.build_telegram_payloads(RUN, BIG)
    body = html_msg.split("\n\n", 1)[1].rsplit("\n\n", 1)[0]
    lines = body.split("\n")
    assert lines[-1] == "…"
    for line in lines[:-1]:
        assert line.startswith("• Sat, Dec 5") and line.endswith("</a>")  # complete rows only
        assert main._tags_balanced(line)


def test_footer_always_fits_even_for_huge_report():
    huge = "- " + "x" * 50000
    html_msg, plain = main.build_telegram_payloads(RUN, huge)
    assert html_msg.endswith("Compare all 4 models →</a>")
    assert plain.endswith(RUN)
    assert main.visible_len(html_msg) <= 4096


def test_visible_len_counts_utf16_without_tags():
    assert main.visible_len("<b>⚽</b> &amp; x") == 5  # ⚽ is 1 unit; &amp; counts as one char
    assert main.visible_len("<b>🔥</b>") == 2  # astral emoji = 2 UTF-16 units
    assert main.visible_len("<b>ab</b>") == 2


def test_short_report_not_truncated():
    html_msg, _ = main.build_telegram_payloads(RUN, REPORT)
    assert "…" not in html_msg


# --- send + fallback --------------------------------------------------------------------
class FakeResp:
    def __init__(self, status):
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            err = requests.HTTPError(f"{self.status_code} error")
            err.response = self
            raise err


@pytest.fixture(autouse=True)
def tg_env(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")


def test_send_uses_html_parse_mode_and_disables_preview():
    with patch("main.requests.post", return_value=FakeResp(200)) as post:
        assert main.send_to_telegram(RUN, REPORT) is True
    payload = post.call_args.kwargs["json"]
    assert payload["parse_mode"] == "HTML"
    assert payload["link_preview_options"] == {"is_disabled": True}
    assert post.call_count == 1


def test_400_triggers_plain_text_resend():
    with patch("main.requests.post", side_effect=[FakeResp(400), FakeResp(200)]) as post:
        assert main.send_to_telegram(RUN, REPORT) is True
    assert post.call_count == 2
    first, second = (c.kwargs["json"] for c in post.call_args_list)
    assert first["parse_mode"] == "HTML" and "<b>" in first["text"]
    assert "parse_mode" not in second
    assert "<" not in second["text"] and "**" not in second["text"]
    assert second["link_preview_options"] == {"is_disabled": True}


def test_non_400_error_does_not_resend():
    with patch("main.requests.post", return_value=FakeResp(500)) as post:
        assert main.send_to_telegram(RUN, REPORT) is False
    assert post.call_count == 1


def test_plain_fallback_also_failing_returns_false():
    with patch("main.requests.post", side_effect=[FakeResp(400), FakeResp(400)]) as post:
        assert main.send_to_telegram(RUN, REPORT) is False
    assert post.call_count == 2


def test_alerts_stay_plain_text():
    with patch("main.requests.post", return_value=FakeResp(200)) as post:
        main.send_failure_alert({"a/b": "boom"}, 4, ["note"])
    payload = post.call_args.kwargs["json"]
    assert "parse_mode" not in payload and "models failed" in payload["text"]
