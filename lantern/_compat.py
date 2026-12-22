"""Compatibility names for modules moved into feature packages."""

from importlib import import_module
import sys


_GROUPS = {
    'lantern.discrete': (
        'bounds', 'calibration', 'field_plan', 'future',
        'packing', 'refinement', 'reopen', 'reprojection',
        'selection', 'separation', 'threshold',
    ),
    'lantern.framework.reasoning': (
        'challenge', 'contrast', 'distillation', 'evolution',
        'followup', 'joint', 'premises', 'preservation',
        'reduction', 'reflection', 'session',
    ),
    'lantern.framework.evaluation': (
        'budget', 'conditions', 'experiment_matrix', 'interaction',
        'relations',
    ),
    'lantern.framework.projection': (
        'decision_diagram', 'network_session', 'projection_network', 'projection_planning',
        'projection_table',
    ),
    'lantern.framework.operations': (
        'operation_activation', 'operation_candidates', 'operation_catalog', 'operation_trials',
        'operation_triggers',
    ),
    'lantern.framework.agents': (
        'agent_contracts', 'axis_quality', 'cooperative_projection', 'coordination',
        'dynamic_modules', 'evidence_index', 'projection_proof', 'runtime',
        'state_store', 'tool_runtime', 'tool_schema',
    ),
    'lantern.framework.providers': (
        'adapters', 'agnes',
    ),
}
MOVED = {
    group.rpartition(".")[0] + "." + leaf: group + "." + leaf
    for group, names in _GROUPS.items() for leaf in names
}


def expose_previous_imports(package):
    """Use the canonical module object for old imports, including patches."""
    parent = sys.modules[package]
    for old, new in MOVED.items():
        prefix, _, leaf = old.rpartition(".")
        if prefix == package:
            module = import_module(new)
            sys.modules[old] = module
            setattr(parent, leaf, module)
