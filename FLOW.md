# How the system works, from request to finish

This follows one request through the whole system: which route it takes, how it finishes, and where to see the logs. The examples are real runs from 29 Dec 2026. The model's wording and the times change from run to run. Paths are inside `backend/`.

**Contents:** [Big picture](#1-the-big-picture) · [Startup](#2-when-the-app-starts) · [One request, step by step](#3-one-request-step-by-step) · [All routes](#4-all-the-routes-a-request-can-take) · [How a run ends](#5-how-a-run-ends) · [Where to see logs](#6-where-to-see-the-logs) · [Failures](#7-when-something-goes-wrong) · [Which file does what](#8-which-file-does-what)

---

## 1. The big picture

```
 You (browser)
     |  type a request, click Approve or Reject
     v
 streamlit_app.py      the page
     |
     v
 app/service.py        starts, resumes and continues runs
     |
     v
 app/graph.py          the LangGraph graph: supervisor + agents
     |          |
     |          +----> OpenRouter   the AI model (app/llm.py)
     v
 Neon Postgres
     - checkpoints     the state after every step (app/checkpointer.py)
     - desk_ tables    orders, finished actions, thread list (app/store.py)
```

Inside the graph:

```
              START
                |
                v
          +------------+ ---- FINISH ----> END
   +----> | supervisor |
   |      +------------+
   |        |    |    |
   |        |    |    +--> order_agent  ----> back to supervisor
   |        |    +-------> policy_agent ----> back to supervisor
   |        v
   |   action_agent -- no valid proposal --> back to supervisor
   |        | valid proposal
   |        v
   |    approval   (stops and waits for you)
   |        |
   |        v
   +-- execute_action
```

| Node | Its job | Uses the AI model? |
|---|---|---|
| `supervisor` | Decides who works next, or finishes with the answer | Yes |
| `order_agent` | Reads orders with `lookup_order` and `list_customer_orders` | Yes |
| `policy_agent` | Reads the store policy with `search_policy` | Yes |
| `action_agent` | Proposes a refund, a cancellation or an email. It can't run them | Yes |
| `approval` | Stops the run and waits for a person | No |
| `execute_action` | Runs what you approved and skips what you rejected | No |

---

## 2. When the app starts

1. `app/config.py` reads the settings from `backend/.env`.
2. The page asks for the password (`require_password`). Nothing else is shown before that.
3. `get_desk()` in `streamlit_app.py` runs once for the whole server:
   - `store.init_store()` creates the shop tables if they are missing and adds the sample orders.
   - `make_llm()` prepares the connection to the AI model.
   - `make_checkpointer()` creates the checkpoint tables if they are missing.
   - `build_graph()` joins the nodes and edges into the graph.

---

## 3. One request, step by step

The request: **"Refund order ORD-1001 in full, the headphones are faulty."**

### Part A: from the click to the graph

| # | What happens | Where |
|---|---|---|
| 1 | You click the example or type the request | `streamlit_app.py` |
| 2 | A new `thread_id` is made and saved in `desk_threads` | `open_new` → `SupportDesk.create` |
| 3 | The page address becomes `?thread=<thread_id>` | `open_new` |
| 4 | The run is noted as "to do" and the page is drawn | `later` |
| 5 | The service checks that the thread has no unfinished work | `SupportDesk.send` |
| 6 | The graph starts with your message and `step_count = 0` | `SupportDesk._run` |

### Part B: the agents work

After each step the new state is saved in Neon **before** the next step starts, and the page shows a line in the **Working…** box.

| Time | Node | What it did in the real run | What it changed in the state |
|---|---|---|---|
| 7 s | `supervisor` | "Need order facts for ORD-1001 before considering a refund." | `next_agent = order_agent` |
| 18 s | `order_agent` | Used `lookup_order` and reported the facts | Added a report to `messages` |
| 21 s | `supervisor` | "Need refund policy before proposing a full refund." | `next_agent = policy_agent` |
| 33 s | `policy_agent` | Used `search_policy`: a faulty item can be refunded within 90 days | Added a report to `messages` |
| 37 s | `supervisor` | "Propose a full refund of $89.99." | `next_agent = action_agent` |
| 42 s | `action_agent` | Proposed `issue_refund` for $89.99. The code checked it against the shop's rules | Added the proposal to `messages` |
| 42 s | `approval` | `interrupt()` stopped the graph | Nothing yet. **The run is paused** |

Every node also adds a line to `audit_log`.

### Part C: the pause

- No code is running for this request now. The state is safe in Neon.
- The page shows the approval box with the order, the amount and the reason.
- **No money has moved.** The Orders tab still shows $0.00 refunded.
- You can close the app and come back tomorrow. The request will still be waiting.

### Part D: you click Approve

| # | What happens | Where |
|---|---|---|
| 1 | The page sends `{"action": "approve", "comment": ""}` | `show_approval` |
| 2 | The service checks that this is still the current approval | `SupportDesk.resume` |
| 3 | The graph wakes up with `Command(resume=...)` | `SupportDesk.resume` |
| 4 | `approval` runs again from its first line, gets your answer and saves it in `decisions` | `app/graph.py` |
| 5 | `execute_action` does the refund. The refund and its `action_id` are saved together, so it can't happen twice | `store.run_action` |
| 6 | `supervisor` reads "Refunded $89.99 on ORD-1001." and chooses `FINISH` | `app/graph.py` |
| 7 | The graph reaches `END` and the page shows the final answer | `streamlit_app.py` |

After the approval this took about 12 seconds.

> "The full refund of $89.99 for order ORD-1001 has been completed..."

---

## 4. All the routes a request can take

The supervisor chooses the route with the AI model, so the order can vary. These are the usual routes.

| You ask | Usual route | Result |
|---|---|---|
| **A question.** "Can Sara Malik still return her running shoes?" | supervisor → order_agent → supervisor → policy_agent → supervisor → END | An answer. No approval |
| **An allowed action.** "Refund order ORD-1001 in full, the headphones are faulty." | ... → action_agent → **approval** → execute_action → supervisor → END | Done after you approve |
| **Two actions.** "Cancel ORD-1002 and email the customer to confirm." | ... → action_agent → **approval (1 of 2)** → **approval (2 of 2)** → execute_action → supervisor → END | Both run after your second decision |
| **Against the policy.** "Refund ORD-1003 in full, the customer just changed their mind." | supervisor → order_agent → supervisor → policy_agent → supervisor → END | Refused with a reason. No approval |
| **An impossible action** that the model still proposes, such as cancelling a shipped order | ... → action_agent → supervisor → END | Blocked by the code. It never reaches you |
| **You click Reject** | approval → execute_action → supervisor → END | Nothing runs. The answer says it was rejected |

**Who decides at each fork?**

| Fork | Decided by |
|---|---|
| After `supervisor` | The state field `next_agent`, which the AI model filled in |
| After `action_agent` | The code: if there is a valid proposal go to `approval`, otherwise back to `supervisor` |
| At `approval` | You |

---

## 5. How a run ends

| Ending | How you recognise it |
|---|---|
| **Finished** | The answer is shown and the chat box is open again. The newest row in the Checkpoints tab says `finished` |
| **Paused** | The yellow "Paused for your approval" box |
| **Failed or cut off** | The button **Continue from the last checkpoint** |
| **Step limit** | "I stopped after 8 steps without finishing." This stops endless loops |

---

## 6. Where to see the logs

| You want to see | Look here |
|---|---|
| What is happening right now | The **Working…** box on the page |
| Who did what, and why | The **Audit log** tab |
| Every saved step | The **Checkpoints** tab |
| Whether the shop really changed | The **Orders** tab |
| The full details of an error | The **terminal** where you started Streamlit |
| The raw saved data | **Neon's SQL Editor** |
| The exact prompts, model replies, tool inputs and timings | **LangSmith** (optional) |

### Audit log tab

The best place to follow a request. This is the real log of the refund (shortened):

```
supervisor     | route to order_agent  | Need order facts for ORD-1001 before considering a refund.
order_agent    | report                | tools used: lookup_order
supervisor     | route to policy_agent | Need refund policy before proposing a full refund...
policy_agent   | report                | tools used: search_policy
supervisor     | route to action_agent | Propose a full refund of $89.99 for order ORD-1001...
action_agent   | proposed              | issue_refund (order_id: ORD-1001; amount: 89.99; ...)
human          | approve               | issue_refund (order_id: ORD-1001; amount: 89.99; ...)
execute_action | executed              | Refunded $89.99 on ORD-1001.
supervisor     | route to FINISH       | The full refund of $89.99 ... has been completed...
```

| Event | Meaning |
|---|---|
| `route to ...` | The supervisor chose the next agent, with its reason |
| `report` | A reader agent finished; it lists the tools used |
| `proposed` | An action was proposed and passed the checks |
| `blocked proposal` | The code stopped an impossible action |
| `approve` / `reject` | Your decision |
| `executed` | The action ran |
| `not run` | You rejected it, so it was skipped |
| `already done` | The same action was repeated and safely ignored |
| `failed` | An approved action was no longer possible |
| `step limit` | The run was stopped after 8 supervisor steps |

With two approvals, your first decision appears in this tab only after the second one, because `approval` writes its log when all the decisions are made.

### Checkpoints tab

One row for each saved step, newest first. **Next** is the node that runs after that point. For the refund, from oldest to newest:

```
Step -1  next: __start__
Step  0  next: supervisor
Step  1  next: order_agent
Step  2  next: supervisor
Step  3  next: policy_agent
Step  4  next: supervisor
Step  5  next: action_agent
Step  6  next: approval         <- paused for approval
Step  7  next: execute_action
Step  8  next: supervisor
Step  9  finished
```

### Terminal

Normal steps are not printed here. When a run fails, it shows `Run failed` and the full Python error. The page shows only a short message.

### Neon's SQL Editor

| Table | What it holds |
|---|---|
| `desk_threads` | One row for each request, with its `thread_id` and title |
| `desk_orders` | The shop's orders |
| `desk_actions` | Every refund, cancellation and email that really ran |
| `checkpoints` | One row for each saved step |
| `checkpoint_blobs`, `checkpoint_writes` | The saved values themselves, in a binary format |

Your latest requests:

```sql
SELECT thread_id, title, created_at FROM desk_threads ORDER BY created_at DESC LIMIT 5;
```

The saved steps of the latest request:

```sql
SELECT metadata->>'step' AS step, checkpoint->>'ts' AS saved_at, checkpoint_id
FROM checkpoints
WHERE checkpoint_ns = ''
  AND thread_id = (SELECT thread_id FROM desk_threads ORDER BY created_at DESC LIMIT 1)
ORDER BY checkpoint_id;
```

`checkpoint_ns = ''` keeps only the main graph. Without it you also see the internal steps of `order_agent` and `policy_agent`.

The actions that really ran:

```sql
SELECT done_at, tool, result FROM desk_actions ORDER BY done_at DESC LIMIT 10;
```

The audit log is part of the saved state in binary form, so read it on the page and not with SQL.

### LangSmith (optional)

LangSmith records what happens *inside* each step: the full prompt, the model's reply, and every tool call with its input and output. LangGraph sends this by itself. The app only loads the `LANGSMITH_` settings from `.env` (`app/config.py`).

1. Set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in `backend/.env`, then restart the app.
2. Send a request, then open https://smith.langchain.com and the project **sp-project-3-local**. The newest trace is named `LangGraph`. Its metadata has the same `thread_id` as the page address.
3. A request with an approval makes more than one trace: one up to the pause, and one after each decision.

- **It only watches.** Pausing and resuming still depend on the checkpoints in Neon. If LangSmith is down, the app still works.
- **403 Forbidden in the terminal** means LangSmith refused the API key, so no traces are saved. The app is not affected.
- The prompts and order details are sent to LangSmith. The customers here are made up; don't do this with real ones without permission.

---

## 7. When something goes wrong

| Problem | What the system does | What you do |
|---|---|---|
| The AI model fails | Tries the step up to 3 times, then shows an error | Click **Continue from the last checkpoint** |
| You reload or click elsewhere during a run | The run is cut off, but finished steps are saved | Open the thread and click **Continue** |
| The program is closed | Same as above | Start the app, open the thread and click **Continue** |
| The program is closed during a pause | Nothing is lost | Open the thread and click Approve or Reject |
| Neon can't be reached | The page shows an error; nothing can be saved or read | Check the internet, then reload |

**Continue** loads the last checkpoint and runs only what is left. Finished steps are not repeated. The step that was cut off runs again from its start.

---

## 8. Which file does what

| File | Its part in the flow |
|---|---|
| `streamlit_app.py` | The page: input, buttons, Working box and tabs |
| `app/service.py` | `create`, `send`, `resume`, `retry`, `view`, `history` |
| `app/graph.py` | All the nodes and the edges between them |
| `app/state.py` | The shared state and how updates are merged |
| `app/schemas.py` | The allowed shapes of a route, a tool input and a decision |
| `app/prompts.py` | The instructions for the supervisor and each agent |
| `app/tools.py` | The read-only tools, and the descriptions of the critical ones |
| `app/store.py` | The shop: orders, rules, finished actions and the thread list |
| `app/checkpointer.py` | Saves the state in Neon after each step |
| `app/db.py` | The connections to Neon |
| `app/llm.py` | The connection to the AI model |
| `app/demo_model.py` | The scripted model for `DEMO_MODEL=true` |
| `app/config.py` | The settings from `.env`, including LangSmith's |
| `data/policy.md` | The store policy that `policy_agent` reads |

See also `README.md` for setup.
