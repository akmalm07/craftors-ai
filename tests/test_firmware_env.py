import subprocess

from craftors import firmware_gen

SECRETS = {"OPENAI_API_KEY": "sk-test", "STRIPE_SECRET_KEY": "sk_test", "DATABASE_URL": "postgresql://u:p@db/x",
           "PLATFORMIO_AUTH_TOKEN": "token"}


def captured_envs(monkeypatch, tmp_path):
    for key, value in SECRETS.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("PATH", "/usr/bin")
    seen = []

    def fake_run(args, **kwargs):
        seen.append(kwargs.get("env"))
        return subprocess.CompletedProcess(args, 1, "", "")

    monkeypatch.setattr(firmware_gen.subprocess, "run", fake_run)
    firmware_gen.run(["g++", "--version"], tmp_path)
    firmware_gen.target_build(["pio"], tmp_path, [])
    return seen


def test_build_subprocesses_get_no_credentials(monkeypatch, tmp_path):
    envs = captured_envs(monkeypatch, tmp_path)
    assert len(envs) == 2
    for env in envs:
        assert env is not None, "a build subprocess inherited the whole worker environment"
        assert not set(SECRETS) & set(env)
        assert env["PATH"] == "/usr/bin"
    assert "PLATFORMIO_BUILD_CACHE_DIR" in envs[1]
