# Hooli agents

Three engineering agents built from Dagster community components. They run as their own code location (`hooli_agents`) in the same Dagster+ deployment as the pipelines they watch (`data-eng-prod`). A bad agent change only redeploys its own location; the other locations are untouched.

| Agent | Starts when | What it does |
|---|---|---|
| `bug_fixer` | a run fails in the watched code location | finds the cause in the code and opens a fix pull request |
| `pr_reviewer` | an agent pull request opens | scores risk in code; approves low-risk changes, asks a person (a Slack reaction) for the rest |
| `improvement_advisor` | on a schedule you set, or by hand | reads the deployment and files findings as pull requests, GitHub issues or Linear tickets |

Each agent writes an outcome asset (`status`, `summary`, `filed`, `would_file`, `refused`, `decisions_for_you`).

`improvement_advisor_pipeline_*` is the same advisor written as an `agentic_pipeline`: fixed tool calls gather the facts, one tool loop reads code and proposes findings, a verify step checks them, and filing is a deterministic `open_issue` call per finding. Its weekly sensor (`weekly_improvement_review_pipeline`) is stopped; turn it on and stop `weekly_improvement_review` to switch over.

## Layout

There is no hand-written Python beyond `definitions.py`, which loads the defs folder. Everything else is a component in YAML:

- **Agents and tools** (`src/hooli_agents/defs/agents/*/defs.yaml`): the three agents, the Slack replies, the skill, and the tool servers (`repo_tools_gh`, `evidence_tools`, `discovery_tools`, `dagster_plus`).
- **Sensors** (`defs/sensors/*/defs.yaml`): the failure, pull request, approval, ticket and weekly review sensors. `dg list components` shows the types.

## What they watch, and what they change

- **Watched locations:** the failure sensor (`defs/sensors/failed_run_trigger`) watches every code location except `hooli_agents`, so a failing agent never starts the bug fixer. The advisor reviews every location except `hooli_agents`, one overview per location. Both lists are `exclude_*` settings in the YAML.
- **Branch deployments:** the sensors do nothing there, so a PR does not double-post announcements.
- **Changed repository:** the agents change one repository only, set as `repo` and `base_branch` in the tool and sensor YAML (this repo, `master`). Every merge here deploys to production, so `auto_merge` is `false` and a person presses it.
- **Protected files:** `.github/`, `pyproject.toml`, requirements, `uv.lock`, `Dockerfile`, `setup.*` and `dagster_cloud*` files are never changed by an agent, in any project folder. A change is low risk only if it is at most 2 files and 30 lines, under a `src`, `tests` or `docs` folder, and checks pass; the reviewer can approve only those.
- **Skill:** `bug_fixer` and `improvement_advisor` load the `dagster-expert` skill, fetched from `dagster-io/skills` (so the image needs `git` and network access) the first time an agent uses it.

## Setup

1. In Dagster+, set these as environment variables on `data-eng-prod`, scoped to the `hooli_agents` code location (secrets as secrets):

| Variable | Purpose |
|---|---|
| `OPENAI_API_KEY` | model key used by the agents (change `model` and `api_key_env_var` in the agent YAML to switch provider) |
| `SLACK_BOT_TOKEN` | posts announcements and reads reactions |
| `ENG_GITHUB_TOKEN` | token for the author identity (opens pull requests and issues) |
| `ENG_REVIEWER_GITHUB_TOKEN` | a second GitHub login that approves, since GitHub does not let an author approve their own pull request |
| `ENG_DAGSTER_API_TOKEN` | Dagster+ token for the advisor's evidence tools and the re-run after a merge |
| `DAGSTER_PLUS_MCP_URL` | URL of the Dagster+ MCP server used by `bug_fixer` for run logs (`https://mcp.agent.dagster.cloud/mcp`) |
| `DAGSTER_PLUS_ORG`, `DAGSTER_PLUS_BEARER` | the MCP server's organization header (`hooli`) and authorization header (`Bearer <token>`) |

## Practice mode

Set `ENG_SHADOW=practice` (the `practice_mode_env_var` in `repo_tools_gh`) and filing tools record what they would file and change nothing. Scope the variable to **branch deployments** in Dagster+: an agent change arrives as a pull request, its branch deployment runs the agents in practice mode, and merging promotes it to `data-eng-prod`, where the variable is unset. The value must be a word; a number-like value is stored as an integer and the location will not load.

## Develop

```
cd hooli-agents
uv sync --extra dev
DAGSTER_PLUS_MCP_URL=http://localhost/mcp uv run dg check defs
uv run pytest tests
```

## Deployment

`hooli_agents` is a location in `dagster_cloud.yaml` and in `.github/workflows/deploy-dagster-cloud.yml`, built and deployed like the other locations when `hooli-agents/**` changes.

Run pods get 4G of memory and 1 CPU (`container_context` in `dagster_cloud.yaml`). A change to `dagster_cloud.yaml` redeploys this location, because the limits only apply when the location is redeployed.

## Answering business questions with verified numbers

The Slack assistant (`slack_assistant`) answers questions about a synthetic 8-table warehouse (customers, products, orders, order items, refunds, subscriptions, support tickets, marketing spend; about 68,000 rows) from business definitions kept in a GitHub repo (`eric-thomas-dagster/context-repo-demo`, branch `hooli-warehouse`, `context/`: 8 table files, 14 metrics, a glossary, instructions and golden questions in `evals/`), and turns corrections into pull requests on that repo (branches start with `context/`, never merged by the agent).

Before it replies with a business number it must submit an answer artifact: the metric, the definition file, the numbers and the context commit. Verifiers reject an unknown metric, a wrong definition file, numbers the answer does not state, numbers that do not reproduce, and a stale context commit. Two LLM judges check that the answer cites its definition and asserts nothing the evidence cannot support. Each submission is recorded in a ledger (`CheckpointComponent`, `ledger: s3://hooli-demo/answer-receipts`) and becomes a partition of `analyst_artifact`; `analyst_accepted` builds only from accepted ones. A blocking check on `slack_assistant` (`analyst_checkpoint_gate`) fails when an answer used data but no artifact was accepted, which also skips the reply. `analyst_artifact` depends on `context_analyst_corpus`, so a merged context change marks earlier artifacts stale.

The warehouse is treated as an external database: the Dockerfile builds `/opt/dagster/warehouse/warehouse.duckdb` into the image from the eight seed specs in `warehouse/` (`scripts/build_warehouse.py`, `SeedDataAssetComponent`), so every pod has the same data and nothing in the location rebuilds it; dates are stored as ISO text. Metrics and the context commit are read from the context repo, and numbers are reproduced through the context SQL server. Components: `ContextSqlToolServerComponent` (read-only SQL tools that follow the context repo), `CheckpointComponent`, `CommitWatchSensorComponent` (`context_analyst_repo_head_sensor`).

Settings: the ledger URL in `analyst_checkpoint/defs.yaml` (`s3://hooli-demo/answer-receipts`, needs write access for the agent's AWS role), `CONTEXT_GITHUB_TOKEN` (read and open pull requests on the context repo), `CONTEXT_GITHUB_USER` (login for the corpus, not secret), `OPENAI_API_KEY`. `context_analyst_repo_head_sensor` is stopped by default; `analyst_checkpoint_sensor` runs by default.

## Dagster docs knowledge base

The assistant answers Dagster how-to questions from a searchable copy of the Dagster guides before it falls back to the `dagster_expert` skill. `dagster_docs_pages` (`SitemapCrawlerIngestionComponent`) crawls the guides, getting-started, tutorial and migration pages from the public docs sitemap (`https://dagster.io/docs/sitemap.xml`; about 230 pages, 2 minutes). `dagster_docs_kb` (`ContextEngineeringPipelineComponent`) splits them into 500-character chunks, drops short and duplicate chunks, embeds them with `text-embedding-3-small` and writes them to a LanceDB table on S3 (`DOCS_KB_URI`, default `s3://hooli-demo/knowledge`, table `dagster_docs`). `dagster_docs_search` (`HybridKnowledgeSearchServerComponent`, vector only) is the tool the assistant calls; each passage's `doc_id` is the page URL, which the assistant cites.

Materialize `dagster_docs_pages` and `dagster_docs_kb` once after the first deploy, and again whenever the docs should refresh; the assistant cannot answer from the knowledge base until the table exists. Both need `OPENAI_API_KEY` and read and write access to the bucket. The image carries `lancedb`, `pyarrow`, `dlt`, `beautifulsoup4` and `tabulate` for this. Ratings feed back into the index. The search server records which chunks each answer retrieved, and `slack_assistant_reply` turns a 👍 or 👎 reaction on the answer into an outcome; both write to Snowflake (`TESTDB.CONTEXT_RECEIPTS`, role `TESTDB_WRITER`, using `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER` and `SNOWFLAKE_KEY`; the schema must already exist). When `dagster_docs_kb` rebuilds it reads those receipts and flags chunks that have at least 5 retrievals and 3 ratings with a mean below -0.3, and the search tool stops returning them. The Slack app needs the `reactions:read` scope. Reactor emails are not stored.

## Asking the Slack assistant

People @-mention the bot in the channel, and `ask_hooli` (`SlackAgentRequestSensorComponent`, stopped until you start it) launches `slack_assistant` plus `slack_assistant_reply` for that thread. Replies in a thread the bot already answered launch it again, so follow-ups work. The agent reads the thread with `get_thread`, says which kind of question it treated it as, and uses only that kind's tools: the Dagster+ MCP (read-only `list_*` and `get_*`) for platform questions, the context SQL tools with an answer artifact for business data, the `dagster_expert` skill for how-to questions, and the PR tools for a context correction (it opens a pull request and never merges). Charts and files made with the report tools are posted in the thread.

A business number needs an accepted artifact: `analyst_checkpoint_gate` on `slack_assistant` fails the run otherwise, and a short error note is posted by `slack_assistant_reply_failure_watcher`. Metrics are read from the context repo, so a new metric needs no change here. To listen in another channel, copy `defs/slack/ask_hooli_sensor/defs.yaml` with a new `sensor_name` and `slack_channel_id`.
