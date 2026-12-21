"""Project a resolved service on each field read, preserving the policy's scope lookup."""

from collections.abc import Callable

from composat import ComponentKey, Reclaimable, RequirementSpec
from composat.assembly import Policy


def projecting(policy: Policy, view: Callable[[object, RequirementSpec, Reclaimable], object]) -> Policy:
    """The view owns type checks and registers any per-read cleanup with effects."""

    def resolve(key: ComponentKey, spec: RequirementSpec, effects: Reclaimable, /) -> object:
        if spec.projection is None:
            return policy(key, spec, effects)
        raw = RequirementSpec(spec.name, spec.service, spec.extras)
        provider = policy(key, raw, effects)
        return view(provider, spec, effects)

    return Policy(resolve, policy.places)
