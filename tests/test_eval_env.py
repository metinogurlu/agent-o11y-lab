from agent_o11y_lab.evals import lab_env


def test_lab_env_does_not_inherit_host_claude_variables(monkeypatch):
    monkeypatch.setenv("LITELLM_MASTER_KEY", "test-key")
    monkeypatch.setenv("CLAUDE_CODE_MESSAGING_TOKEN", "host-token")
    monkeypatch.setenv("OTEL_HOST_ONLY", "host")

    env = lab_env("qwen3.6-35b-a3b", "abc")

    assert "CLAUDE_CODE_MESSAGING_TOKEN" not in env
    assert "OTEL_HOST_ONLY" not in env
    assert env["CLAUDE_CODE_EFFORT_LEVEL"] == "medium"
