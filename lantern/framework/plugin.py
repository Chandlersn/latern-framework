"""Host-neutral facade for loading Lantern into an existing Agent.

The host Agent owns conversation, tools, model selection and final actions.
This module owns one bounded projection, its evidence contract and the public
runtime bundle.  It deliberately accepts a callable model provider instead of
requiring a particular model vendor.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from math import isfinite

from ..core import Axis
from .providers.adapters import ModelProposer, TextReader
from .agents.agent_contracts import AgentTask, AxisSpec
from .agents.axis_quality import AxisQualityStore
from .contracts import Exportable, Limits, Result, Rule, Task, frozen, name, names, scalar
from .agents.dynamic_modules import DynamicModuleManager
from .engine import Lantern
from .agents.runtime import AgentRuntime
from .agents.tool_runtime import ReadOnlyToolRegistry


def _text_mapping(values, label, *, private=False):
    if not isinstance(values, Mapping):
        raise TypeError(f"{label} must be a mapping")
    normalized = {}
    for key, value in values.items():
        normalized[name(key)] = value if label == "documents" else scalar(value)
        if label == "documents" and not isinstance(value, str):
            raise TypeError("document values must be text")
    return frozen(normalized)


@dataclass(frozen=True)
class PluginManifest(Exportable):
    """Public identity and capability description for a host plugin."""

    plugin_id: str = "lantern.projection"
    version: str = "1"
    protocol: str = "lantern-projection"
    capabilities: tuple[str, ...] = (
        "multi_axis_projection", "evidence_trace", "claim_verification")
    permissions: tuple[str, ...] = ()
    side_effects: bool = False
    metadata: Mapping = field(default_factory=dict)

    def __post_init__(self):
        name(self.plugin_id)
        name(self.version)
        name(self.protocol)
        object.__setattr__(self, "capabilities", names(self.capabilities))
        object.__setattr__(self, "permissions", names(self.permissions))
        if type(self.side_effects) is not bool:
            raise TypeError("plugin side_effects must be a boolean")
        if not isinstance(self.metadata, Mapping):
            raise TypeError("plugin metadata must be a mapping")
        object.__setattr__(self, "metadata", frozen(self.metadata))


@dataclass(frozen=True)
class ProjectionRequest(Exportable):
    """Serializable task boundary accepted by :class:`ProjectionPlugin`.

    ``documents`` and ``facts`` are execution inputs.  They are deliberately
    private in ``to_dict`` so a host can log the request contract without
    accidentally exporting source material.
    """

    subject: str
    goals: tuple[str, ...]
    revision: str = "1"
    task_id: str = "lantern-projection"
    workspace: str = "."
    axes: tuple[Axis, ...] = ()
    rules: tuple[Rule, ...] = field(default=(), metadata={"private": True})
    axis_keys: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()
    axis_specs: tuple[AxisSpec, ...] = field(default=(), metadata={"private": True})
    quality_store: AxisQualityStore | None = field(default=None, metadata={"private": True})
    include_unrated: bool = True
    minimum_axis_score: float = 0.0
    version: str = "plugin-v1"
    permissions: tuple[str, ...] = ()
    budget: int | None = None
    facts: Mapping = field(default_factory=dict, metadata={"private": True})
    documents: Mapping[str, str] = field(default_factory=dict, metadata={"private": True})
    limits: Limits = field(default_factory=Limits, metadata={"private": True})
    invocation_id: str | None = field(default=None, metadata={"optional": True})
    actor_id: str = "local"
    material_version: str | None = field(default=None, metadata={"optional": True})

    @classmethod
    def from_payload(cls, payload):
        """Build a request from the language-neutral JSON boundary."""
        if not isinstance(payload, Mapping):
            raise TypeError("projection request must be a mapping")
        allowed = set(cls.__dataclass_fields__)
        unknown = set(payload).difference(allowed)
        if unknown:
            raise ValueError("projection request has unknown fields")
        required = {"subject", "goals"}
        if not required.issubset(payload):
            raise ValueError("projection request requires subject and goals")
        if "rules" in payload:
            raise ValueError("executable rules must be provided through Python or dynamic modules")

        raw_axes = payload.get("axes", ())
        if not isinstance(raw_axes, (tuple, list)):
            raise TypeError("projection axes must be a sequence")
        axes = []
        for item in raw_axes:
            if not isinstance(item, Mapping):
                raise TypeError("projection axis must be a mapping")
            if set(item).difference({"key", "question", "cost", "fields"}):
                raise ValueError("projection axis has unknown fields")
            if "key" not in item or "question" not in item:
                raise ValueError("projection axis requires key and question")
            fields = item.get("fields", ())
            if not isinstance(fields, (tuple, list)):
                raise TypeError("projection axis fields must be a sequence")
            axes.append(Axis(item["key"], item["question"], item.get("cost", 1),
                             tuple(fields)))

        raw_axis_specs = payload.get("axis_specs", ())
        if not isinstance(raw_axis_specs, (tuple, list)):
            raise TypeError("projection axis_specs must be a sequence")
        axis_specs = tuple(AxisSpec.from_dict(item) for item in raw_axis_specs)
        raw_quality_store = payload.get("quality_store")
        quality_store = (None if raw_quality_store is None
                         else AxisQualityStore.from_dict(raw_quality_store))

        raw_limits = payload.get("limits", {})
        if not isinstance(raw_limits, Mapping):
            raise TypeError("projection limits must be a mapping")
        limit_fields = set(Limits.__dataclass_fields__)
        if set(raw_limits).difference(limit_fields):
            raise ValueError("projection limits have unknown fields")
        limits = Limits(**dict(raw_limits))
        values = dict(payload)
        values["axes"] = tuple(axes)
        values["axis_specs"] = axis_specs
        values["quality_store"] = quality_store
        values["limits"] = limits
        return cls(**values)

    def __post_init__(self):
        name(self.subject)
        name(self.revision)
        name(self.task_id)
        name(self.workspace)
        name(self.version)
        name(self.actor_id)
        if self.invocation_id is not None:
            name(self.invocation_id)
        if self.material_version is not None:
            name(self.material_version)
        goals = names(self.goals)
        axes = tuple(self.axes)
        if any(not isinstance(axis, Axis) for axis in axes):
            raise TypeError("projection axes must contain Axis values")
        if len({axis.key for axis in axes}) != len(axes):
            raise ValueError("projection axis keys must be unique")
        rules = tuple(self.rules)
        if any(not isinstance(rule, Rule) for rule in rules):
            raise TypeError("projection rules must contain Rule values")
        if len({rule.key for rule in rules}) != len(rules):
            raise ValueError("projection rule keys must be unique")
        axis_keys = names(self.axis_keys)
        if len(set(axis_keys)) != len(axis_keys):
            raise ValueError("projection axis keys must be unique")
        capabilities = names(self.capabilities)
        permissions = names(self.permissions)
        axis_specs = tuple(self.axis_specs)
        if any(not isinstance(spec, AxisSpec) for spec in axis_specs):
            raise TypeError("projection axis_specs must contain AxisSpec values")
        if len({spec.key for spec in axis_specs}) != len(axis_specs):
            raise ValueError("projection axis_specs must have unique keys")
        axis_keys_set = {axis.key for axis in axes}
        if any(spec.key not in axis_keys_set for spec in axis_specs):
            raise ValueError("projection axis_specs must refer to explicit axes")
        by_key = {axis.key: axis for axis in axes}
        if any(spec.axis != by_key[spec.key] for spec in axis_specs):
            raise ValueError("axis spec differs from explicit axis definition")
        if not isinstance(self.quality_store, (AxisQualityStore, type(None))):
            raise TypeError("projection quality_store must be an AxisQualityStore or None")
        if type(self.include_unrated) is not bool:
            raise TypeError("projection include_unrated must be a boolean")
        if (type(self.minimum_axis_score) not in (int, float)
                or not isfinite(self.minimum_axis_score)
                or not 0 <= self.minimum_axis_score <= 1):
            raise ValueError("projection minimum_axis_score must be between zero and one")
        if self.budget is not None and (type(self.budget) is not int or self.budget < 0):
            raise ValueError("projection budget must be a non-negative integer or None")
        if not isinstance(self.limits, Limits):
            raise TypeError("projection limits must be a Limits value")
        if not isinstance(self.facts, Mapping):
            raise TypeError("projection facts must be a mapping")
        facts = {name(key): scalar(value) for key, value in self.facts.items()}
        documents = _text_mapping(self.documents, "documents")
        object.__setattr__(self, "goals", goals)
        object.__setattr__(self, "axes", axes)
        object.__setattr__(self, "rules", rules)
        object.__setattr__(self, "axis_keys", axis_keys)
        object.__setattr__(self, "capabilities", capabilities)
        object.__setattr__(self, "axis_specs", axis_specs)
        object.__setattr__(self, "permissions", permissions)
        object.__setattr__(self, "facts", frozen(facts))
        object.__setattr__(self, "documents", documents)

    def select_axes(self):
        """Use the same eligibility gate for dry planning and execution."""
        if self.axes and (self.axis_keys or self.capabilities):
            raise ValueError("explicit axes cannot be combined with dynamic module selectors")
        if self.quality_store is None and not self.include_unrated:
            raise ValueError("include_unrated=False requires a quality store")
        if not self.axes or self.quality_store is None:
            return self.axes, ()
        specs = {spec.key: spec for spec in self.axis_specs}
        selected = self.quality_store.filter_specs(
            tuple(specs.get(axis.key, AxisSpec(axis)) for axis in self.axes),
            include_unrated=self.include_unrated, minimum_score=self.minimum_axis_score,
        )
        if not selected:
            raise ValueError("axis quality gate selected no axes")
        retained = {spec.key for spec in selected}
        return tuple(spec.axis for spec in selected), tuple(a.key for a in self.axes if a.key not in retained)

    def task(self):
        """Build the core projection task without exposing execution callbacks."""
        return Task(self.subject, self.goals, revision=self.revision)

    def agent_task(self, plugin_id):
        """Build the host-runtime task used for evidence and lifecycle events."""
        return AgentTask(
            self.task_id,
            f"projection through {plugin_id}",
            workspace=self.workspace,
            revision=self.revision,
            permissions=self.permissions,
            budget=self.budget,
        )


@dataclass(frozen=True)
class ProjectionResponse(Exportable):
    """Stable plugin output containing result, evidence state and replay data."""

    manifest: PluginManifest
    result: Result
    bundle: Mapping
    excluded_axes: tuple[str, ...] = field(default=(), metadata={"optional": True})

    def __post_init__(self):
        if not isinstance(self.manifest, PluginManifest):
            raise TypeError("projection response manifest must be a PluginManifest")
        if not isinstance(self.result, Result):
            raise TypeError("projection response result must be a Result")
        if not isinstance(self.bundle, Mapping):
            raise TypeError("projection response bundle must be a mapping")
        object.__setattr__(self, "bundle", frozen(self.bundle))

    @property
    def status(self):
        return self.result.status

    @property
    def projection_id(self):
        """Return the recorded projection identity when one exists."""
        agent = self.bundle.get("agent", {})
        events = agent.get("events", ()) if isinstance(agent, Mapping) else ()
        for event in reversed(events):
            if not isinstance(event, Mapping) or event.get("kind") != "projection_completed":
                continue
            payload = event.get("payload", {})
            if isinstance(payload, Mapping):
                return payload.get("projection_id")
        return None

    @property
    def evidence(self):
        """Return public evidence records without exposing source material."""
        agent = self.bundle.get("agent", {})
        values = agent.get("evidence", ()) if isinstance(agent, Mapping) else ()
        return tuple(values)

    @property
    def claims(self):
        """Return public derived claims produced by the projection."""
        agent = self.bundle.get("agent", {})
        values = agent.get("claims", ()) if isinstance(agent, Mapping) else ()
        return tuple(values)


class ProjectionPlugin:
    """Load Lantern as a projection capability inside an existing Agent.

    The plugin uses an explicit domain when ``ProjectionRequest.axes`` is
    populated.  A caller can instead provide a DSH-compatible
    ``DynamicModuleManager`` and select active capabilities or axis keys in the
    request.  Model providers are callables with the structured adapter
    contract used by :class:`TextReader` and :class:`ModelProposer`.
    """

    def __init__(self, *, manifest=None, modules=None, registry=None, model_provider=None):
        self.manifest = manifest if manifest is not None else PluginManifest()
        if not isinstance(self.manifest, PluginManifest):
            raise TypeError("manifest must be a PluginManifest")
        if modules is not None and not isinstance(modules, DynamicModuleManager):
            raise TypeError("modules must be a DynamicModuleManager or None")
        if registry is None:
            registry = modules.registry if modules is not None else None
        if registry is None:
            registry = ReadOnlyToolRegistry()
        if not isinstance(registry, ReadOnlyToolRegistry):
            raise TypeError("registry must be a ReadOnlyToolRegistry")
        if modules is not None:
            modules.bind_registry(registry)
        self.modules = modules
        self.registry = registry
        self.model_provider = None
        if model_provider is not None:
            self.bind_model(model_provider)

    def describe(self):
        """Return the manifest as JSON-compatible public data."""
        return self.manifest.to_dict()

    def bind_model(self, model_provider):
        """Bind the host Agent's current model provider for future projections.

        A provider is either callable with the structured adapter request or an
        object exposing ``adapters(task, documents)``.  The plugin never tries
        to discover a ChatGPT or Codex session from the local process.
        """
        if not callable(model_provider) and not hasattr(model_provider, "adapters"):
            raise TypeError("model provider must be callable or expose adapters()")
        self.model_provider = model_provider
        return model_provider

    @staticmethod
    def save_bundle(response, store, key):
        """Persist a response bundle through the standard JSON state store."""
        from .agents.state_store import JsonStateStore

        if not isinstance(response, ProjectionResponse):
            raise TypeError("response must be a ProjectionResponse")
        if not isinstance(store, JsonStateStore):
            raise TypeError("store must be a JsonStateStore")
        return store.save(key, response.to_dict()["bundle"])

    @staticmethod
    def _adapters(model, task, documents):
        if model is None:
            return {}
        if hasattr(model, "adapters"):
            adapters = model.adapters(task, documents)
            if not isinstance(adapters, Mapping):
                raise TypeError("model adapters must return a mapping")
            reader, proposer = adapters.get("reader"), adapters.get("proposer")
            if reader is not None and not callable(reader):
                raise TypeError("model reader adapter must be callable")
            if proposer is not None and not callable(proposer):
                raise TypeError("model proposer adapter must be callable")
            return {"reader": reader, "proposer": proposer}
        if not callable(model):
            raise TypeError("model provider must be callable or expose adapters()")
        return {"reader": TextReader(task, documents, model),
                "proposer": ModelProposer(model)}

    def project(self, request, *, model=None, reader=None, proposer=None, memory=None,
                preferred_axes=(), reorder=None, stop_guard=None):
        """Execute one bounded projection and return a replayable response."""
        if not isinstance(request, ProjectionRequest):
            raise TypeError("request must be a ProjectionRequest")
        task = request.task()
        model = self.model_provider if model is None else model
        adapters = self._adapters(model, task, request.documents)
        reader = adapters.get("reader", reader) if reader is None else reader
        proposer = adapters.get("proposer", proposer) if proposer is None else proposer
        if reader is not None and not callable(reader):
            raise TypeError("reader must be callable or None")
        if proposer is not None and not callable(proposer):
            raise TypeError("proposer must be callable or None")
        if model is not None and reader is None and not request.documents:
            raise ValueError("a model reader requires at least one document")
        explicit_axes, excluded = request.select_axes()
        if (preferred_axes or reorder is not None or stop_guard is not None) and not explicit_axes:
            raise ValueError("ordering hints require explicit axes")
        facts = {k: v for k, v in request.facts.items() if k not in excluded}
        domain = (Lantern(explicit_axes, request.rules, version=request.version,
                          preferred_axes=preferred_axes, reorder=reorder, stop_guard=stop_guard)
                  if explicit_axes else None)
        runtime = AgentRuntime(
            request.agent_task(self.manifest.plugin_id), self.registry,
            permissions=request.permissions, modules=self.modules,
        )
        from .contracts import fingerprint
        result = runtime.project(
            task,
            invocation_id=request.invocation_id,
            actor_id=request.actor_id,
            material_version=request.material_version,
            documents_digest=fingerprint(request.documents),
            domain=domain,
            capabilities=request.capabilities,
            axis_keys=request.axis_keys or None,
            facts=facts or None,
            reader=reader,
            proposer=proposer,
            memory=memory,
            limits=request.limits,
            version=request.version,
            quality_store=(request.quality_store if not request.axes else None),
            include_unrated=request.include_unrated,
            minimum_axis_score=request.minimum_axis_score,
        )
        return ProjectionResponse(self.manifest, result, runtime.export_bundle(), excluded)


__all__ = ["PluginManifest", "ProjectionRequest", "ProjectionResponse", "ProjectionPlugin"]
