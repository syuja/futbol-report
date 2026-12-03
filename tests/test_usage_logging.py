from types import SimpleNamespace

import httpx
import openai
import pytest

import main

HAIKU = "anthropic/claude-haiku-5.5"


def _response(content, finish="stop", completion=5000, reasoning=3500):
    return SimpleNamespace(
        id="gen-123",
        provider="TestProvider",
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content), finish_reason=finish
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=43000,
            completion_tokens=completion,
            completion_tokens_details=SimpleNamespace(reasoning_tokens=reasoning),
        ),
    )


def _fake_client(monkeypatch, response=None, error=None):
    def create(**kwargs):
        if error:
            raise error
        return SimpleNamespace(parse=lambda: response)

    raw = SimpleNamespace(create=create)
    completions = SimpleNamespace(with_raw_response=raw)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    monkeypatch.setattr(main, "OpenAI", lambda **kwargs: client)


def _usage_lines(capsys):
    return [x for x in capsys.readouterr().out.splitlines() if x.startswith("usage ")]


def _call():
    return main.generate_report("SYSTEM-SECRET", "CONTEXT-SECRET", HAIKU)


def test_success_logs_one_line(monkeypatch, capsys):
    _fake_client(monkeypatch, _response("REPORT-BODY"))
    assert _call() == "REPORT-BODY"
    (line,) = _usage_lines(capsys)
    assert line.startswith(
        f"usage model={HAIKU} outcome=ok finish=stop prompt=43000 completion=5000 "
        "reasoning=3500 provider=TestProvider gen_id=gen-123 latency_s="
    )
    assert "SECRET" not in line and "REPORT-BODY" not in line


def test_missing_fields_are_na_and_zero_is_kept(monkeypatch, capsys):
    response = _response("ok", reasoning=0)
    del response.provider
    _fake_client(monkeypatch, response)
    _call()
    (line,) = _usage_lines(capsys)
    assert "reasoning=0 " in line and "provider=n/a " in line


def test_empty_length_logs_before_raising(monkeypatch, capsys):
    _fake_client(monkeypatch, _response(None, "length", 8000, 8000))
    with pytest.raises(ValueError) as exc:
        _call()
    (line,) = _usage_lines(capsys)
    assert "outcome=empty finish=length" in line
    assert "completion=8000 reasoning=8000" in line
    alert = main.format_failure_alert({HAIKU: main.sanitize_error(exc.value, 500)}, 4)
    assert (
        f"• {HAIKU}: empty content (finish_reason=length) "
        "(completion=8000, reasoning=8000)"
    ) in alert.splitlines()


def test_empty_non_length_has_no_token_suffix(monkeypatch, capsys):
    _fake_client(monkeypatch, _response("", "stop"))
    with pytest.raises(ValueError) as exc:
        _call()
    assert "completion=" not in str(exc.value)
    assert "outcome=empty finish=stop" in _usage_lines(capsys)[0]


_REQUEST = httpx.Request("POST", "https://example.invalid")


@pytest.mark.parametrize(
    "error, name, status",
    [
        (openai.APITimeoutError(request=_REQUEST), "APITimeoutError", "n/a"),
        (
            openai.APIStatusError(
                "sk-or-v1-abcdefgh12345678 rejected",
                response=httpx.Response(402, request=_REQUEST),
                body=None,
            ),
            "APIStatusError",
            "402",
        ),
    ],
)
def test_exception_without_response_logs_error(
    monkeypatch, capsys, error, name, status
):
    _fake_client(monkeypatch, error=error)
    with pytest.raises(type(error)):
        _call()
    (line,) = _usage_lines(capsys)
    assert (
        "outcome=error finish=n/a prompt=n/a completion=n/a reasoning=n/a "
        "provider=n/a gen_id=n/a latency_s="
    ) in line
    assert line.endswith(f"error={name} status={status}")
    assert "sk-or" not in line
