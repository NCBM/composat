"""Run with pdm run python examples/projected_settings.py."""

import asyncio
from typing import final

from composat import (
    Assembly,
    Component,
    ComponentIdentity,
    ComponentKey,
    ComponentRegistry,
    Declaration,
    Reclaimable,
    RequirementSpec,
    default_rule,
    project,
)
from composat.std.projection import projecting


class Settings(Component):
    region: str = "west"


@final
class Client(Component):
    region = project(Settings, str, "region")


def view(provider: object, spec: RequirementSpec, _effects: Reclaimable) -> object:
    if isinstance(provider, Settings) and spec.projection is str and spec.extras == ("region",):
        return provider.region
    raise ValueError(spec)


async def main() -> None:
    registry = ComponentRegistry()
    _ = registry.declare_all((Declaration(Settings), Declaration(Client)))
    up: dict[ComponentKey, Component] = {}
    assembly = Assembly(registry, up=up, rule=projecting(default_rule(registry, up), view))
    key = ComponentKey(ComponentIdentity.of(Client))
    try:
        _ = await assembly.start(key, strict=True)
        client = assembly.instance(key)
        assert isinstance(client, Client)
        assert client.region == "west"
    finally:
        _ = await assembly.stop(*assembly.keys())


if __name__ == "__main__":
    asyncio.run(main())
