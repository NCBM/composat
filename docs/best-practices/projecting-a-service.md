# Projecting a service

The client in [projected_settings](../../examples/projected_settings/app.py) reads two settings from
one component. The region is a string and the retry count is an integer. Declare each field with the
type the client reads and the name the settings service knows it by:

```python
from composat import Component, project


class Client(Component):
    region = project(Settings, str, "region")
    retries = project(Settings, int, "retries")
```

Use `settings: Settings = require()` when the client needs the instance itself. Both declarations
bring up `Settings` with the client ([ADR 0009](../adr/0009-a-requirement-may-project-a-service.md)).

## Give the assembly a rule for the fields

The application supplies a function that takes a value out of the current instance. Check the
provider, the requested type and the setting name together. Raise at the field if they disagree:
that gives the caller the name of the setting while it is still at hand.

```python
from composat import Assembly, Reclaimable, RequirementSpec, default_rule
from composat.std.projection import projecting


def view(provider: object, spec: RequirementSpec, effects: Reclaimable) -> object:
    if isinstance(provider, Settings):
        if spec.projection is str and spec.extras == ("region",):
            return provider.region
        if spec.projection is int and spec.extras == ("retries",):
            return provider.retries
    raise ValueError(f"unsupported setting for {spec.name}: {spec.extras}")


up = {}
rule = projecting(default_rule(registry, up), view)
assembly = Assembly(registry, up=up, rule=rule)
```

Pass the same `up` table to the policy and the assembly. If the deployment already uses
`answering_from_the_root`, wrap that policy instead. The assembly will look for `Settings` in the
same places it would for a plain requirement. With the default rule alone, reading `client.region`
raises `ValueError` once the provider is available.

## Decide how long to keep the answer

Each read calls `view` again. If `Settings` is replaced between two reads, the client can get the
old region and the new retry count. When the pair has to agree, project a single snapshot holding
both values and read it once. See [Reading through a swap](reading-through-a-swap.md) for the case
where the new instance is still coming up.

A snapshot of two values needs no cleanup. For a cursor, register `effects.put(cursor.close)` as
soon as it opens. Read the field once and use that cursor throughout the operation. Inside
`open_call` the cursor closes when the call ends. Outside a call it belongs to the reader's current
[epoch](../adr/0006-effects-belong-to-the-innermost-lifetime.md).

Registering cleanup does not keep the provider alive. If a cursor needs its connection until it
closes, have the provider track outstanding cursors and wait for them in `drain`. See
[Writing a component that gets replaced](writing-a-component-that-gets-replaced.md).
