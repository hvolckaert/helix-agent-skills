# Install the thirteen Helix skills

OpenClaw (including its Telegram agent), Codex and Claude Code use the same thirteen folders from [skills/](../skills/README.md). The installation includes Asset Inventory, Atrium Integrator diagnostics, SQL Investigator and Controlled Form Change. Atrium Integrator covers historical failures, current execution and step throughput. Each description matches a task in ordinary language. The client chooses the skill using its own discovery mechanism.

## Choose where the client looks for skills

| Client | All agents or projects for this user | One project or workspace |
| --- | --- | --- |
| OpenClaw | `~/.openclaw/skills` with the default state directory | `<workspace>/skills` |
| Codex | `~/.agents/skills` | `<project>/.agents/skills` |
| Claude Code | `~/.claude/skills` | `<project>/.claude/skills` |

Use the file system of the running client. For OpenClaw in WSL, run the command inside the same Linux distribution as the Telegram agent. For a custom OpenClaw state directory, use its shared `skills` subdirectory. Check for higher-priority workspace copies with the same names if an old description still appears. For another Agent Skills client, select the directory its documentation specifies for complete skill folders.

## Install and verify

Use Git, Python 3.12 or newer and a Git checkout of this repository. Run the following from the checkout at the reviewed commit. This example selects the shared OpenClaw directory.

```sh
git rev-parse HEAD
skills_dir="$HOME/.openclaw/skills"
python3 -m scripts.install_agent_skills install "$skills_dir"
python3 -m scripts.install_agent_skills status "$skills_dir"
```

For Codex set `skills_dir="$HOME/.agents/skills"`. For Claude Code set `skills_dir="$HOME/.claude/skills"`. The installer reads the files committed at `HEAD`, prints the library version, revision, count and bundle SHA-256, and manages only the Helix folders in the manifest. Finish any active plan review before replacing files. Start a fresh client conversation after installation. In OpenClaw, `openclaw skills list --json` shows the discovered skills. Check that the thirteen `helix-` entries are eligible and come from the intended directory.

OpenClaw's standard discovery settings allow both natural-language selection and explicit invocation. The bundle uses the portable `SKILL.md` descriptions for SQL and CI changes across all clients. Existing client settings determine which tools and targets each agent can use.

### Skill selection in OpenClaw

If a workspace answers Helix requests without opening the procedure, add the following guidance to its existing `AGENTS.md`. This uses the resolved catalog path for both managed and workspace installations.

> For a Helix request that matches an installed skill, open its SKILL.md at the location listed in the active skill catalog before answering. Use the available local file reader, including for follow-ups about counts, status or a displayed plan. Resolve references relative to the selected SKILL.md. Expand a user-relative path for the account running the client. If the reader returns an error, report the file and the observed error. Base any remaining conclusions on the supplied evidence.
>
> Select the procedure by the requested deliverable. Use Technical Documenter for an internal report on observations and their sources. Use Knowledge Curator for a resolution review note or a reusable knowledge article. For an incident status question without a requested document, use Incident Troubleshooter.

## Use a selected environment

For example, ask **“In QA, show the visible fields of the incident form without reading incidents.”** A live operation uses the selected target and the permissions granted to that connection and account. The pinned Gateway contract lists `dev`, `qa` and `prod`. The skills use the actual targets exposed by the connection for authorized data, including real records. If the target is unclear, the agent asks. If access is denied, it reports the limitation. Knowledge searches use their own authorized documentary scope.

For SQL or an individual write, the agent shows the Gateway plan and ends the turn. An authorized human may approve or reject that plan in a later message in the same chat. Before a single execution or application the agent retrieves and checks the matching pending, unexpired plan. A changed plan requires its own approval. Other client/target combinations depend on their actual MCP connection, rights and approval support.

## Update or restore

To update from a clone with a configured remote, fetch and inspect the intended revision first. In a clean installation checkout, substitute the reviewed commit hash below, then run the installer against the same destination.

```sh
git fetch origin
read -r reviewed_commit  # Enter the commit hash you reviewed.
git switch --detach "$reviewed_commit"
python3 -m scripts.install_agent_skills install "$skills_dir"
python3 -m scripts.install_agent_skills status "$skills_dir"
```

To restore the immediately preceding contents, run the rollback from the checkout used for the update. Rollback also restores a previous manual installation or an initially empty destination.

```sh
python3 -m scripts.install_agent_skills rollback "$skills_dir"
python3 -m scripts.install_agent_skills status "$skills_dir"
```

A repeat installation of identical files keeps the previous rollback point. Status shows the digest of the files currently on disk and reports local modifications. The installer keeps its receipt and snapshots in a private sibling directory (for example, `.skills-helix-install` beside `skills`). Retain it for rollback and keep any local customizations in those snapshots private. If a switch is interrupted, rerun install to finish the requested installation or run rollback to recover the prior state. Open a fresh conversation and check discovery after either action.
