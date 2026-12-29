"""A scripted stand-in for the AI model, used by DEMO_MODEL=true and the persistence check."""

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult


def call(name: str, args: dict[str, Any], id: str = "call_1") -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": id}])


def route(next: str, reply: str | None = None) -> AIMessage:
    return call("Route", {"next": next, "reason": "scripted", "reply": reply})


class RefundDemoModel(BaseChatModel):
    """Plays one fixed refund case by reacting to the conversation, so it survives restarts."""

    @property
    def _llm_type(self) -> str:
        return "refund-demo"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        system = messages[0].text
        last_user = max(
            i for i, m in enumerate(messages) if m.type == "human" and not m.text.startswith("[report")
        )
        turn = messages[last_user:]
        text = "\n".join(m.text for m in turn)
        tool_result = turn[-1].text if turn[-1].type == "tool" else None
        if "supervisor of" in system:
            if "from order_agent" not in text:
                out = route("order_agent")
            elif "from policy_agent" not in text:
                out = route("policy_agent")
            elif "from action_agent" not in text:
                out = route("action_agent")
            else:
                out = route("FINISH", "Done. Result: " + text.split("[report from action_agent]")[-1].strip())
        elif "order agent of" in system:
            out = AIMessage(f"Found: {tool_result}") if tool_result else call(
                "lookup_order", {"order_id": "ORD-1001"})
        elif "policy agent of" in system:
            out = AIMessage("Within 30 days of delivery, so a full refund is allowed.") if tool_result else call(
                "search_policy", {"query": "refund faulty item"})
        else:
            out = call("issue_refund", {"order_id": "ORD-1001", "amount": 89.99, "reason": "Faulty item"})
        return ChatResult(generations=[ChatGeneration(message=out)])
