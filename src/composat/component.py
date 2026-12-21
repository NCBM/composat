"""The component base: an identity, the fields it declares, and the hooks it answers.

A component is business methods. The framework reads three things off the class:

* **the identity** — the class's own path, from :class:`~composat.identity.ComponentIdentity`;
* **requirements** — the fields the class body hands to :func:`require`, whose descriptor is what
  answers a read with the instance the field asks for;
* **capabilities** — the hooks the type writes, which is what the state machine drives.

Everything else an instance carries is the application's: an annotated plain resource, an attribute
with no annotation, a private cache. A field is a requirement because the class body said so, not
because of what its annotation looks like; the annotation says what the field reads as, which is how
a checker keeps up with both halves.

What the framework *does* to a component is a function in this module rather than a method on it:
:func:`requirements_of` and :func:`capabilities_of` read a type, :func:`attach`, :func:`read` and
:func:`reopen_epoch` act on an instance. An operation an application must not be able to replace is
not offered to it as a member.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, ClassVar, Protocol, cast, final, get_args, get_origin, get_type_hints

from .context import current_or_none
from .errors import UnboundRequirementError
from .identity import ComponentKey
from .scope import EffectScope, Reclaimable
from .spec import RequirementSpec
from .state import ComponentStateControl


class RequirementResolver(Protocol):
    """How one requirement becomes an instance: the caller's rule, read off a key and a requirement.

    The key is the *asker*'s own, not a call's: a field is read from inside a hook, outside the call
    level. The requirement is the whole record rather than just its service, so an implementation that
    understands its ``extras`` acts on them, and one that ignores them resolves by key alone.

    ``effects`` is the scope the resolution is made on behalf of, which lets a resolver hand back
    something with a lifetime shorter than the assembly's: what it builds for this reader alone is
    registered there and released when that scope closes. A resolver answering from the assembly's
    instances registers nothing and passes it through, so one seam covers both kinds of answer.
    """

    def __call__(self, key: ComponentKey, requirement: RequirementSpec, effects: Reclaimable, /) -> object:
        """The instance answering ``requirement`` for ``key``."""
        ...


@final
@dataclass(frozen=True, slots=True)
class Binding:
    """Where one instance's requirements are read from: the key it answers at, and the rule it asks.

    Written by :func:`attach` before ``load``, read by :func:`read`. It is a value rather than two
    attributes on the instance so that the pair cannot be half-written, and public so that a hook can
    say which tenant it is serving without the framework keeping a second copy somewhere.
    """

    key: ComponentKey
    rule: RequirementResolver


LIFECYCLE_HOOKS = ("load", "unload", "reload", "enable", "disable", "drain")
"""The hooks the state machine drives, in the order they are reported.

The base declares all six, which gives ``@override`` something to check against and makes driving an
unwritten hook an ordinary no-op.
"""


class _Bound:
    """The attribute a requirement is read as: a live resolution, never a stored instance.

    ``require()`` returns one, so the class body is what installs it: the field exists as an ordinary
    assignment, which is what a checker reads, and *is* the descriptor, which is what a read goes
    through. What the class body cannot say is the name, or the annotation the marker sits under, so
    :meth:`settle` fills in the record once the class exists — and a marker nobody settled, set on a
    finished class rather than written in its body, is refused rather than read as a second answer.

    Reading goes through :func:`read`, so a replaced provider is visible to the reader with nothing
    refreshed. Off the class it answers with the requirement itself, which is how a tool asks what a
    field declares.

    Assigning raises: the resolver owns the answer, and a stored copy would be a second answer that
    silently disagrees with the first.
    """

    #: The contract given at the declaration site, when one was: ``require(Store)`` instead of
    #: ``require()``. It is what the annotation has to agree with, and not a second source of truth.
    contract: type[object] | None

    #: The requirement as the registry and the assembly read it; ``None`` until the class is settled.
    spec: RequirementSpec | None = None

    def __init__(
        self, contract: type[object] | None = None, *, view: object = None, metadata: tuple[object, ...] = ()
    ) -> None:
        self.view: object = view
        self.metadata: tuple[object, ...] = metadata
        self.contract = contract

    def settle(self, name: str, annotation: object, owner: type[object]) -> RequirementSpec:
        """Record what the field this marker was written as asks for.

        The name is the field's own, beside the marker; the annotation is read for what the field
        reads as. Two markers are refused rather than recorded: one whose contract at the declaration
        site the annotation disagrees with, since one of the two is then wrong, and one whose
        annotation names nothing a requirement could ever be answered by.
        """
        peeled, extras = _unwrap(annotation)
        if self.view is not None:
            if peeled is not None and peeled != self.view:
                raise ValueError(f"{owner.__qualname__}.{name} has a conflicting projection type")
            if self.contract is None:
                raise ValueError("a projection needs a service")
            self.spec = RequirementSpec(
                name, self.contract, self.metadata + extras, self.view, explicit_projection=True
            )
            return self.spec
        named = _is_contract(peeled)
        if self.contract is not None and named is not None and named is not self.contract:
            asked, said = self.contract.__qualname__, named.__qualname__
            raise ValueError(f"{owner.__qualname__}.{name} is declared for {asked} and annotated {said}")
        contract = self.contract if self.contract is not None else named
        if contract is None:
            where = "names no contract" if annotation is None else "names something that is not a contract"
            raise ValueError(f"{owner.__qualname__}.{name} is a requirement whose annotation {where}")
        projection = None if peeled is contract else peeled
        self.spec = RequirementSpec(name, contract, extras, projection)
        return self.spec

    def __get__(self, instance: Component | None, owner: type[object] | None = None) -> object:
        if self.spec is None and instance is None and owner is not None:
            self._settle_on(owner)
        if self.spec is None:
            where = "a class" if owner is None else owner.__qualname__
            raise ValueError(f"{where} was handed a requirement after it was made: declare it in the class body")
        if instance is None:
            return self.spec
        return read(instance, self.spec)

    def _settle_on(self, owner: type[object]) -> None:
        """Settle the class whose body wrote this marker, so a class-level read answers what a settled
        field answers.

        A read off the class is the ask a tool makes to see what a field declares, and it settles a
        class the same way :meth:`_requirements_of` does. A marker no class in ``owner``'s MRO wrote was
        installed on a finished class, so it is left unsettled for the refusal below to name.
        """
        for klass in owner.__mro__:
            if any(value is self for value in _own_fields(klass).values()):
                _ = cast("type[Component]", klass)._requirements_of()  # pyright: ignore[reportPrivateUsage]
                return

    def __set__(self, instance: Component, value: object) -> None:
        field = "this field" if self.spec is None else self.spec.name
        raise AttributeError(f"{field} resolves to the instance that answers it, and is not assignable")


def project[T](service: type[object], view: type[T], /, *metadata: object) -> T:
    """Declare a field read as a view of ``service``, built by whatever rule interprets projections.

    ``region = project(Settings, str, "region")`` asks for ``Settings`` and reads back a ``str``. The
    dependency graph sees only ``Settings``, so several views of one service are one edge and one
    instance; ``view`` says what the field reads as, and is not a contract anything is bound to.

    ``metadata`` is what the view is asked for, written before any ``Annotated`` metadata, which
    follows it. Answers are built on each read by a rule that interprets projections
    (``composat.std.projection.projecting``); the default rule refuses one, because a provider handed
    back where a view was declared is a wrong answer the framework can see coming.
    """
    if _is_contract(service) is None:
        raise ValueError("a projection needs a component or protocol")
    return cast("T", _Bound(service, view=view, metadata=metadata))


def require[T](contract: type[T] | None = None) -> T:
    """Declare a field a requirement: the framework answers it, and reading the field is how.

    ``store: Store = require()`` is the whole spelling. Being an assignment in the class body, the
    field counts as initialized to a checker, so a requirement does not look like an instance variable
    nothing ever sets.

    ``contract`` is the optional half, for a checker that will not infer a return type from the
    annotation the call is written under: ``store: Store = require(Store)`` reads the same, and the
    two disagreeing is refused. Written without the annotation it is still a complete declaration, and
    the field still reads as ``Store`` — what is lost is a checker's willingness to accept a class
    attribute nobody annotated.

    The contract need not be in scope while the class is being made, because no annotation is read
    then either: a class defined further down the module declares its requirement the same way, and
    settling waits for the field's first ask. A name that never exists at run time — an import written
    under ``TYPE_CHECKING`` — is not covered: the annotation is read from the module's own globals, so
    the first ask reports the ``NameError`` instead.
    """
    return cast("T", _Bound(contract))


def _unwrap(annotation: object) -> tuple[object, tuple[object, ...]]:
    """``annotation`` split into what it names and the metadata its ``Annotated`` layers carry.

    One walk answers both halves: the layers nest outermost first, so the metadata comes out in that
    order and the value left at the bottom is the one a requirement is answered by. An annotation
    with no layer is its own value and carries nothing.
    """
    current = annotation
    found: list[object] = []
    while get_origin(current) is Annotated:
        args = get_args(current)
        found.extend(args[1:])
        current = cast("object", args[0])
    return current, tuple(found)


def _is_contract(peeled: object) -> type[object] | None:
    """The contract ``peeled`` names, or ``None`` when it names an ordinary value.

    This is the check a *marked* field goes through, not what finds the marked fields: the class body
    said which fields are requirements, and this decides whether what each one is annotated with can
    answer for it. A :class:`Component` subclass or a ``Protocol`` is a contract, and the registry
    draws an edge for it; anything else — ``list[str]``, a plain resource type — is an ordinary value,
    which a requirement cannot ask for.
    """
    if not isinstance(peeled, type):
        return None
    klass = cast("type[object]", peeled)
    if not (issubclass(klass, Component) or bool(getattr(klass, "_is_protocol", False))):
        return None
    return klass


def _resolved_annotations(cls: type[object]) -> dict[str, object]:
    """Every annotation ``cls`` and its bases declare, by name, bases first, evaluated.

    ``include_extras`` is on purpose: the ``Annotated`` metadata is where a requirement's extras
    live. An unresolvable name is an error rather than a field quietly read as ordinary, and the two
    cases behind it read differently. A class not defined yet is a forward reference, retried at the
    first ask. A component declared inside a function whose annotation names a sibling declared there
    is the other: the strings evaluate against the module, where that local name is absent, so the
    message names the fix — declare the component at module level.
    """
    try:
        return get_type_hints(cls, include_extras=True)
    except NameError as error:
        if "<locals>" not in cls.__qualname__:
            raise
        where = f"{cls.__qualname__} names {error.name!r} in an annotation it cannot resolve"
        raise NameError(f"{where}: declare the component at module level, so the name is reachable") from error


def _own_fields(cls: type[object]) -> dict[str, object]:
    """What ``cls``'s own body holds, whatever it holds: its class dict, in written order.

    ``vars`` is typed as holding ``Any``, and a class body may hold anything: a method, an
    annotation's default, a marker. Naming the copy is what lets a marker be found by ``isinstance``
    rather than by trusting the dict it came out of.
    """
    return cast("dict[str, object]", dict(vars(cls)))


def _unsettled(value: object) -> bool:
    """Whether ``value`` is a requirement marker no class has read yet."""
    return isinstance(value, _Bound) and value.spec is None


class Component:
    """A component: business methods, plus the declarations the framework reads.

    A component is a plain class, and its identity is the path it was written at — the module and the
    qualified name there — which is what a reload keeps while replacing the class object. The class
    declares the six lifecycle hooks, and answers nothing for any of them until a type writes its own:
    a component that writes none is one nothing drives.
    """

    #: The requirements this type declares, once settled; ``None`` until then. The map is complete
    #: for the class — what it inherited, then what its own body declared — so a subclass answers for
    #: both without walking anything.
    _declared: ClassVar[dict[str, RequirementSpec] | None] = None

    #: The markers the class body wrote, recorded only when settling had to wait for a name defined
    #: further down the module; the first ask settles these and no marker added since.
    _deferred: ClassVar[tuple[str, ...] | None] = None

    effect_scope: EffectScope

    #: Where this instance is in its lifecycle, and the lock its moves run under. One per instance,
    #: and read-only from outside: the manager is what drives it, through the writer the control
    #: hands out for as long as it holds the lock.
    state: ComponentStateControl

    #: Where this instance's requirements are read from, written by :func:`attach` before ``load``.
    #: ``None`` until then, which is what :func:`read` reports as an unbound requirement.
    binding: Binding | None = None

    def __init_subclass__(cls, **kwargs: object) -> None:
        """Settle the requirements now, when every name they are written under already resolves.

        Settling here keeps a read from changing the shape of the class: a checker, ``hasattr`` and
        ``dir()`` all see the same class they saw when it was made.

        An annotation naming a class defined further down the module does not resolve while its own
        class is still being built, and Python allows that forward reference. Such a class stays
        unsettled, and what its body wrote is recorded here: the first ask settles those markers once
        the module has finished, and a marker installed after that is refused rather than mistaken for
        one of them.
        """
        super().__init_subclass__(**kwargs)
        try:
            cls._classify()
        except NameError:
            # A forward reference. It resolves at the first ask, or fails loudly there.
            cls._deferred = tuple(name for name, value in _own_fields(cls).items() if isinstance(value, _Bound))

    def __init__(self) -> None:
        # An instance is born inside an epoch rather than acquiring one on ``load``.
        self.effect_scope = EffectScope()
        self.state = ComponentStateControl()

    @classmethod
    def _requirements_of(cls) -> dict[str, RequirementSpec]:
        """The requirements of ``cls``, settled once: what it inherited, then what it declares.

        A class whose settle waited for a name is settled here first: the first ask is where that name
        resolves, and checking the markers before settling would refuse a class that is nothing but a
        forward reference.

        A marker that never got a record is refused on every ask, which puts the refusal where a
        reader would otherwise be misled: a requirement installed on a class that already answered is
        not in the map, so it would be declared, never ordered, never resolved.
        """
        if cls is Component:
            return {}
        if cls.__dict__.get("_declared") is None:
            cls._classify()
        cls._require_settled()
        return cast("dict[str, RequirementSpec]", cls._declared)

    @classmethod
    def _classify(cls) -> None:
        """Settle ``cls``'s requirements once: one record per field its body marked.

        The class body installed the descriptors — ``require()`` returned them — so what is left is
        to read each one's annotation and keep the record, which is what the registry draws edges
        from. The map comes out whole, the base's requirements first, so a subclass that declares one
        of its own still answers for everything it inherited.

        Only the fields this class's own body marks are settled here: a base settled its own when it
        was made, and re-settling it would rewrite a shared descriptor. A class that marks nothing
        reads no annotation at all, so an ordinary field naming something odd is none of this ask's
        business. A class whose first settle was deferred settles the fields its body wrote and no
        more, so the retry cannot adopt a marker installed on the finished class.
        """
        own = {name: value for name, value in _own_fields(cls).items() if isinstance(value, _Bound)}
        deferred = cast("tuple[str, ...] | None", cls.__dict__.get("_deferred"))
        if deferred is not None:
            own = {name: own[name] for name in deferred if name in own}
        if not own:
            cls._declared = dict(cls._inherited())
            return
        annotations = _resolved_annotations(cls)
        declared = dict(cls._inherited())
        for name, marker in own.items():
            declared[name] = marker.settle(name, annotations.get(name), cls)
        cls._declared = declared

    @classmethod
    def _inherited(cls) -> dict[str, RequirementSpec]:
        """The map the nearest base settled, settling it first if its own ask was deferred."""
        for klass in cls.__mro__[1:]:
            if klass is Component:
                return {}
            base = cast("type[Component]", klass)
            if base.__dict__.get("_declared") is None:
                base._classify()
            found = base.__dict__.get("_declared")
            if isinstance(found, dict):
                return cast("dict[str, RequirementSpec]", found)
        return {}

    @classmethod
    def _require_settled(cls) -> None:
        """Refuse a marker set on a class that had already been made: nothing would ever order it."""
        late = sorted(name for name, value in _own_fields(cls).items() if _unsettled(value))
        if late:
            fix = "a requirement is written in the class body"
            raise ValueError(f"{cls.__qualname__} was handed {', '.join(late)} after it was made: {fix}")

    async def load(self) -> None:
        """Take what this instance holds for one epoch: sockets, pools, registrations.

        The state is already ``LOADED`` when this runs, and its requirements answer from the
        assembly's table as it is now. A hook that raises takes its own step back and nothing else,
        and the epoch it never opened is released with it.
        """

    async def unload(self) -> None:
        """Let go of what :meth:`load` took.

        The one step no failure takes back: a component that could not release what it held is still
        down, so reporting it as loaded would be a claim the instance cannot back. Waiting for work
        still running is :meth:`drain`'s job, and the move reaches this hook only after it.
        """

    async def reload(self) -> None:
        """Rebuild what this instance holds without going out of service.

        It has no arrival: :meth:`~composat.ComponentManager.reload` drives it outside any move, and it
        ends where it started. The generation does not change — a new class behind a key is
        :meth:`~composat.Assembly.replace`.
        """

    async def enable(self) -> None:
        """Take new work, and let a caller that is serving read this instance.

        It is the last step of a batch coming up and the publishing step of a swap, so a swap reaches
        it only after the generation it replaced has let go: a registration made here must not be live
        twice.
        """

    async def disable(self) -> None:
        """Stop taking new work; work already accepted has finished.

        Reached after :meth:`drain` when a component is coming down, and on its own when the instance
        is left built: it and everything it holds stay where they are.
        """

    async def drain(self) -> None:
        """Finish what this instance already accepted, and return; the level is ``DRAINING`` meanwhile.

        This is the one hook whose duration is visible from outside: a swap tears the generation it
        replaced down through this level, so this is how long the key answers a generation that is
        built and not yet serving, and how long a reader arriving in that window waits
        (:func:`composat.std.wait.serving`). An ``unload`` that closes a pool under work this hook did
        not wait for closes it under a caller. A deployment with in-flight work to finish owes this
        hook a bound; nothing here has a deadline of its own.
        """

    async def provider_changed(self, requirement: RequirementSpec) -> None:
        """A provider this instance declared has been replaced or reloaded under it.

        Driven on the *dependants* — the instances that declared the requirement — after the
        replacement landed, and on the instance that was replaced never. What to do about it is the
        receiver's: re-read the field, drop a cached handle, or ask the application to replace this
        one too.

        It carries the requirement rather than the new instance, so a receiver that wants the value
        reads the field, whose answer is already current, and one that wants to know whether it moved
        compares what it kept. Being told and being able to read are two facts, though: the swap moves
        the key to the new generation before that generation starts serving, so a receiver driven in
        the middle of it reads a provider that is built and not yet serving — a miss, and a receiver
        that has to act on the new one now is what ``composat.std.wait.serving`` exists for.

        It is a notification rather than a capability: it is driven for every dependant whether the
        type writes it or not, and the base's answer is to do nothing.
        """
        _ = requirement


def requirements_of(component: type[Component]) -> tuple[RequirementSpec, ...]:
    """The requirements ``component`` declares, in declaration order, as plain records.

    The registry draws its edges from this answer, and a field resolves through the descriptor the same
    declaration installed: a class that could answer differently would disagree with the descriptor it
    came with, and the two would part silently. The map it reads is the class's own bookkeeping,
    reached from here on purpose — what a reader must not answer for itself stays private, and the
    reading lives here.
    """
    settled = component._requirements_of()  # pyright: ignore[reportPrivateUsage]
    return tuple(settled.values())


def capabilities_of(component: type[Component]) -> tuple[str, ...]:
    """The hooks ``component`` writes: what the state machine is allowed to drive.

    Read off the MRO with the base **skipped**, so :class:`Component` declaring a hook makes it
    available to ``@override`` without claiming the capability for every component in existence. An
    inherited hook counts (a subclass of a disposable component is disposable) and an override counts
    once.

    A misspelled hook counts as nothing, which is what the base's declarations buy: the checker answers
    at the typo, instead of a capability quietly going missing with the cause far from the effect.
    """
    written: set[str] = set()
    for klass in component.__mro__:
        if klass is Component or klass is object:
            continue
        written.update(name for name in LIFECYCLE_HOOKS if name in vars(klass))
    return tuple(name for name in LIFECYCLE_HOOKS if name in written)


def attach(component: Component, key: ComponentKey, resolver: RequirementResolver) -> None:
    """Point ``component``'s declared requirements at ``key``, resolved by ``resolver``.

    Called before ``load`` and after the instance is reachable, so that a hook reading a requirement
    reads something already there.
    """

    component.binding = Binding(key, resolver)


def read(component: Component, requirement: RequirementSpec) -> object:
    """What ``requirement`` reads as on ``component``: the instance answering it at its own key.

    The one place a requirement turns into an instance, reached from the descriptor's ``__get__``.
    Whatever a resolver registers is answered to the *innermost lifetime the read happens inside*: a
    read made during a call registers into that call's scope and is released when the call ends, and
    a read made anywhere else registers into the instance's epoch. That is what makes an annotation
    that asks for a short-lived answer mean the same thing whether it is read as a field or resolved
    from the call — and what makes the epoch the fallback rather than the rule.

    The key is the asker's either way. A call says whose work this is; it does not make the component
    reading one of its fields ask on the call's behalf.

    ``UnboundRequirementError`` when nothing is attached: an instance built and used by hand, or read
    from a hook of something that went through no assembly.
    """

    binding = component.binding
    if binding is None:
        raise UnboundRequirementError(component, requirement.name)
    call = current_or_none()
    effects: Reclaimable = component.effect_scope if call is None else call.effects
    return binding.rule(binding.key, requirement, effects)


async def reopen_epoch(component: Component) -> None:
    """Release this epoch's effects, and give the instance the scope the next one starts with.

    An epoch is one instance's lifetime between ``load`` and ``unload``: what a resolver registered on
    its behalf is released when it ends, and the scope it ends into is *closed*, so a straggler holding
    the old one cannot collect into a lifetime that has moved on. The instance is left with a fresh
    scope rather than none, which is what makes the two ends symmetric — a component that never loaded
    recycles an empty one instead of being a special case.

    The write back happens here rather than at each call site, because an instance whose scope was
    closed under it is broken in a way only the next ``put`` reports.
    """

    component.effect_scope = await component.effect_scope.reopen()
