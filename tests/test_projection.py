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
from composat.std.root import answering_from_the_root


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


def test_root_views_follow_swaps_and_close_independently() -> None:
    asyncio.run(check_root_views())


async def check_root_views() -> None:
    registry = ComponentRegistry()
    _ = registry.declare_all((Declaration(Store), Declaration(Reader, "a"), Declaration(Reader, "b")))
    up: dict[ComponentKey, Component] = {}

    def view(provider: object, spec: RequirementSpec, effects: Reclaimable) -> object:
        assert isinstance(provider, Store)
        values = [str(id(provider)), spec.name]
        _ = effects.put(values.clear)
        return values

    rule = projecting(answering_from_the_root(registry, up, only={Store}), view)
    assembly = Assembly(registry, up=up, rule=rule)
    root = ComponentKey(ComponentIdentity.of(Store))
    a, b = (ComponentKey(ComponentIdentity.of(Reader), name) for name in ("a", "b"))
    try:
        _ = await assembly.start(root, a, b, strict=True)
        one, two = assembly.instance(a), assembly.instance(b)
        assert isinstance(one, Reader) and isinstance(two, Reader)
        original = one.store
        assert original is two.store
        retained = two.names
        ready: asyncio.Future[list[str]] = asyncio.get_running_loop().create_future()

        async def consume(reader: Reader) -> None:
            async with open_call(a, rule):
                ready.set_result(reader.names)
                _ = await asyncio.Event().wait()

        task = asyncio.create_task(consume(one))
        short = await asyncio.wait_for(ready, 2)
        _ = task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not short and retained
        _ = await assembly.replace(root, Declaration(Store))
        assert one.store is two.store and one.store is not original
        current = two.names
        assert current != retained
        _ = await assembly.stop(a)
        assert retained and current
    finally:
        _ = await assembly.stop(*assembly.keys())
    assert not retained and not current
