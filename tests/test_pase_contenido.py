"""El pase de 24 h (D-273 y D-281): la web y la API piden lo mismo, y las páginas no prometen lo que ya no hay."""
from __future__ import annotations

import itertools
import json
import re
from pathlib import Path

import pytest

from core.registry import load_registry

CONTENT = Path(__file__).resolve().parents[1] / "apps" / "web" / "content"
REGISTRY = load_registry()
SPECS = [s for s in REGISTRY.server_tools() if s.runs_on_server]
# Nombres propios: no son el plan «Pro» que se vendía antes de D-273.
NAMES = re.compile(r"\b(Logic|WMA) Pro\b")


def _choices(spec, key):
    prop = spec.options.model_json_schema()["properties"][key]
    return prop.get("enum") or ([True, False] if prop.get("type") == "boolean" else [prop.get("default")])


def test_light_when_is_the_same_rule_as_cost():
    seen = 0
    for spec in SPECS:
        if spec.cost is None:
            assert not spec.light_when, spec.slug
            continue
        keys = sorted({k for rule in spec.light_when for k in rule})
        for values in itertools.product(*(_choices(spec, k) for k in keys)):
            options = dict(zip(keys, values))
            light = any(all(options[k] in allowed for k, allowed in rule.items()) for rule in spec.light_when)
            expected = "light" if light else (spec.cost_for({}) if not keys else "heavy")
            assert spec.cost_for(options) == expected, (spec.slug, options)
            seen += 1
    assert seen > 10


def test_ai_needs_the_pass_even_if_the_task_is_light():
    """pdf-a-factura-electronica cuenta como ligera (D-161) y con la IA encendida se usaba sin pase."""
    spec = REGISTRY.require("pdf-a-factura-electronica")
    assert spec.needs_pass({"ia": True}) and not spec.needs_pass({"ia": False})
    assert all(s.needs_pass({}) for s in SPECS if s.ai is not None and s.ai.option is None)


def test_every_free_tool_stays_free():
    """Solo cambia la IA opcional: ninguna herramienta ligera sin IA pide pase."""
    for spec in SPECS:
        if spec.ai is None and not spec.needs_video and spec.cost is None:
            assert spec.needs_pass({}) == (spec.cost_class != "light"), spec.slug


@pytest.mark.parametrize("locale", ["es", "en"])
def test_content_does_not_sell_the_old_plan(locale):
    for path in sorted((CONTENT / locale).glob("*.json")):
        assert not re.search(r"\bPro\b", NAMES.sub("", path.read_text(encoding="utf-8"))), path.name


@pytest.mark.parametrize("locale,claim", [("es", r"sin cuenta|cuenta gratuita|con la gratuita|[Ll]a gratuita|sin registrarte"),
                                          ("en", r"without an account|free account|free one|without signing up|need neither an account")])
def test_pass_only_tools_do_not_promise_free_use(locale, claim):
    for spec in SPECS:
        path = CONTENT / locale / f"{spec.slug}.json"
        if not path.exists() or spec.light_when or not spec.needs_pass({k: v.default for k, v in spec.options.model_fields.items()}):
            continue
        found = re.search(claim, path.read_text(encoding="utf-8"))
        assert not found, f"{path.name}: {found.group(0)}"


def test_published_texts_do_not_mention_the_old_plan():
    from core.errors import DETAILS, MESSAGES

    registry = json.loads((CONTENT.parents[2] / "packages" / "registry" / "registry.json").read_text(encoding="utf-8"))
    for text in (json.dumps(registry, ensure_ascii=False), str(MESSAGES), str(DETAILS)):
        assert not re.search(r"(?<!WMA )\b(plan Pro|Pro plan|solo en Pro|Pro only|a Pro|to Pro)\b", text)
