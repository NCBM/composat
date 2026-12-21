# composat

composat manages the lifetime of Python components. Declare what each component needs, start the
ones your application uses, and replace a running instance while its readers keep the same key.

Requires Python 3.12 or later. Run `pip install composat` or add `composat` with your preferred
package manager.

## Starting an application

```python
import asyncio

from composat import Assembly, Component, ComponentIdentity, ComponentKey, ComponentRegistry, Declaration, require


class Store(Component): ...


class Engine(Component):
    store: Store = require()


async def main() -> None:
    registry = ComponentRegistry()
    registry.declare_all((Declaration(Store), Declaration(Engine)))
    assembly = Assembly(registry)
    key = ComponentKey(ComponentIdentity.of(Engine))
    try:
        await assembly.start(key, strict=True)
        engine = assembly.instance(key)
        assert isinstance(engine, Engine)
        assert isinstance(engine.store, Store)
    finally:
        await assembly.stop(*assembly.keys())


asyncio.run(main())
```

`start` brings up `Store` before `Engine`. Each read of `engine.store` looks up the current instance.
After a successful replacement, the same engine reads the new store.

A key pairs a class identity (`module.qualname`) with an optional qualifier. Use
`Declaration(Store, instance="tenant-a")` to give a tenant its own instance.

## Changing a running deployment

| To | Use |
|---|---|
| Bring declared components up or take them down | `start`, `stop` |
| Add or withdraw declarations while running | `admit`, `evict` |
| Pause and resume service while keeping instances built | `quiesce`, `enable` |
| Put a new generation behind one key | `replace` |

Batch operations report failures per key. Pass `strict=True` to `start` to roll back the instances
that batch built and raise the original failure. See [Driving a running deployment](docs/best-practices/driving-a-running-deployment.md)
for the order of operations and [Reading through a swap](docs/best-practices/reading-through-a-swap.md)
for requests that arrive during replacement.

## Loading and reloading modules

`load_units(root)` lists the components in the modules under a directory. Your application chooses
which classes to declare and which keys to start. It also owns the event loop and any file watcher.

`UnitLoader.reload_module` loads the edited code. `UnitLoader.swap_instances` moves running instances
to that generation one key at a time. Keep state that must survive a reload outside the module.
See [Reloading a directory](docs/best-practices/reloading-a-directory.md).

## Documentation

- [Examples](examples/README.md) pair each application with its end-to-end tests.
- [Best practices](docs/best-practices/) cover component hooks and running deployments.
- [Architecture](docs/architecture.md) describes the layers and their shared guarantees.
- [Decision records](docs/adr/) explain the design choices and alternatives.
- [Changelog](CHANGELOG.md) lists changes by release.

Public docstrings are the API reference. For development, run `pdm install -G dev` and follow the
[checks](https://github.com/NCBM/composat/blob/main/.github/workflows/checks.yml).
