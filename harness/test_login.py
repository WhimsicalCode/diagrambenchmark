"""Saving and removing a token in the private env file keeps every other line."""

from harness import claude, login


def test_set_env_replaces_and_removes(tmp_path, monkeypatch):
    monkeypatch.setattr(login, "PRIVATE_DIR", tmp_path)
    monkeypatch.setattr(claude, "PRIVATE_DIR", tmp_path)
    (tmp_path / "env").write_text("ANTHROPIC_API_KEY_DIAGRAM_AGENT=sk-1\nMCP_TOKEN_X=old\n")
    login.set_env("MCP_TOKEN_X", "new")
    assert (tmp_path / "env").read_text() == "ANTHROPIC_API_KEY_DIAGRAM_AGENT=sk-1\nMCP_TOKEN_X=new\n"
    login.set_env("MCP_TOKEN_X", None)
    assert (tmp_path / "env").read_text() == "ANTHROPIC_API_KEY_DIAGRAM_AGENT=sk-1\n"
    assert oct((tmp_path / "env").stat().st_mode)[-3:] == "600"
