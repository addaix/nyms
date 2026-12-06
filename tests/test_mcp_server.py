"""The MCP surface: what it exposes, and what it refuses (in memory, no process, no network)."""

import asyncio
import json

import pytest

pytest.importorskip("fastmcp")
pytest.importorskip("py2mcp")

from fastmcp import Client  # noqa: E402

from nyms.mcp_server import ALLOWED_FILE_TOOLS, ALLOWED_TOOLS, confine, mk_server  # noqa: E402

TEXT = "Write to ada@example.org about the meeting."


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "NYMS_CONFIG_DIR"):
        monkeypatch.setenv(var, str(tmp_path / var))
    monkeypatch.setenv("HOME", str(tmp_path))


def _run(server, coro_fn):
    async def go():
        async with Client(server) as c:
            return await coro_fn(c)

    return asyncio.run(go())


def _tool_names(server):
    return {t.name for t in _run(server, lambda c: c.list_tools())}


def _call(server, tool, **args):
    r = _run(server, lambda c: c.call_tool(tool, args, raise_on_error=False))
    return r


def test_only_the_allowlist_is_exposed(tmp_path):
    assert _tool_names(mk_server()) == set(ALLOWED_TOOLS)
    assert _tool_names(mk_server(root=tmp_path)) == set(ALLOWED_TOOLS) | set(ALLOWED_FILE_TOOLS)
    for banned in ("mapping", "reidentify", "check", "reidentify_text", "readable", "configure"):
        assert banned not in _tool_names(mk_server(root=tmp_path))


def test_no_tool_takes_a_path_out_or_project_choice(tmp_path):
    for tool in _run(mk_server(root=tmp_path), lambda c: c.list_tools()):
        schema = getattr(tool, "input_schema", None) or tool.inputSchema
        props = set(schema.get("properties", {}))
        assert not props & {"out", "project", "detection", "strategy", "encrypt"}
        if not tool.name.endswith("_file"):
            assert "path" not in props


def test_pseudonymise_hides_the_original():
    r = _call(mk_server(), "pseudonymise", text=TEXT)
    assert not r.is_error
    out = r.content[0].text
    assert "ada@example.org" not in out and "Write to" in out


def test_detect_finds_the_email_and_stores_nothing():
    r = _call(mk_server(), "detect", text=TEXT)
    assert not r.is_error
    spans = json.loads(r.content[0].text) if r.content[0].text.startswith("[") else r.data
    assert any("EMAIL" in json.dumps(s) for s in spans)


def test_refuses_what_it_does_not_expose():
    r = _call(mk_server(), "mapping")
    assert r.is_error
    r = _call(mk_server(), "pseudonymise", text=TEXT, out="/tmp/x")
    assert r.is_error


def test_file_inside_root_works_outside_is_refused(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_text(TEXT, "utf-8")
    secret = tmp_path / "secret.txt"
    secret.write_text("ada@example.org", "utf-8")
    (root / "link.txt").symlink_to(secret)
    server = mk_server(root=root)

    ok = _call(server, "pseudonymise_file", path="a.txt")
    assert not ok.is_error and "ada@example.org" not in ok.content[0].text

    for bad in ("../secret.txt", str(secret), "link.txt", "/etc/passwd", "missing.txt"):
        r = _call(server, "pseudonymise_file", path=bad)
        assert r.is_error, bad
        r = _call(server, "detect_file", path=bad)
        assert r.is_error, bad


def test_file_size_cap(tmp_path):
    (tmp_path / "big.txt").write_text("x" * 50, "utf-8")
    r = _call(mk_server(root=tmp_path, max_file_bytes=10), "pseudonymise_file", path="big.txt")
    assert r.is_error


def test_confine_refuses_escape(tmp_path):
    with pytest.raises(PermissionError):
        confine("../x", tmp_path)


def test_bad_project_name_refused_at_build():
    with pytest.raises(ValueError):
        mk_server(project="../evil")


def test_detect_file_returns_no_original(tmp_path):
    (tmp_path / "a.txt").write_text(TEXT, "utf-8")
    r = _call(mk_server(root=tmp_path), "detect_file", path="a.txt")
    assert not r.is_error
    assert "ada@example.org" not in json.dumps(r.data) + r.content[0].text
    assert r.data and all("text" not in s and "value" not in s for s in r.data)


def test_text_size_cap_and_empty_input():
    server = mk_server(max_text_chars=10)
    assert _call(server, "pseudonymise", text="x" * 11).is_error
    assert _call(server, "detect", text="x" * 11).is_error
    ok = _call(mk_server(), "pseudonymise", text="")
    assert not ok.is_error


def test_errors_carry_no_path(tmp_path):
    r = _call(mk_server(root=tmp_path), "pseudonymise_file", path="../../etc/shadow")
    assert r.is_error
    msg = r.content[0].text
    assert "shadow" not in msg and str(tmp_path) not in msg


def test_file_cap_reads_through_one_descriptor(tmp_path):
    (tmp_path / "b.txt").write_text("x" * 50, "utf-8")
    server = mk_server(root=tmp_path, max_file_bytes=10)
    assert _call(server, "detect_file", path="b.txt").is_error
    (tmp_path / "bin.txt").write_bytes(b"\xff\xfe\x00")
    assert _call(mk_server(root=tmp_path), "pseudonymise_file", path="bin.txt").is_error
