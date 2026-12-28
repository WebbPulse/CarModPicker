"""The first `SECRET_KEY` read logs two yes/no answers and nothing about the key itself."""

import ast
import json
import logging
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
import webbpulse.security as security_module
import yaml
from webbpulse.logging import JsonFormatter
from webbpulse.security import InvalidToken

from app.common.api.dependencies import auth
from app.common.core.config import Settings
from app.common.core.signing_key_report import PUBLIC_SIGNING_KEYS, PUBLIC_VALUE_EVENT, SHORT_EVENT
from app.domains.admin.services import price_alert_unsubscribe

REPO = Path(__file__).resolve().parents[4]
WORKFLOWS = sorted(path for path in (REPO / ".github").rglob("*") if path.suffix in {".yml", ".yaml"})
E2E_SUITE = sorted((REPO / "backend" / "e2e").rglob("*.py"))

KEY_NAME = "SECRET_KEY"
KEY_ASSIGNMENT = re.compile(r"(?<![A-Za-z0-9_])SECRET_KEY=[\"']?([^\s\"']+)")

STRONG_KEY = "Zq7!vX2@Lw9#Rk4$Tn6%Yb8^Hc3&Jd5*"
SHORT_KEY = STRONG_KEY[:-1]
FRAGMENT_LENGTH = 4
LOG_CONTEXT_FIELDS = {"message", "asctime", "request_id", "user_id"}


@pytest.fixture(autouse=True)
def key_only_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Leave the constructor as the only source of the key."""
    monkeypatch.delenv(KEY_NAME, raising=False)
    monkeypatch.delenv("APP_SECRETS_ARN", raising=False)


def _settings(key: str) -> Settings:
    """Settings holding one signing key, with no `.env` file read."""
    return Settings(_env_file=None, SECRET_KEY=key)  # type: ignore[call-arg]


def _reports(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """The captured records this feature emitted."""
    return [record for record in caplog.records if record.name == "app.common.core.signing_key_report"]


def _answers(caplog: pytest.LogCaptureFixture) -> list[tuple[object, object]]:
    """The event and answer of every report, in order."""
    return [(vars(record)["event"], vars(record)["answer"]) for record in _reports(caplog)]


@pytest.mark.parametrize("key", sorted(PUBLIC_SIGNING_KEYS))
def test_a_public_ci_value_answers_yes(key: str, caplog: pytest.LogCaptureFixture) -> None:
    """Every known public value is reported as one."""
    caplog.set_level(logging.INFO)

    assert key == _settings(key).SECRET_KEY

    assert (PUBLIC_VALUE_EVENT, True) in _answers(caplog)


@pytest.mark.parametrize(
    ("key", "is_short"),
    [
        (STRONG_KEY, False),
        (SHORT_KEY, True),
        ("é" * 16, False),
        ("é" * 15, True),
    ],
)
def test_a_private_key_answers_no_and_its_size_is_judged_in_bytes(
    key: str, is_short: bool, caplog: pytest.LogCaptureFixture
) -> None:
    """A private key is not a public value, and is short only under 32 bytes."""
    caplog.set_level(logging.INFO)

    assert key == _settings(key).SECRET_KEY

    assert _answers(caplog) == [(PUBLIC_VALUE_EVENT, False), (SHORT_EVENT, is_short)]


def test_the_answers_are_logged_once_per_process_settings(caplog: pytest.LogCaptureFixture) -> None:
    """Later reads of the key add no further records."""
    caplog.set_level(logging.INFO)
    settings = _settings(STRONG_KEY)

    for _ in range(3):
        assert settings.SECRET_KEY == STRONG_KEY

    assert len(_reports(caplog)) == 2


def test_an_unread_or_empty_key_reports_nothing(caplog: pytest.LogCaptureFixture) -> None:
    """Building settings reads no key, and a workstation without one has nothing to report."""
    caplog.set_level(logging.INFO)

    _settings(STRONG_KEY)
    assert _settings("").SECRET_KEY == ""

    assert _reports(caplog) == []


def test_a_key_from_the_app_secret_is_reported(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The deployed path, where the key comes from Secrets Manager, reports the same answers."""
    caplog.set_level(logging.INFO)
    monkeypatch.setenv("APP_SECRETS_ARN", "arn:aws:secretsmanager:us-west-2:123456789012:secret:cmp/app-AbCdEf")
    monkeypatch.setattr(security_module, "app_secrets", lambda arn, **kwargs: {KEY_NAME: STRONG_KEY})

    assert _settings("").SECRET_KEY == STRONG_KEY

    assert _answers(caplog) == [(PUBLIC_VALUE_EVENT, False), (SHORT_EVENT, False)]


def test_an_unsigned_unsubscribe_link_is_enough_to_get_the_answers(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A malformed token loads the key, so an environment can be checked without signing anything."""
    caplog.set_level(logging.INFO)
    settings = _settings(STRONG_KEY)
    monkeypatch.setattr(price_alert_unsubscribe, "settings", settings)
    monkeypatch.setattr(auth, "settings", settings)

    with pytest.raises(InvalidToken):
        price_alert_unsubscribe.read_alert_unsubscribe_token("not-a-token")

    assert _answers(caplog) == [(PUBLIC_VALUE_EVENT, False), (SHORT_EVENT, False)]


@pytest.mark.parametrize("key", [STRONG_KEY, SHORT_KEY])
def test_the_records_hold_no_part_of_the_key(key: str, caplog: pytest.LogCaptureFixture) -> None:
    """Neither the raw record nor the deployed JSON line carries a fragment or the length of the key."""
    caplog.set_level(logging.INFO)
    _ = _settings(key).SECRET_KEY
    records = _reports(caplog)
    plain = set(vars(logging.makeLogRecord({})))
    fragments = {key[start : start + FRAGMENT_LENGTH] for start in range(len(key) - FRAGMENT_LENGTH + 1)}

    assert len(records) == 2
    for record in records:
        rendered = repr(vars(record)) + JsonFormatter().format(record)
        assert not [fragment for fragment in fragments if fragment in rendered]
        added = {name: value for name, value in vars(record).items() if name not in plain}
        assert added.keys() - LOG_CONTEXT_FIELDS == {"event", "answer"}
        assert isinstance(added["answer"], bool)
        assert record.getMessage() == added["event"]
        assert record.args == ()


def _workflow_keys(node: object) -> Iterator[str]:
    """Yield every signing key defined under one YAML node, including inside JSON strings."""
    if isinstance(node, dict):
        for name, value in node.items():
            if name == KEY_NAME:
                yield str(value)
            else:
                yield from _workflow_keys(value)
    elif isinstance(node, list):
        for item in node:
            yield from _workflow_keys(item)
    elif isinstance(node, str) and KEY_NAME in node:
        try:
            decoded: object = json.loads(node)
        except json.JSONDecodeError:
            yield from KEY_ASSIGNMENT.findall(node)
        else:
            if not isinstance(decoded, str):
                yield from _workflow_keys(decoded)


def _suite_keys(source: str) -> Iterator[str]:
    """Yield every literal a Python module gives the signing key, as a mapping value or a default."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Dict):
            pairs = list(zip(node.keys, node.values, strict=True))
        elif isinstance(node, ast.Call) and len(node.args) == 2:
            pairs = [(node.args[0], node.args[1])]
        else:
            continue
        for name, value in pairs:
            if (
                isinstance(name, ast.Constant)
                and name.value == KEY_NAME
                and isinstance(value, ast.Constant)
                and isinstance(value.value, str)
            ):
                yield value.value


def test_the_public_values_match_the_ci_and_e2e_configuration() -> None:
    """The constant holds exactly the keys the workflows and the e2e suite define."""
    in_workflows = {
        key for path in WORKFLOWS for key in _workflow_keys(yaml.safe_load(path.read_text(encoding="utf-8")))
    }
    in_suite = {key for path in E2E_SUITE for key in _suite_keys(path.read_text(encoding="utf-8"))}

    assert in_workflows, "no SECRET_KEY was found in the workflows, so the parser no longer matches them"
    assert in_suite, "no SECRET_KEY was found in the e2e suite, so the parser no longer matches it"
    assert in_workflows | in_suite == PUBLIC_SIGNING_KEYS
