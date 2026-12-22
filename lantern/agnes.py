"""Configure or check the optional Agnes connection without sending project documents."""

import argparse
from getpass import getpass
import sys

from .framework import (AgnesClient, AgnesError, AgentRuntime, AgentTask, Axis, Lantern,
                        Limits, Principle, ReadOnlyToolRegistry, Rule, Task)
from .framework.providers.agnes import BASE_URL, save_key


def check(client):
    """Pass an artificial marker through both real framework adapters."""
    task = Task("接口自检", ("copy",))
    basis = Principle("identity", "逻辑", "相同文本应保持一致", "原文有明确标记",
                      "副本与原标记相同", "副本与标记不一致", "接口自检约定")
    rule = Rule("copy", ("marker",), "copy", "原样复制标记能否保持一致？", basis,
                lambda v: v["marker"], lambda v, y: v["marker"] == y)
    app = Lantern([Axis("marker", "仅提取等号右边的标记。")], [rule], version="probe")
    try:
        adapters = client.adapters(task, {"probe": "标记=K7"})
        runtime = AgentRuntime(AgentTask("model-probe", "验证模型适配器", revision="probe"),
                               ReadOnlyToolRegistry())
        result = runtime.project(task, domain=app, reader=adapters["reader"],
                                 proposer=adapters["proposer"], limits=Limits(rounds=3))
    except (ValueError, TypeError):
        raise AgnesError("模型输出未通过灯笼接口的字段或引文核查。") from None
    if (result.status != "resolved" or result.answers.get("copy") != "K7"
            or runtime.state.phase != "verify"):
        raise AgnesError("模型未完成 AgentRuntime 投影、观察和规则提议自检。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("configure", "models", "check"))
    parser.add_argument("--model")
    args = parser.parse_args()
    try:
        if args.action == "configure":
            if not sys.stdin.isatty():
                raise AgnesError("请在交互终端输入密钥，命令行参数不接受密钥。")
            key = getpass("Agnes API key (hidden): ")
            client = AgnesClient(api_key=key, model=args.model)
            models = client.models()
            save_key(key)
            print("已通过模型列表鉴权，并为当前 Windows 用户加密保存项目密钥。")
        else:
            client = AgnesClient(model=args.model)
            if args.action == "check":
                check(client)
                print(f"{BASE_URL}  {client.model}  AgentRuntime 投影、观察、引文核查、规则提议与本地验证通过。")
                return 0
            models = client.models()
        print(f"{BASE_URL}  可见模型数 {len(models)}")
        print("\n".join(models))
        return 0
    except AgnesError as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, EOFError, KeyboardInterrupt):
        print("配置或连接操作未完成。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
