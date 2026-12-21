"""Project a resolved service on each field read, preserving the policy's scope lookup."""

from collections.abc import Callable

from composat import ComponentKey, Reclaimable, RequirementSpec
from composat.assembly import Policy


def projecting(policy: Policy, view: Callable[[object, RequirementSpec, Reclaimable], object]) -> Policy:
    """Answer a projected requirement by building its view, and everything else as ``policy`` does.

    ``policy`` answers where a provider is looked for and which instance answers there; its ``places``
    are kept, so a rule with levels in its addresses composes with this one rather than being replaced
    by it. The provider is resolved without the projection, which is what lets ``default_rule`` refuse
    the declaration only when no rule interprets it.

    ``view`` runs on each read, so it is called again after a swap and gets the generation answering
    then. It owns the type: the framework checks what the field declared, not what the factory returned.
    What a view registers with ``effects`` is released by the reader's innermost lifetime, which is the
    same scope every other effect of that read belongs to.
    """

    def resolve(key: ComponentKey, spec: RequirementSpec, effects: Reclaimable, /) -> object:
        if spec.projection is None:
            return policy(key, spec, effects)
        raw = RequirementSpec(spec.name, spec.service, spec.extras)
        provider = policy(key, raw, effects)
        return view(provider, spec, effects)

    return Policy(resolve, policy.places)
