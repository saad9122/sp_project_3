# Support desk: a supervisor multi-agent workflow in LangGraph

A supervisor routes each request to an order, policy or action agent. Refunds, cancellations and
emails pause for a person's approval. Every step is saved in Neon Postgres, so a
paused request survives a restart. The shop is simulated: no real money or email is involved.

The project is Python only. One Streamlit app is the interface and runs the LangGraph graph.

For the full flow of a request, and where to see the logs, read `FLOW.md`.

## Set up

1. Copy `backend/.env.example` to `backend/.env` and fill it in. `DATABASE_URL` is the Neon connection string.
2. Install the packages:

       cd backend
       python -m venv .venv
       .venv\Scripts\pip install -r requirements.txt

## Run

    cd backend
    .venv\Scripts\streamlit run streamlit_app.py --server.address localhost

It opens http://localhost:8501. Sign in with `APP_PASSWORD` from `backend/.env`. The app stays
locked if no password is set. Reloading the page asks for it again.

The orders and the thread list are in Neon too, in tables that start with `desk_`. The Orders tab has
a button that restores the sample orders with fresh dates.

To try the interface without a key or a model, set `DEMO_MODEL=true` in `backend/.env`. It always
plays the same refund case.

## Deploy on Streamlit Community Cloud

1. Push this folder to a GitHub repository. `.gitignore` keeps `.env` out; check that it is not there.
2. On https://share.streamlit.io create an app from the repository, with the main file
   `backend/streamlit_app.py`. In the advanced settings choose Python 3.14, or the newest offered.
3. Paste this into Secrets, with your own values, above any `[section]`:

       OPENROUTER_API_KEY = "..."
       OPENROUTER_MODEL = "nvidia/nemotron-3.5-super-vl:free"
       DATABASE_URL = "..."
       APP_PASSWORD = "..."

The local app and the deployed one share the same data when they use the same `DATABASE_URL`.

## Check (from `backend`)

    .venv\Scripts\python -m scripts.persistence_check

This pauses a run in one process and resumes it in another. It needs internet and works in a temporary
schema in Neon, so it never touches the real orders or threads.

## Where things are

- `backend/app/state.py`: the custom state and its reducers
- `backend/app/schemas.py`: routing, tool input and approval schemas
- `backend/app/graph.py`: the agents, the approval interrupt and the graph
- `backend/app/checkpointer.py`: saves every step in Neon
- `backend/app/store.py`: the simulated shop in Neon, which runs each approved action only once
- `backend/app/service.py`: starts, resumes and continues threads
- `backend/streamlit_app.py`: the interface
