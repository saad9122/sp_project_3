"""Everything the interface needs, with no interface code in it."""

import uuid
from collections.abc import Iterator
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command

from app import store


class DeskError(Exception):
    """A request that can't be done now. The message is shown to the user."""


class SupportDesk:
    """Reads and runs threads. send, resume and retry return the steps of the run: loop over them to run it."""

    def __init__(self, graph):
        self.graph = graph

    # --- reading ------------------------------------------------------------

    def view(self, thread_id: str) -> dict[str, Any]:
        snap = self.graph.get_state(self._config(thread_id))
        approval = snap.interrupts[0].value if snap.interrupts else None
        return {
            "messages": [self._message(m) for m in snap.values.get("messages", [])],
            "approval": approval,
            "audit_log": snap.values.get("audit_log", []),
            "next": list(snap.next),
            "checkpoint_id": snap.config["configurable"].get("checkpoint_id"),
            # work is left and no person is needed: the run failed or was cut off
            "stalled": bool(snap.next) and not approval,
        }

    def history(self, thread_id: str) -> list[dict[str, Any]]:
        return [
            {
                "checkpoint_id": s.config["configurable"]["checkpoint_id"],
                "created_at": s.created_at,
                "step": (s.metadata or {}).get("step"),
                "next": list(s.next),
                "waiting": bool(s.interrupts),
            }
            for s in self.graph.get_state_history(self._config(thread_id), limit=100)
        ]

    # --- acting ---------------------------------------------------------------

    def create(self, text: str) -> str:
        """Register a new thread. Its first message is sent with send()."""
        thread_id = str(uuid.uuid4())
        store.add_thread(thread_id, " ".join(text.split())[:60])
        return thread_id

    def send(self, thread_id: str, text: str) -> Iterator[dict[str, Any]]:
        if self.view(thread_id)["next"]:
            raise DeskError("This request is not finished. Decide on it or continue it first.")
        return self._run(thread_id, {"messages": [HumanMessage(text)], "step_count": 0})

    def resume(self, thread_id: str, action_id: str, decision: dict[str, Any]) -> Iterator[dict[str, Any]]:
        request = self.view(thread_id)["approval"]
        if not request:
            raise DeskError("Nothing is waiting for approval.")
        if request["action_id"] != action_id:
            raise DeskError("This approval is out of date. Look at the current one.")
        return self._run(thread_id, Command(resume=decision))

    def retry(self, thread_id: str) -> Iterator[dict[str, Any]]:
        if not self.view(thread_id)["stalled"]:
            raise DeskError("There is nothing to continue.")
        return self._run(thread_id, None)  # None continues from the last checkpoint

    # --- helpers --------------------------------------------------------------

    def _run(self, thread_id: str, graph_input: Any) -> Iterator[dict[str, Any]]:
        # durability="sync": each step is saved before the next one starts
        return self.graph.stream(
            graph_input, self._config(thread_id), stream_mode="updates", durability="sync"
        )

    @staticmethod
    def _config(thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": 60}

    @staticmethod
    def _message(m) -> dict[str, Any]:
        if isinstance(m, HumanMessage):
            return {"role": "user", "agent": None, "text": m.text}
        if isinstance(m, ToolMessage):
            return {"role": "agent", "agent": "execute_action", "text": m.text}
        assert isinstance(m, AIMessage)
        text = m.text or "Proposed: " + ", ".join(c["name"] for c in m.tool_calls)
        return {"role": "assistant" if m.name == "supervisor" else "agent", "agent": m.name, "text": text}
