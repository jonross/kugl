"""
Tests for command-line options.
"""

import re
import sqlite3
from argparse import ArgumentParser

import pytest

from kugl.impl.config import Settings
from kugl.impl.engine import CHECK, ALWAYS_UPDATE, NEVER_UPDATE
from kugl.main import main1, parse_args
from kugl.util import KuglError, Age, kugl_home, kugl_cache


@pytest.mark.parametrize("age, expected", [(0, "0s"), (70, "1m10s")])
def test_cache_age_notification(test_home, capsys, age, expected):
    cached = (kugl_cache() / "kubernetes" / "nocontext").prep() / "default.nodes.json"
    cached.write_text('{"items": []}')
    cached.set_age(Age(age))
    query = "select count(*) from nodes"

    main1(["-c", query])
    assert capsys.readouterr().err == f"(Data may be up to {expected} old.)\n"

    main1(["-c", "-r", query])
    assert capsys.readouterr().err == ""


def test_enforce_cache_option(test_home):
    with pytest.raises(KuglError, match="Cannot use both -c/--cache and -u/--update"):
        main1(["-c", "-u", "select 1"])


def test_enforce_cache_option_via_shortcut(test_home, capsys):
    kugl_home().prep().joinpath("init.yaml").write_text("""
        shortcuts:
          - name: foo
            args:
              - -u
              - "select 1"
    """)
    with pytest.raises(KuglError, match="Cannot use both -c/--cache and -u/--update"):
        main1(["-c", "foo"])


def test_enforce_one_namespace_option(test_home):
    with pytest.raises(KuglError, match="Cannot use both -a/--all and -n/--namespace"):
        main1(["-a", "-n", "x", "select * from pods"])


def test_no_such_table(test_home):
    with pytest.raises(sqlite3.OperationalError, match=re.escape("no such table: foo")):
        main1(["select * from foo"])


def test_unknown_shortcut(test_home):
    with pytest.raises(KuglError, match="No shortcut named 'foo'"):
        main1(["foo"])


def test_missing_query(test_home):
    with pytest.raises(KuglError, match="Missing sql query"):
        main1([])


def test_unknown_option(test_home, capsys):
    with pytest.raises(SystemExit):
        main1(["--badoption", "select 1"])
    assert "unrecognized arguments: --badoption" in capsys.readouterr().err


def test_unknown_option_in_shortcut(test_home, capsys):
    kugl_home().prep().joinpath("init.yaml").write_text("""
        shortcuts:
          foo:
          - --badoption
          - "select * from pods"
    """)
    with pytest.raises(SystemExit):
        main1(["-a", "foo"])
    assert "unrecognized arguments: --badoption" in capsys.readouterr().err


def test_no_headers(test_home, capsys):
    main1(["-H", "select 1, 2"])
    out, _ = capsys.readouterr()
    # FIXME: Not sure why the output format is different with no headers...
    assert out == "1  2\n"


@pytest.mark.parametrize(
    "argv,expected_flag,age,reckless,error",
    [
        (["-u", "select 1"], ALWAYS_UPDATE, Age(120), False, None),
        (["-t", "5", "select 1"], CHECK, Age(5), False, None),
        (["-c", "-r", "select 1"], NEVER_UPDATE, Age(120), True, None),
        (
            ["-c", "-u", "select 1"],
            None,
            None,
            None,
            "Cannot use both -c/--cache and -u/--update",
        ),
    ],
)
def test_parse_args(test_home, argv, expected_flag, age, reckless, error):
    """Verify correct values received for -u, -t, -c, -r options"""
    ap = ArgumentParser()
    settings = Settings()
    if error:
        with pytest.raises(KuglError, match=error):
            parse_args(argv, ap, settings)
    else:
        args, actual_flag = parse_args(argv, ap, settings)
        assert actual_flag == expected_flag
        assert settings.cache_timeout == age
        assert settings.reckless == reckless


def test_init_command(test_home, capsys):
    """Verify 'kugl init' creates ~/.kugl/kubernetes.yaml with recommended config"""
    kubernetes_yaml = kugl_home() / "kubernetes.yaml"
    assert not kubernetes_yaml.exists()

    main1(["init"])
    out, _ = capsys.readouterr()

    assert kubernetes_yaml.exists()
    assert f"Created {kubernetes_yaml}" in out

    content = kubernetes_yaml.read_text()
    assert "extend:" in content
    assert "table: nodes" in content
    assert "name: instance_type" in content
    assert "node.kubernetes.io/instance-type" in content
    assert "beta.kubernetes.io/instance-type" in content


def test_init_command_already_exists(test_home):
    """Verify 'kugl init' fails if kubernetes.yaml already exists"""
    kubernetes_yaml = kugl_home() / "kubernetes.yaml"
    kubernetes_yaml.parent.mkdir(exist_ok=True)
    kubernetes_yaml.write_text("existing content")

    with pytest.raises(KuglError, match="already exists"):
        main1(["init"])
