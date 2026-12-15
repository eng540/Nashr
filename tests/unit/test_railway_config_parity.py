"""Parity guard between railway.toml (Config as Code) and railpack.json (builder config).

Both files independently define the build and start commands for the Nashr
service on Railway. They must not diverge: Config as Code keeps being read for
this legacy service until 2027-01-01, and railpack.json feeds the Railpack
builder. A drift between the two would make the deployed start/build command
depend on which source wins, so this test fails on any mismatch.
"""

import json

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11 local runs; repo targets >= 3.12
    import tomli as tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_railway_toml() -> dict:
    with open(REPO_ROOT / "railway.toml", "rb") as fh:
        return tomllib.load(fh)


def _load_railpack_json() -> dict:
    with open(REPO_ROOT / "railpack.json", "r", encoding="utf-8") as fh:
        return json.load(fh)


def test_builder_is_railpack() -> None:
    """railpack.json only applies when the service builds with Railpack."""
    assert _load_railway_toml()["build"]["builder"] == "RAILPACK"


def test_build_command_parity() -> None:
    toml_build = _load_railway_toml()["build"]["buildCommand"]
    railpack_commands = _load_railpack_json()["steps"]["build"]["commands"]
    assert railpack_commands == [toml_build]


def test_start_command_parity() -> None:
    toml_start = _load_railway_toml()["deploy"]["startCommand"]
    railpack_start = _load_railpack_json()["deploy"]["startCommand"]
    assert toml_start == railpack_start


def test_referenced_build_script_exists() -> None:
    toml_build = _load_railway_toml()["build"]["buildCommand"]
    script_path = toml_build.removeprefix("sh ").strip()
    assert (REPO_ROOT / script_path).is_file()
