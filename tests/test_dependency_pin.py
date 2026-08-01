"""Dependency/import regression tests — the 2026-07 "every fresh install is broken" incident.

Root cause: `mcp>=1.2.0` had no upper bound. `mcp 2.0.0` removed `mcp.server.fastmcp`, so
`onsense serve` died at import on every new install, the AI client showed only
"Failed to connect", and `onsense doctor` still printed "Core checks passed".

These tests fail loudly if any of the three protections is removed:
  1. the version pin in pyproject.toml,
  2. the actual importability of the API `serve` depends on,
  3. doctor reporting ❌ (not ✅/⚠️) when that API is unusable.
"""
import re
import pathlib

import pytest

from onsense import doctor

PYPROJECT = pathlib.Path(__file__).resolve().parents[1] / "pyproject.toml"


def test_mcp_dependency_has_upper_bound():
    """An unbounded mcp requirement ships a time bomb to every future installer."""
    text = PYPROJECT.read_text(encoding="utf-8")
    m = re.search(r'"mcp(>=[^"]*)"', text)
    assert m, "the mcp dependency disappeared from pyproject.toml"
    spec = m.group(1)
    assert "<" in spec, (
        f"mcp requirement {spec!r} has no upper bound — mcp 2.0 removed mcp.server.fastmcp "
        "and broke every fresh install. Keep a '<' bound until the 2.x API is supported."
    )


def test_fastmcp_api_importable():
    """The exact symbols server.py imports must exist in the resolved mcp version."""
    from mcp.server.fastmcp import FastMCP, Image  # noqa: F401


def test_server_module_imports():
    """`onsense serve` must be able to start — a fatal import here means a dead MCP server."""
    from onsense import server
    assert hasattr(server, "main")


def test_doctor_fails_when_mcp_api_unusable(monkeypatch, capsys):
    """doctor must report ❌, never 'Core checks passed', when the API is missing."""
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "mcp.server.fastmcp":
            raise ModuleNotFoundError("No module named 'mcp.server.fastmcp'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    r = doctor.Report()
    doctor.check_mcp_api(r)
    assert r.failed
    out = capsys.readouterr().out
    assert "mcp<2" in out  # the fix is stated in the output, not just the failure


def test_doctor_fails_when_serve_not_importable(monkeypatch, capsys):
    def boom(name):
        raise ModuleNotFoundError("No module named 'mcp.server.fastmcp'")

    monkeypatch.setattr(doctor.importlib, "import_module", boom)
    r = doctor.Report()
    ok = doctor.check_serve_importable(r)
    assert ok is False and r.failed
    assert "Failed to connect" in capsys.readouterr().out


def test_doctor_reports_duplicate_install(monkeypatch, capsys):
    """A shadowing onsense in another interpreter must be surfaced, not silently ignored."""
    monkeypatch.setattr(doctor, "_which", lambda name: "/usr/bin/python3" if name == "python3" else None)

    class _P:
        returncode = 0
        stdout = "0.1.0\n/other/env/onsense/__init__.py\n"
        stderr = ""

    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **k: _P())
    r = doctor.Report()
    doctor.check_duplicate_installs(r)
    out = capsys.readouterr().out
    assert "0.1.0" in out and "/other/env" in out
