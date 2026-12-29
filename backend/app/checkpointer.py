from langgraph.checkpoint.postgres import PostgresSaver

from app.db import get_pool


def make_checkpointer() -> PostgresSaver:
    """The checkpointer on Neon. Creates its tables if needed."""
    saver = PostgresSaver(get_pool())
    saver.setup()
    return saver
