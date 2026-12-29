"""The interface. Run it from this folder: streamlit run streamlit_app.py --server.address localhost"""

import hmac
import logging
import time
from datetime import datetime

import streamlit as st

# On Streamlit Community Cloud the settings come from its Secrets page. Loading them puts them in
# the environment, where app.config looks. On a laptop there are none, and .env is used.
st.secrets.load_if_toml_exists()

from app import store  # noqa: E402
from app.checkpointer import make_checkpointer  # noqa: E402
from app.config import settings  # noqa: E402
from app.graph import build_graph  # noqa: E402
from app.llm import make_llm  # noqa: E402
from app.service import DeskError, SupportDesk  # noqa: E402

EXAMPLES = [
    "Refund order ORD-1001 in full, the headphones are faulty.",
    "Cancel ORD-1002 and email the customer to confirm.",
    "Can Sara Malik still return her running shoes?",
]
TITLES = {"issue_refund": "Issue a refund", "cancel_order": "Cancel an order", "send_email": "Send an email"}
LABELS = {"order_id": "Order ID", "amount": "Amount", "reason": "Reason", "subject": "Subject", "body": "Body"}

st.set_page_config(page_title="Support desk", page_icon=":material/support_agent:", layout="wide")


@st.cache_resource(show_spinner="Connecting to the database…")
def get_desk() -> SupportDesk:
    """One desk for the whole server. The connection stays open until the server stops."""
    store.init_store()
    if settings.demo_model:
        from app.demo_model import RefundDemoModel

        llm = RefundDemoModel()
    else:
        llm = make_llm()
    return SupportDesk(build_graph(llm, make_checkpointer()))


def require_password() -> None:
    """Stop here until the visitor has typed the password. Without one set, nobody gets in."""
    if st.session_state.get("signed_in"):
        return
    password = settings.app_password.get_secret_value()
    if not password:
        st.error("Set APP_PASSWORD in backend/.env, or in Secrets when deployed. Then restart the app.")
        st.stop()
    _, middle, _ = st.columns([1, 2, 1])
    with middle, st.form("sign-in"):
        st.subheader("Support desk")
        typed = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in", type="primary"):
            if hmac.compare_digest(typed.encode(), password.encode()):
                st.session_state.signed_in = True
                st.rerun()
            time.sleep(1)  # slows down guessing
            st.error("That password is not right.")
    st.stop()


def plain(text: str) -> str:
    """Streamlit reads $...$ as a formula, which would garble prices."""
    return text.replace("$", r"\$")


def clock(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone().strftime("%H:%M:%S")


def later(action, *args) -> None:
    """Called by a button. The run itself starts at the end of this page draw."""
    st.session_state.todo = (action, args)


def open_new(text: str) -> None:
    thread_id = desk.create(text)
    st.cache_data.clear()
    st.query_params["thread"] = thread_id
    later(desk.send, thread_id, text)


def reset_orders() -> None:
    store.reset_orders()
    st.cache_data.clear()


# Neon is far away, so the page keeps these lists instead of reading them on every click.
load_threads = st.cache_data(ttl=30, show_spinner=False)(store.list_threads)
load_orders = st.cache_data(ttl=30, show_spinner=False)(store.find_orders)


@st.cache_data(ttl=600, show_spinner=False)
def load_history(thread_id: str, checkpoint_id: str, paused: bool) -> list[dict]:
    """The last two arguments change when the thread moves on, which makes Streamlit read it again."""
    return desk.history(thread_id)


def run(action, args) -> None:
    """Run the graph and show each step as it finishes. Every finished step is already saved."""
    try:
        with st.status("Working…", expanded=True):
            for step in action(*args):
                for node, update in step.items():
                    if node != "__interrupt__":
                        for e in update.get("audit_log", []):
                            st.write(plain(f"**{e['actor']}**: {e['event']}"))
    except DeskError as e:
        st.session_state.error = str(e)
    except Exception as e:
        logging.exception("Run failed")
        st.session_state.error = f"The run failed ({type(e).__name__}). Finished steps are saved, so you can continue."
    finally:
        st.cache_data.clear()  # orders may have changed


def show_sidebar(current: str | None) -> None:
    with st.sidebar:
        st.title("Support desk")
        model = "scripted demo model (no LLM)" if settings.demo_model else settings.openrouter_model
        st.caption(f"Saved in Neon Postgres  \n{model}")
        if st.button("New request", icon=":material/add:", width="stretch"):
            st.query_params.clear()
            st.rerun()
        for t in load_threads():
            kind = "primary" if t["thread_id"] == current else "tertiary"
            if st.button(plain(t["title"]), key=t["thread_id"], type=kind, width="stretch"):
                st.query_params["thread"] = t["thread_id"]
                st.rerun()


def show_messages(messages: list[dict]) -> None:
    for m in messages:
        if m["role"] == "agent":
            with st.container(border=True):
                st.caption(m["agent"])
                st.markdown(plain(m["text"]))
        else:
            with st.chat_message(m["role"]):
                st.markdown(plain(m["text"]))


def show_approval(thread_id: str, approval: dict) -> None:
    key, args, order = approval["action_id"], approval["args"], approval["order"]
    count = f" ({approval['position']} of {approval['total']})" if approval["total"] > 1 else ""
    with st.container(border=True):
        st.warning(f"Paused for your approval{count}", icon=":material/pause_circle:")
        st.subheader(TITLES.get(approval["tool"], approval["tool"]))
        if order:
            delivered = f" on {order['delivered_on']}" if order["delivered_on"] else ""
            st.caption(plain(
                f"{order['customer']}, {order['item']}. Total ${order['total']:.2f}, already refunded "
                f"${order['refunded']:.2f}, {order['status']}{delivered}."
            ))
        for name, value in args.items():
            shown = f"${value:.2f}" if name == "amount" else str(value)
            st.markdown(f"**{LABELS.get(name, name)}:** {plain(shown)}")
        comment = st.text_input("Comment (optional)", key=f"comment-{key}")
        yes, no, _ = st.columns([2, 1, 2])
        for column, label, action in ((yes, "Approve", "approve"), (no, "Reject", "reject")):
            column.button(
                label, type="primary" if action == "approve" else "secondary", width="stretch",
                on_click=later, args=(desk.resume, thread_id, key, {"action": action, "comment": comment}),
            )


def show_details(thread_id: str | None, view: dict | None) -> None:
    audit_tab, checkpoint_tab, order_tab = st.tabs(["Audit log", "Checkpoints", "Orders"])
    with audit_tab:
        if not view or not view["audit_log"]:
            st.caption("Nothing yet. Send a request to start.")
        for e in view["audit_log"] if view else []:
            color = "orange" if e["actor"] == "human" else "gray"
            st.markdown(f":{color}-badge[{e['actor']}] **{e['event']}** :small[{clock(e['time'])}]")
            st.caption(plain(e["detail"]))
    with checkpoint_tab:
        started = view and view["checkpoint_id"]
        rows = load_history(thread_id, view["checkpoint_id"], bool(view["approval"])) if started else []
        if not rows:
            st.caption("Nothing yet. Send a request to start.")
        else:
            st.dataframe(
                [{
                    "Step": r["step"], "Next": ", ".join(r["next"]) or "finished",
                    "Paused": "for approval" if r["waiting"] else "", "Time": clock(r["created_at"]),
                    "Checkpoint": r["checkpoint_id"],
                } for r in rows],
                hide_index=True,
            )
    with order_tab:
        st.dataframe(
            [{
                "Order": o["order_id"], "Customer": o["customer"], "Item": o["item"], "Status": o["status"],
                "Total": f"${o['total']:.2f}", "Refunded": f"${o['refunded']:.2f}",
            } for o in load_orders()],
            hide_index=True,
        )
        st.button("Reset the sample orders", on_click=reset_orders)


require_password()
try:
    desk = get_desk()
except Exception as e:  # a missing key or an unreachable database
    st.error(f"The app could not start. {type(e).__name__}: {plain(str(e))}")
    st.info("Check the settings in backend/.env or in Secrets. Then reload this page.")
    st.stop()

todo = st.session_state.pop("todo", None)  # the run that a button asked for
thread_id = st.query_params.get("thread")
if thread_id and thread_id not in [t["thread_id"] for t in load_threads()]:
    st.session_state.error = "This thread does not exist."
    st.query_params.clear()
    thread_id = None
view = desk.view(thread_id) if thread_id else None

show_sidebar(thread_id)
main, side = st.columns([3, 2], gap="large")
with main:
    if not view:
        st.header("What does the customer need?")
        st.write("The agents look up the order and the policy. Refunds, cancellations and emails wait for you.")
        for text in EXAMPLES:
            st.button(text, on_click=open_new, args=(text,), width="stretch")
    else:
        show_messages(view["messages"])
        if todo and todo[0] == desk.send:
            show_messages([{"role": "user", "text": todo[1][1]}])
        if view["approval"] and not todo:
            show_approval(thread_id, view["approval"])
    if error := st.session_state.pop("error", None):
        st.error(plain(error))
    if view and view["stalled"] and not todo:
        st.button("Continue from the last checkpoint", on_click=later, args=(desk.retry, thread_id))
    progress = st.container()
with side:
    show_details(thread_id, view)

waiting = bool(todo or (view and view["next"]))
hint = "Finish the request above first" if waiting else "Describe the request"
if text := st.chat_input(hint, disabled=waiting):
    if thread_id:
        later(desk.send, thread_id, text)
    else:
        open_new(text)
    st.rerun()

if todo:
    with progress:
        run(*todo)
    st.rerun()
