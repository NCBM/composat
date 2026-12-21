import asyncio
from typing import Annotated, assert_type, final

import pytest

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
    project,
    require,
    requirements_of,
)
from composat.std.projection import projecting


class Store(Component): ...


@final
class Reader(Component):
    store: Store = require()
    names = project(Store, list[str], "names")


def test_projection_annotations() -> None:
    class Combined(Component):
        items: Annotated[list[str], "second"] = project(Store, list[str], "first")

    assert requirements_of(Combined)[0].extras == ("first", "second")

    def conflict() -> None:
        class Conflict(Component):
            items: object = project(Store, list[str])

        _ = requirements_of(Conflict)

    with pytest.raises(ValueError, match="conflicting projection"):
        conflict()


def test_default_policy_requires_a_projection_rule() -> None:
    asyncio.run(check_missing_rule())


async def check_missing_rule() -> None:
    registry = ComponentRegistry()
    _ = registry.declare_all((Declaration(Store), Declaration(Reader)))
    assembly = Assembly(registry, up={})
    key = ComponentKey(ComponentIdentity.of(Reader))
    try:
        _ = await assembly.start(key, strict=True)
        reader = assembly.instance(key)
        assert isinstance(reader, Reader)
        assert reader.store is assembly.instance(ComponentKey(ComponentIdentity.of(Store)))
        with pytest.raises(ValueError, match="names requires a projection rule"):
            _ = reader.names
    finally:
        _ = await assembly.stop(*assembly.keys())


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
        assert assert_type(reader.names, list[str]) == ["names"]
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


def test_failed_projection_can_be_retried_within_a_call() -> None:
    asyncio.run(check_retry())


async def check_retry() -> None:
    registry = ComponentRegistry()
    _ = registry.declare_all((Declaration(Store), Declaration(Reader)))
    up: dict[ComponentKey, Component] = {}
    attempts: list[int] = []
    released: list[int] = []

    def view(_provider: object, spec: RequirementSpec, effects: Reclaimable) -> object:
        attempt = len(attempts)
        attempts.append(attempt)
        _ = effects.put(lambda: released.append(attempt))
        if attempt == 0:
            raise ValueError("view unavailable")
        return list(spec.extras)

    rule = projecting(default_rule(registry, up), view)
    assembly = Assembly(registry, up=up, rule=rule)
    key = ComponentKey(ComponentIdentity.of(Reader))
    try:
        _ = await assembly.start(key, strict=True)
        reader = assembly.instance(key)
        assert isinstance(reader, Reader)

        async def consume(reader: Reader) -> None:
            async with open_call(key, rule):
                with pytest.raises(ValueError, match="view unavailable"):
                    _ = reader.names
                assert assert_type(reader.names, list[str]) == ["names"]
                raise RuntimeError("consumer failed")

        with pytest.raises(RuntimeError, match="consumer failed"):
            await consume(reader)
        assert sorted(released) == [0, 1]
    finally:
        _ = await assembly.stop(*assembly.keys())
    assert sorted(released) == [0, 1]
