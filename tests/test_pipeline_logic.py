from types import SimpleNamespace

import pytest

import main


def _resp(content, finish="stop", choices=True):
    msg = SimpleNamespace(content=content)
    ch = SimpleNamespace(message=msg, finish_reason=finish)
    return SimpleNamespace(choices=[ch] if choices else [])


# --- empty-content handling -------------------------------------------------
def test_extract_content_returns_text():
    assert main.extract_content(_resp("hello report")) == "hello report"


@pytest.mark.parametrize("content", [None, "", "   \n "])
def test_extract_content_raises_on_empty(content):
    with pytest.raises(ValueError, match="empty content"):
        main.extract_content(_resp(content, finish="length"))


def test_extract_content_raises_on_no_choices():
    with pytest.raises(ValueError, match="no choices"):
        main.extract_content(_resp("x", choices=False))


def test_empty_error_mentions_finish_reason():
    with pytest.raises(ValueError, match="finish_reason=length"):
        main.extract_content(_resp(None, finish="length"))


# --- primary selection / fallback -------------------------------------------
def test_primary_wins_when_present():
    reports = {m: f"r-{m}" for m in main.MODELS}
    assert main.select_telegram_report(reports) == (
        main.PRIMARY_MODEL,
        f"r-{main.PRIMARY_MODEL}",
        False,
    )


def test_fallback_is_first_successful_in_model_order():
    reports = {m: f"r-{m}" for m in main.MODELS if m != main.PRIMARY_MODEL}
    model, report, is_fb = main.select_telegram_report(reports)
    assert is_fb is True
    assert model == main.MODELS[1]
    assert report == f"r-{main.MODELS[1]}"


def test_no_reports_returns_none():
    assert main.select_telegram_report({}) is None


def test_fallback_header_names_the_model():
    msg = main.build_telegram_message("20260101_000000", "body", "qwen/x", True)
    assert "Primary model failed" in msg and "qwen/x" in msg
    assert "four models" not in msg


def test_message_fits_telegram_limit():
    msg = main.build_telegram_message("20260101_000000", "⚽—" * 5000, "m", False)
    assert main.visible_len(msg) <= 4096


# --- alert formatting -------------------------------------------------------
def test_alert_lists_models_and_truncates():
    alert = main.format_failure_alert({"a/b": "x" * 400, "c/d": "boom"}, 4)
    assert "2/4 models failed" in alert
    assert "• c/d: boom" in alert
    first = next(l for l in alert.splitlines() if l.startswith("• a/b"))
    assert len(first) <= len("• a/b: ") + main.ERROR_TRUNCATE_CHARS
    assert "All models failed" not in alert


def test_alert_all_failed_note():
    assert "All models failed" in main.format_failure_alert({"a": "e", "b": "e"}, 2)


@pytest.mark.parametrize(
    "secret",
    [
        "sk-or-v1-abcdef1234567890",
        "bot123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw",
        "Bearer abc.def.ghi",
        "rediss://:pw@host:6379/0",
    ],
)
def test_sanitize_error_redacts_secrets(secret):
    out = main.sanitize_error(f"Error calling {secret} failed")
    assert secret not in out and "<redacted>" in out


def test_sanitize_error_collapses_whitespace():
    assert main.sanitize_error("a\n  b\tc") == "a b c"


# --- config sanity ------------------------------------------------------------
def test_every_model_has_capped_tokens_and_primary_is_listed():
    assert main.PRIMARY_MODEL in main.MODELS
    for m in main.MODELS:
        expected = 16000 if m == "anthropic/claude-haiku-5.5" else 6000
        assert main.MODEL_CONFIG[m]["max_tokens"] == expected
    assert "extra_body" not in main.MODEL_CONFIG["anthropic/claude-haiku-5.5"]
    assert main.MODEL_CONFIG["qwen/qwen3.8-flash"]["extra_body"]["reasoning"] == {
        "max_tokens": 2000
    }
    assert main.MODEL_CONFIG["deepseek/deepseek-v4.1-flash"]["extra_body"][
        "reasoning"
    ] == {"enabled": False}
    assert main.MODEL_CONFIG["qwen/qwen3.8-flash"]["extra_body"]["provider"] == {
        "order": ["alibaba"],
        "allow_fallbacks": True,
    }
