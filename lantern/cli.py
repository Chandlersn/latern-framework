"""Minimal command-line entrypoint for the read-only Lantern Agent runtime."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .framework import (ActionProposal, AgentRuntime, AgentTask, DynamicModuleManager,
                        DynamicModuleSpec, JsonStateStore, ReadOnlyToolRegistry, ToolSpec)


TOOL_ID = "workspace.list"
MODULE_ID = "workspace-read"
PERMISSION = "workspace.read"
TASK_ID = "lantern-cli"


def _workspace_module(root, *, require_approval):
    """Build the built-in read-only workspace module for the CLI session."""
    registry = ReadOnlyToolRegistry()

    def list_workspace(arguments):
        relative = arguments["path"]
        candidate = (root / relative).resolve()
        if candidate != root and root not in candidate.parents:
            raise ValueError("path must stay inside the workspace")
        if not candidate.is_dir():
            raise ValueError("path must point to a directory")
        entries = tuple(sorted(
            item.name + ("/" if item.is_dir() else "")
            for item in candidate.iterdir()
        ))
        displayed = "." if candidate == root else str(candidate.relative_to(root))
        return {"path": displayed, "entries": entries}

    spec = DynamicModuleSpec(
        MODULE_ID,
        "1",
        provides=(PERMISSION,),
        permissions=(PERMISSION,),
        tools=(ToolSpec(
            TOOL_ID,
            "1",
            input_schema={
                "type": "object",
                "required": ("path",),
                "properties": {"path": {"type": "string", "minLength": 1}},
                "additionalProperties": False,
            },
            output_schema={
                "type": "object",
                "required": ("path", "entries"),
                "properties": {
                    "path": {"type": "string"},
                    "entries": {"type": "array", "items": {"type": "string"}},
                },
                "additionalProperties": False,
            },
            permissions=(PERMISSION,),
        ),),
        source="local",
        cost=1,
        risk="low",
    )
    manager = DynamicModuleManager(registry, require_approval=require_approval)
    manager.discover(spec, {TOOL_ID: list_workspace})
    return registry, manager


def _session(args):
    root = Path(args.workspace).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("workspace must be an existing directory")
    registry, manager = _workspace_module(root, require_approval=not args.no_approval)
    task = AgentTask(
        TASK_ID,
        "inspect the workspace through a read-only CLI tool",
        workspace=str(root),
        permissions=(PERMISSION,),
        budget=args.budget,
    )
    runtime = AgentRuntime(task, registry, permissions=(PERMISSION,), modules=manager)
    store = JsonStateStore(args.state_dir)
    if store.exists(args.state_key):
        runtime.restore_stored_bundle(store, args.state_key)
    return root, registry, manager, runtime, store


def _save(runtime, manager, store, key):
    # A CLI command ends at a safe boundary.  Do not persist an active module
    # that would be usable without a new approval in the next process.
    if manager.info(MODULE_ID).state == "active":
        manager.unplug(MODULE_ID, reason="cli_command_complete")
    return runtime.save_bundle(store, key)


def _module_rows(manager):
    return [info.to_dict() for info in manager.describe()]


def _print_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))


def command_init(args):
    _, _, manager, runtime, store = _session(args)
    target = runtime.save_bundle(store, args.state_key)
    _print_json({"state": str(target), "modules": _module_rows(manager),
                 "phase": runtime.state.phase})
    return 0


def command_status(args):
    _, _, manager, runtime, _, = _session(args)
    _print_json({"phase": runtime.state.phase, "spent": runtime.state.spent,
                 "modules": _module_rows(manager),
                 "events": len(runtime.state.events)})
    return 0


def command_modules(args):
    _, _, manager, _, _, = _session(args)
    _print_json(_module_rows(manager))
    return 0


def command_approve(args):
    _, _, manager, runtime, store = _session(args)
    manager.approve(MODULE_ID, reason=args.reason, actor=args.actor,
                    credential=args.credential)
    target = _save(runtime, manager, store, args.state_key)
    _print_json({"module": manager.info(MODULE_ID).to_dict(), "state": str(target)})
    return 0


def command_run(args):
    root, _, manager, runtime, store = _session(args)
    try:
        manager.ensure_tool(TOOL_ID, permissions=(PERMISSION,))
    except RuntimeError as error:
        if args.actor is None:
            raise PermissionError(
                "module approval is required. Re-run with --actor and optional --credential"
            ) from error
        manager.approve(MODULE_ID, reason=args.reason, actor=args.actor,
                        credential=args.credential)

    proposal = ActionProposal(
        f"cli-action-{len(runtime.state.events) + 1}",
        TASK_ID,
        TOOL_ID,
        {"path": args.path},
        "list workspace entries",
        (PERMISSION,),
        estimated_cost=1,
    )
    runtime.propose(proposal)
    result = runtime.execute(proposal.action_id)
    target = _save(runtime, manager, store, args.state_key)
    _print_json({"result": result.to_dict(), "phase": runtime.state.phase,
                 "workspace": str(root), "state": str(target)})
    return 0 if result.status == "completed" else 1


def build_parser():
    parser = argparse.ArgumentParser(prog="python -m lantern", description=__doc__)

    def add_runtime_options(target, *, suppress=False):
        default = argparse.SUPPRESS if suppress else None
        target.add_argument("--workspace", default="." if not suppress else default,
                            help="workspace directory")
        target.add_argument("--state-dir", default=".lantern/cli" if not suppress else default,
                            help="state directory")
        target.add_argument("--state-key", default="session" if not suppress else default,
                            help="state file key")
        target.add_argument("--budget", type=int, default=5 if not suppress else default,
                            help="Agent action budget")
        target.add_argument("--no-approval", action="store_true", default=default,
                            help="disable the explicit module approval boundary")

    add_runtime_options(parser)
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="create an empty CLI Agent state")
    status = commands.add_parser("status", help="show Agent and module state")
    modules = commands.add_parser("modules", help="list discovered dynamic modules")
    for child in (init, status, modules):
        add_runtime_options(child, suppress=True)

    approve = commands.add_parser("approve", help="approve the built-in workspace module")
    add_runtime_options(approve, suppress=True)
    approve.add_argument("--actor", required=True, help="approval actor identifier")
    approve.add_argument("--credential", help="credential checked by an external authorizer")
    approve.add_argument("--reason", default="cli approval", help="approval reason")

    run = commands.add_parser("run", help="execute one read-only workspace listing")
    add_runtime_options(run, suppress=True)
    run.add_argument("--path", default=".", help="directory relative to the workspace")
    run.add_argument("--actor", help="approval actor when the module is pending")
    run.add_argument("--credential", help="credential recorded for the approval")
    run.add_argument("--reason", default="cli run approval", help="approval reason")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return {
            "init": command_init,
            "status": command_status,
            "modules": command_modules,
            "approve": command_approve,
            "run": command_run,
        }[args.command](args)
    except (KeyError, OSError, PermissionError, RuntimeError, TypeError, ValueError) as error:
        print(f"lantern: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
