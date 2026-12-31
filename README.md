# Helix Agent Skills

Thirteen portable [Agent Skills](https://agentskills.io) for specialists working with BMC Helix, AR System and CMDB. Ask your agent a question in ordinary language, such as “Which values can the Status field take?” or “Which step accounts for the slowdown in this job run?” Each procedure names the evidence to collect and the conclusions it can support.

OpenClaw, Codex and Claude Code install the same skill folders. For live investigations, your client needs an authorized connection to the relevant MCP server. Use [Helix MCP Gateway](https://github.com/hvolckaert/helix-mcp-gateway) for operational data and [Helix MCP Knowledge](https://github.com/hvolckaert/helix-mcp-knowledge) for documentary evidence. The skills can also analyze observations you supply.

## Install

You need Git and Python 3.12 or newer. Clone the repository in the environment where your client runs.

```sh
git clone https://github.com/hvolckaert/helix-agent-skills.git
cd helix-agent-skills
```

If you already have a clone, open it instead. Check the revision with `git rev-parse HEAD` before installing. The installer reads the files committed at `HEAD`. Compare the installed commit with the revision you selected. Several commits can share a package version.

This example installs all thirteen skills for OpenClaw, including its Telegram agent.

```sh
skills_dir="$HOME/.openclaw/skills"
python3 -m scripts.install_agent_skills install "$skills_dir"
python3 -m scripts.install_agent_skills status "$skills_dir"
```

For Codex, set `skills_dir="$HOME/.agents/skills"`. For Claude Code, use `skills_dir="$HOME/.claude/skills"`. The status output reports the installed revision, skill count and bundle digest. Open a fresh conversation after installing. Other clients can use the same complete skill folders in their documented discovery directory. [Installation, discovery, updates and rollback](docs/install-agent-skills.md)

**Try a first question.** In a client with Gateway access to a test environment, ask “In DEV, which values does Status allow on HPD:Help Desk? Use field metadata only.” To try a report with supplied evidence, ask “Write an internal report in English. In this fictional case, two uncached readings returned Status 6. A cached field catalog maps 6 to Cancelled. The transition history is unavailable.”

## Choose a skill

| Task | Skills | Evidence or result |
| --- | --- | --- |
| Check readiness or research a documented procedure | [Context Preflight](skills/helix-context-preflight/SKILL.md), [Knowledge Research](skills/helix-knowledge-research/SKILL.md) | Gateway connectivity and Knowledge index readiness are checked independently. Research cites sections from the authorized documentary scope. |
| Inspect AR metadata or review a query | [AR Schema Explorer](skills/helix-ar-schema-explorer/SKILL.md), [SQL Investigator](skills/helix-sql-investigator/SKILL.md) | Visible fields, enum values and page coverage, or the exact SQL and bounds from a Gateway plan. |
| Investigate CIs, assets and relationships | [CMDB Data Quality](skills/helix-cmdb-data-quality/SKILL.md), [Asset Inventory](skills/helix-asset-inventory/SKILL.md), [CMDB Relationship Auditor](skills/helix-cmdb-relationship-auditor/SKILL.md) | Record versus physical identity, asset counts scoped by dataset and lifecycle, and directed relationships with both endpoints checked. |
| Diagnose a job or incident | [Reconciliation Diagnostics](skills/helix-reconciliation-diagnostics/SKILL.md), [Atrium Integrator Diagnostics](skills/helix-atrium-integrator-diagnostics/SKILL.md), [Incident Troubleshooter](skills/helix-incident-troubleshooter/SKILL.md) | CI participation in a particular reconciliation run, a failing transformation or slowing step, or the verified status and history of an incident. |
| Write a report or prepare a knowledge article | [Technical Documenter](skills/helix-technical-documenter/SKILL.md), [Knowledge Curator](skills/helix-knowledge-curator/SKILL.md) | An evidence-based technical report, or a draft for human review. Curator leaves resolution unconfirmed when the incident lacks an attributable correction and follow-up check. Publication and indexing require a separate administrative action. |
| Review one create or update | [Controlled Form Change](skills/helix-controlled-form-change/SKILL.md) | A Gateway plan for one entry, the human decision and verification of the approved values. |

Gateway enforces the target, account permissions and policies. For SQL and writes, the agent displays the plan and waits for a later human decision. Before a single execution it retrieves the plan and checks its ID, digest, status and expiry. A changed plan requires its own approval. Knowledge uses a separately authorized documentary scope. [Security and approvals](SECURITY.md) · [Per-skill tool manifest](skills/manifest.json)

## Evidence and limits

Gateway 0.20.0 supports clearing one optional CHAR field with JSON `null` in a supervised update. See the [Gateway matrix and DEV test](docs/compatibility.md#gateway) for the approval and verification steps.

[Knowledge 1.31.10](docs/compatibility.md#knowledge) matched the input and output schemas of all nine tools in the 1.31.9 reference. Six read operations also passed with synthetic data in memory.

The procedures look at the authorized records and documentation available to your agent. For example, Atrium Integrator can attribute recorded step throughput to a job through its child transformation. Confirming which step and copy are active at a particular moment also requires a matching live status row. The procedure reports missing evidence when that row is unavailable.

## Validate locally

The offline suite uses Python 3.12 or newer. The installer uses only the Python standard library.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m scripts.ci
```

On Windows use `.venv\Scripts\python.exe`. The suite checks skill format, contracts, approval boundaries and fictional evidence. These tests use local fixtures and do not contact Helix.

Each skill's `tests/cases.json` must match the skill directory, set `synthetic` to `true` and cover positive, negative and security cases. Both `prompt` and `expected` must be nonblank strings. Run `python -m scripts.validate_skills` for the entire library or append one skill directory. Errors identify the file, zero-based row and field without printing the scenario text.

To check how a client selects and uses each procedure, run the [26 fictional skill evaluation cases](docs/skill-evaluation.md). Score skill selection separately from answer quality. These manual exercises run outside CI.

## Distribution

The package version is recorded in the [manifest](skills/manifest.json). The library and its accompanying documentation are available under the [MIT License](LICENSE). Each installable skill folder includes the license and copyright notice.
