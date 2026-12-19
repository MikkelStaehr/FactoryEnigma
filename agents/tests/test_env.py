"""Loading .env.local and .env without overriding the environment."""

from __future__ import annotations

import pytest

from ubs_agents.env import load_env_files, parse


def test_parse_handles_comments_quotes_and_export() -> None:
    text = """
# a comment
export A=1
B = "two words"
C='single'
D=plain # trailing comment
NOEQUALS
"""
    assert parse(text) == {"A": "1", "B": "two words", "C": "single", "D": "plain"}


def test_env_local_wins_over_env_and_the_environment_wins_over_both(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".env").write_text("UBS_X=from-env\nUBS_Y=from-env\nUBS_Z=from-env\n")
    (tmp_path / ".env.local").write_text("UBS_X=from-local\n")
    monkeypatch.setenv("UBS_Z", "from-shell")
    for key in ("UBS_X", "UBS_Y"):
        monkeypatch.delenv(key, raising=False)

    loaded = load_env_files([tmp_path])

    import os

    assert os.environ["UBS_X"] == "from-local"
    assert os.environ["UBS_Y"] == "from-env"
    assert os.environ["UBS_Z"] == "from-shell"  # never overridden
    assert sorted(loaded) == ["UBS_X", "UBS_Y"]  # names only, no values
    for key in ("UBS_X", "UBS_Y"):
        monkeypatch.delenv(key)


def test_missing_files_are_fine(tmp_path) -> None:
    assert load_env_files([tmp_path]) == []
