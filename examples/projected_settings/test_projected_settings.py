"""What a projection answers through a whole application, and what it answers after a swap."""

from __future__ import annotations

import pytest

from composat import Assembly, ComponentIdentity, ComponentKey, Declaration, RequirementSpec
from composat.scope import EffectScope
from examples.projected_settings.app import Client, Settings, build, view
from examples.support import run


def key_of(cls: type) -> ComponentKey:
    return ComponentKey(ComponentIdentity.of(cls))


def test_two_views_of_one_instance_are_one_edge_and_one_instance() -> None:
    async def main() -> None:
        registry, up, rule = build(region="east", retries=5)
        assembly = Assembly(registry, up=up, rule=rule)

        _ = await assembly.start(key_of(Client))
        client = assembly.instance(key_of(Client))
        assert isinstance(client, Client)

        settings = assembly.instance(key_of(Settings))
        assert isinstance(settings, Settings)
        assert client.region == "east"
        assert client.retries == 5

    run(main())


def test_a_view_is_built_on_each_read_from_the_generation_answering_then() -> None:
    async def main() -> None:
        registry, up, rule = build(region="east")
        assembly = Assembly(registry, up=up, rule=rule)

        _ = await assembly.start(key_of(Client))
        client = assembly.instance(key_of(Client))
        assert isinstance(client, Client)
        assert client.region == "east"

        _ = await assembly.replace(key_of(Settings), Declaration(Settings, args=("north", 7)))
        assert client.region == "north"
        assert client.retries == 7

    run(main())


def test_a_declaration_with_no_rule_reading_it_is_refused_at_the_field() -> None:
    async def main() -> None:
        registry, up, _rule = build()
        assembly = Assembly(registry, up=up)

        _ = await assembly.start(key_of(Client))
        client = assembly.instance(key_of(Client))
        assert isinstance(client, Client)

        with pytest.raises(ValueError, match="region requires a projection rule"):
            _ = client.region

    run(main())


def test_a_view_the_rule_does_not_support_is_refused_by_name() -> None:
    spec = RequirementSpec("label", Settings, ("label",), bytes)

    with pytest.raises(ValueError, match="unsupported view"):
        _ = view(Settings(), spec, EffectScope())
