"""What a projection answers through a whole application, and what it answers after a swap."""

from __future__ import annotations

import pytest

from composat import Assembly, Component, ComponentIdentity, ComponentKey, Declaration, project
from examples.projected_settings.app import Client, Settings, build
from examples.support import run


def key_of(cls: type) -> ComponentKey:
    return ComponentKey(ComponentIdentity.of(cls))


def test_a_view_is_built_on_each_read_from_the_generation_answering_then() -> None:
    async def main() -> None:
        registry, up, rule = build(region="east")
        assembly = Assembly(registry, up=up, rule=rule)

        _ = await assembly.start(key_of(Client))
        client = assembly.instance(key_of(Client))
        assert isinstance(client, Client)
        assert (client.region, client.retries) == ("east", 3)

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
    class Reader(Component):
        label: bytes = project(Settings, bytes, "label")

    async def main() -> None:
        registry, up, rule = build()
        _ = registry.declare(Reader)
        assembly = Assembly(registry, up=up, rule=rule)
        try:
            _ = await assembly.start(key_of(Reader), strict=True)
            reader = assembly.instance(key_of(Reader))
            assert isinstance(reader, Reader)
            with pytest.raises(ValueError, match="label asks for an unsupported view"):
                _ = reader.label
        finally:
            _ = await assembly.stop(*assembly.keys())

    run(main())
