"""One service, two views: a region string and a retry count read out of the same instance.

The provider is declared once and started once. Each reader asks for the one thing it uses, and the
rule built here is what turns the instance into that thing; the dependency graph only ever sees
`Settings`.
"""

from __future__ import annotations

from typing import final

from composat import (
    Component,
    ComponentKey,
    ComponentRegistry,
    Declaration,
    Reclaimable,
    RequirementSpec,
    default_rule,
    project,
)
from composat.assembly import Policy
from composat.std.projection import projecting


@final
class Settings(Component):
    """The provider: one instance, whatever its readers take out of it."""

    def __init__(self, region: str = "west", retries: int = 3) -> None:
        super().__init__()
        self.region: str = region
        self.retries: int = retries


@final
class Client(Component):
    """Two fields, two types, one provider."""

    region = project(Settings, str, "region")
    retries = project(Settings, int, "retries")


def view(provider: object, spec: RequirementSpec, _effects: Reclaimable) -> object:
    """Answer the views this deployment declares, and refuse the rest by name."""
    if not isinstance(provider, Settings):
        raise ValueError(f"{spec.name} asks {type(provider).__name__} for a view")
    if spec.projection is str and spec.extras == ("region",):
        return provider.region
    if spec.projection is int and spec.extras == ("retries",):
        return provider.retries
    raise ValueError(f"{spec.name} asks for an unsupported view: {spec.projection} {spec.extras}")


def build(region: str = "west", retries: int = 3) -> tuple[ComponentRegistry, dict[ComponentKey, Component], Policy]:
    """A registry holding both components, and the rule that interprets their projections."""
    registry = ComponentRegistry()
    _ = registry.declare_all(
        (
            Declaration(Settings, args=(region, retries)),
            Declaration(Client),
        )
    )
    up: dict[ComponentKey, Component] = {}
    return registry, up, projecting(default_rule(registry, up), view)
