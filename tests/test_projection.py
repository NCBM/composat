import asyncio
from typing import Annotated, cast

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
    open_call,
    require,
)
from composat.std.projection import projecting


class Store(Component): ...


class Reader(Component):
    store: Store = require()
    names: Annotated[list[str], "names"] = cast("list[str]", cast("object", require(Store)))


def test_projection() -> None:
    asyncio.run(check_projection())


async def check_projection() -> None:
    registry = ComponentRegistry()
    _ = registry.declare_all((Declaration(Store), Declaration(Reader)))
    up: dict[ComponentKey, Component] = {}
    released: list[object] = []

    def view(provider: object, spec: RequirementSpec, effects: Reclaimable) -> object:
        assert spec.projection == list[str]
        _ = effects.put(lambda: released.append(provider))
        return list(spec.extras)

    assembly = Assembly(registry, up=up, rule=projecting(default_rule(registry, up), view))
    key = ComponentKey(ComponentIdentity.of(Reader))
    try:
        _ = await assembly.start(key, strict=True)
        reader = assembly.instance(key)
        assert isinstance(reader, Reader)
        store = reader.store
        assert reader.names == ["names"]
        assert not released
    finally:
        _ = await assembly.stop(*assembly.keys())
    assert released == [store]


def test_live_reads_follow_replacement_but_cleanup_follows_the_reader() -> None:
    asyncio.run(check_lifetimes())


async def check_lifetimes() -> None:
    registry = ComponentRegistry()
    _ = registry.declare_all((Declaration(Store), Declaration(Reader)))
    up: dict[ComponentKey, Component] = {}
    released: list[object] = []

    def view(provider: object, spec: RequirementSpec, effects: Reclaimable) -> object:
        _ = effects.put(lambda: released.append(provider))
        return list(spec.extras)

    rule = projecting(default_rule(registry, up), view)
    assembly = Assembly(registry, up=up, rule=rule)
    key = ComponentKey(ComponentIdentity.of(Reader))
    store_key = ComponentKey(ComponentIdentity.of(Store))
    try:
        _ = await assembly.start(key, strict=True)
        reader = assembly.instance(key)
        assert isinstance(reader, Reader)
        old = reader.store
        outside = reader.names
        async with open_call(key, rule):
            first = reader.names
            assert first is not outside
            _ = await assembly.replace(store_key, Declaration(Store))
            new = reader.store
            assert new is not old
            assert reader.names is not first
            assert not released
        assert released.count(old) == released.count(new) == 1
    finally:
        _ = await assembly.stop(*assembly.keys())
    assert released.count(old) == 2
    assert released.count(new) == 1
