# 9. A requirement may project a service

**Status**: accepted, 2026-12-21.

## Context

A client reads its region and its retry count from `Settings`. The two fields have different
types, but starting the client takes one dependency: the instance that holds both settings.

## Decision

Keep the service and the field type separate. `project(Settings, str, "region")` names `Settings`
to the registry and `str` to the rule that answers the read. The deployment decides how to take
that value out of the instance. The default rule refuses an explicit projection with `ValueError`.

## Consequences

- Both fields put the same edge in the graph. The policy that finds the provider still decides
  which instance answers at the reader's address ([ADR 0003](0003-a-key-is-an-address.md)).
- Each read runs the view function. Its author is responsible for returning the declared type.
  Any cleanup it registers belongs to the scope of the read
  ([ADR 0006](0006-effects-belong-to-the-innermost-lifetime.md)).

## Alternatives considered

- **Bind by field type.** A `str` could come from any number of services. Binding by a parameterised
  type would also make the identity of its arguments matter across module reloads.
- **Give each view a component.** A component is useful when the view has a lifetime of its own.
  A region string would cost the deployment an extra declaration just to read a setting.
- **Remember the answer on the reader.** A reader can outlive several generations of `Settings`.
  Remembering the first answer would hide subsequent changes from that reader.
