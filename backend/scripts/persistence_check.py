"""Prove that a paused approval survives the end of the program.

    python -m scripts.persistence_check

Two separate Python processes share nothing but the Neon database. The first one pauses at the
approval and exits. The second one loads the thread and approves it. The model is a scripted
stand-in, so this tests the checkpointer and not the LLM. Everything is in a
temporary schema in Neon, which is dropped at the end.
"""

import os
import subprocess
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

os.environ["LANGSMITH_TRACING"] = "false"  # a scripted model is not worth tracing

import psycopg
from langchain_core.messages import HumanMessage
from langgraph.types import Command
from psycopg.conninfo import make_conninfo

from app import store
from app.checkpointer import make_checkpointer
from app.config import settings
from app.demo_model import RefundDemoModel
from app.graph import build_graph


@contextmanager
def temp_schema() -> Iterator[str]:
    """Create an empty schema, yield a connection string that uses only it, and drop it at the end."""
    name = f"desk_test_{uuid.uuid4().hex[:8]}"
    # the direct host, because a pooled connection may not keep the search_path
    direct = settings.database_url.get_secret_value().replace("-pooler", "")
    url = make_conninfo(direct, options=f"-c search_path={name}")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {name}")
        assert conn.execute("SELECT current_schema()").fetchone() == (name,)
    try:
        yield url
    finally:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(f"DROP SCHEMA {name} CASCADE")


def child(phase: str, thread_id: str) -> None:
    store.init_store()
    config = {"configurable": {"thread_id": thread_id}}
    graph = build_graph(RefundDemoModel(), make_checkpointer())
    if phase == "pause":
        text = "Refund ORD-1001, it is faulty"
        graph.invoke({"messages": [HumanMessage(text)], "step_count": 0}, config, durability="sync")
    snap = graph.get_state(config)
    print(f"[{phase}] process {os.getpid()} | next={snap.next} | messages={len(snap.values['messages'])}"
          f" | refunded=${store.get_order('ORD-1001')['refunded']:.2f}")
    assert snap.interrupts, "the thread should be waiting for approval"
    if phase == "resume":
        graph.invoke(Command(resume={"action": "approve"}), config, durability="sync")
        snap = graph.get_state(config)
        print(f"[{phase}] approved | next={snap.next} | refunded=${store.get_order('ORD-1001')['refunded']:.2f}")
        print(f"[{phase}] checkpoints saved: {len(list(graph.get_state_history(config)))}")
        assert snap.next == () and store.get_order("ORD-1001")["refunded"] == 89.99


if __name__ == "__main__":
    if len(sys.argv) == 3:
        child(*sys.argv[1:])
        sys.exit()
    thread = f"persistence-check-{uuid.uuid4()}"
    with temp_schema() as url:
        env = {**os.environ, "DATABASE_URL": url}
        for phase in ("pause", "resume"):
            cmd = [sys.executable, "-m", "scripts.persistence_check", phase, thread]
            subprocess.run(cmd, env=env, check=True, timeout=120)
    print("PASS")
