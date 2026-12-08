"""3.46: the 5-year library's home is one resolver (lab/fiveroot.py), not a constant buried in six modules.

Default: <data_dir>/lab5y — exactly where it has always been, so nothing changes unless you point
it elsewhere (data/paths.json["five_year_root"] or the env var). That override is what lets the
~9 GB library live in a cloud-synced folder while the daily recordings stay on the Mac.
"""
import os
import pathlib

import pytest


def _clean_env(monkeypatch):
    monkeypatch.delenv("STOCKWAY_FIVE_YEAR_ROOT", raising=False)
    monkeypatch.delenv("STOCKWAY_FIVE_MIN_FREE_GB", raising=False)


def test_default_is_unchanged(tmp_path, monkeypatch):
    """No override, no paths.json: the resolver must return <data>/lab5y, as every version before 3.46 did."""
    from lab import fiveroot
    _clean_env(monkeypatch)
    (tmp_path / "data").mkdir()
    assert fiveroot.five_root(tmp_path / "data") == tmp_path / "data" / "lab5y"


def test_env_override_names_the_container(tmp_path, monkeypatch):
    """The override points at the folder that CONTAINS the library; the leaf stays named 'lab5y'
    (the app's name-based 5-year checks keep working)."""
    from lab import fiveroot
    _clean_env(monkeypatch)
    dest = tmp_path / "cloud"
    dest.mkdir()
    monkeypatch.setenv("STOCKWAY_FIVE_YEAR_ROOT", str(dest))
    assert fiveroot.five_root(tmp_path / "data") == dest / "lab5y"


def test_paths_json_override(tmp_path, monkeypatch):
    from lab import fiveroot
    _clean_env(monkeypatch)
    data = tmp_path / "data"
    data.mkdir()
    dest = tmp_path / "drive"
    (data / "paths.json").write_text('{"five_year_root": "' + str(dest) + '"}')
    assert fiveroot.five_root(data) == dest / "lab5y"


def test_broken_paths_json_falls_back(tmp_path, monkeypatch):
    """The gun never breaks on a bad file: a broken paths.json is ignored, default stands."""
    from lab import fiveroot
    _clean_env(monkeypatch)
    data = tmp_path / "data"
    data.mkdir()
    (data / "paths.json").write_text("{not json")
    assert fiveroot.five_root(data) == data / "lab5y"


def test_env_wins_over_paths_json(tmp_path, monkeypatch):
    from lab import fiveroot
    data = tmp_path / "data"
    data.mkdir()
    (data / "paths.json").write_text('{"five_year_root": "' + str(tmp_path / "drive") + '"}')
    monkeypatch.setenv("STOCKWAY_FIVE_YEAR_ROOT", str(tmp_path / "env_win"))
    assert fiveroot.five_root(data) == tmp_path / "env_win" / "lab5y"


def test_min_free_default_and_override(tmp_path, monkeypatch):
    from lab import fiveroot
    _clean_env(monkeypatch)
    assert fiveroot.five_min_free_gb() == 10.0
    monkeypatch.setenv("STOCKWAY_FIVE_MIN_FREE_GB", "2")
    assert fiveroot.five_min_free_gb() == 2.0


def test_dhan_hist_root_resolves_through_the_resolver(tmp_path, monkeypatch):
    """The download and the 10 GB guard take their path from root(), which now goes through fiveroot —
    so pointing the library elsewhere moves the whole 5-year download with it."""
    from lab import dhan_hist, fiveroot
    _clean_env(monkeypatch)
    data = tmp_path / "data"
    data.mkdir()
    dest = tmp_path / "cloud"
    monkeypatch.setenv("STOCKWAY_FIVE_YEAR_ROOT", str(dest))
    r = dhan_hist.root(data)
    assert r == dest / "lab5y" and (r / "history").is_dir()
    monkeypatch.delenv("STOCKWAY_FIVE_YEAR_ROOT")
    assert dhan_hist.root(data) == data / "lab5y"
