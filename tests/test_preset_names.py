"""The preset policies and the strategies are named in one place each, below the verbs."""

import ast
from pathlib import Path

import pytest

import nyms
from nyms import policy, settings, tools

SOURCES = sorted(Path(nyms.__file__).parent.glob("*.py"))


def test_the_verbs_offer_the_names_of_the_layers_below():
    assert tools.POLICIES is policy.POLICIES
    assert tools.STRATEGIES is settings.STRATEGIES


@pytest.mark.parametrize("name", ["POLICIES", "STRATEGIES"])
def test_each_list_is_written_once(name):
    written = [
        source.name
        for source in SOURCES
        for node in ast.walk(ast.parse(source.read_text("utf-8")))
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(target, ast.Name) and target.id == name
    ]
    assert len(written) == 1, written


def test_the_settings_do_not_import_the_verbs():
    tree = ast.parse(Path(settings.__file__).read_text("utf-8"))
    imported = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            imported |= {n.module, *(f"{n.module}.{a.name}" for a in n.names)}
        elif isinstance(n, ast.Import):
            imported |= {a.name for a in n.names}
    assert "nyms.tools" not in imported


@pytest.mark.parametrize("name", ["default", "identifiers", "narrative", "strict"])
def test_a_preset_is_the_policy_of_that_name(name):
    assert policy.POLICIES[name]().name == name


@pytest.mark.parametrize(
    "name", ["counter", "keyed-hash", "keyed-words", "random-words"]
)
def test_every_strategy_can_be_made(name):
    assert name in settings.STRATEGIES
    assert settings.make_strategy(name, lambda: b"k" * 32)
