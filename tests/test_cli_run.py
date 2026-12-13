"""Regressao: `te run "<cmd>"` (um unico argumento entre aspas) deve rodar o comando."""
from token_economy import cli


def test_run_single_quoted_argument(tmp_path, capsysbinary):
    rc = cli.main(["--agent-dir", str(tmp_path), "run", "echo ok"])
    assert rc == 0
    assert b"ok" in capsysbinary.readouterr().out


def test_run_multiple_arguments(tmp_path, capsysbinary):
    rc = cli.main(["--agent-dir", str(tmp_path), "run", "--", "echo", "ok"])
    assert rc == 0
    assert b"ok" in capsysbinary.readouterr().out
