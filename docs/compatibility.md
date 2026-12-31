# Gateway and Knowledge compatibility

The [contract pins](../contracts/servers.lock.json) identify the source revisions
and extensions used for offline checks. The [Gateway](#gateway) and
[Knowledge](#knowledge) checks cover independent servers.

## Gateway

The installed Gateway, its policy and the connected account determine
which operations are available.

| Gateway | Verified scope | Limits |
| --- | --- | --- |
| 0.18.0 | [Base catalog](../contracts/gateway.tools.json) with 25 tools and [six write outputs](../contracts/gateway-write-responses.json). | The historical write validator defaults to this contract. Create and update inputs exclude null field values. |
| 0.19.0 | [Three CMDB tools](../contracts/gateway-cmdb.tools.json) add an exact instance read and two create planners. | AR entry IDs and native CMDB instance IDs have separate meanings. |
| 0.19.2 | All 28 input and output schemas matched 0.19.0 in an offline comparison. | The update schema still excludes null field values. |
| 0.20.0 | [Versioned write contract](../contracts/gateway-0.20.0-writes.json) and a [live DEV test](#live-dev-test) of one optional CHAR field through Codex Desktop. | Only a single-field update can request native clear. The live result applies to this workflow in the tested client. |

### Reviewing a clear

Gateway 0.20.0 adds JSON `null` to the values accepted by `plan_update_entry`.
Six plan outputs also expose an optional `precondition` and allow nullable
proposed values. The shared output type does not authorize a null in a create.
The [controlled change procedure](../skills/helix-controlled-form-change/SKILL.md)
requires one optional CHAR field with a readable current string. An omitted
field, `""`, `"NULL"` and JSON `null` are distinct.

Display the original string exactly, the proposed null and the Modified Date
token. Preserve `create_backend` and `instance_id` when present, including
explicit nulls. After a later human approval, retrieve the same pending plan
and compare every reviewed field before one attempt. A mismatch stops the
change. Missing or conflicting native verification leaves the outcome unknown.
Never retry an uncertain write. See [security and approvals](../SECURITY.md).

### Live DEV test

**Passed on 2026-12-31.** The connected Codex Desktop session used an installed
Gateway 0.20.0 package. The operator confirmed the scope and reviewed possible
workflow, notification and reconciliation effects. A bounded query found one
visible synthetic CI in the selected class and dataset. The field definition
confirmed an optional stored CHAR field. The definition used a cached field
catalog. Exact AR and native CMDB reads both returned an explicit null.

The test used two independent plans because clearing requires a current
string. For each plan the user reviewed the full proposal and approved it
in a later turn. Each `get_write_plan` lookup matched the displayed pending
plan, including its identity, expiry, original and proposed values, and
precondition. The clear used the new token from the second plan.

| Step | Gateway receipt | Native field verification | Independent reads |
| --- | --- | --- | --- |
| Set temporary text | One update, `applied`, `reused_result=false` | `matched` for the sole field | `get_entry` and `cmdb_get_instance` returned the approved text. |
| Restore null | One update, `applied`, `reused_result=false` | `matched` for the sole field | Both reads returned the field explicitly with JSON `null`. |

Gateway reported uncached plan lookups, native verification and independent
reads in both steps. The reads matched the same entry, dataset and instance.
Neither step required a retry. The final checks established restoration of
the selected field at read time. Other fields, downstream effects, future
reconciliation and other clients remain unverified. This summary excludes
operational identifiers, plan contents and record data.

## Knowledge

| Knowledge | Role | Verified scope |
| --- | --- | --- |
| [1.31.9](https://github.com/hvolckaert/helix-mcp-knowledge/commit/a5fb9e159d87173feb0724f00444692982699911) | Pinned reference | The [static catalog](../contracts/knowledge.tools.json) records nine tool signatures. The in-memory catalog matched their names, arguments, required fields and defaults. |
| [1.31.10](https://github.com/hvolckaert/helix-mcp-knowledge/commit/e0ebaeb165dd505c88a9db204c9a67a36a4a968a) | Compatibility check | All nine input schemas and all nine output schemas matched the in-memory reference. Six read operations passed on both revisions. |

### How Knowledge was checked

On 2026-12-31, each Git revision ran separately with Python 3.12.3, MCP 2.2.0
and Pydantic 2.13.5. An in-memory MCP client called `tools/list` against
each server's temporary test application with automatic updates, watching and
synchronization disabled. The comparison used the same capture method for
both revisions. The static catalog alone cannot verify output schemas.

The six Knowledge request and response pairs in the [catalog fixtures](../tests/fixtures/knowledge-catalog-calls.json)
and [mixed MCP fixtures](../tests/fixtures/mcp-calls.json) validated against
both sets of schemas. A separate exercise used synthetic indexes from the
Knowledge test suite to check the following behavior on each revision.

- `list_products`, `list_versions` and `list_projects` returned the expected catalog entries.
- `get_sync_status` returned the requested project's indexed document count.
- `search_docs` returned the expected result in the selected project. Calling
  `get_section` with that result's chunk ID returned the same document and selected chunk with content.

The remaining three tools received schema checks only. These results cover
local fixtures. Deployed permissions, network transport, real indexes and
retrieval quality remain unverified. The reference stays at 1.31.9.

## Offline validation

The Gateway live test and in-memory Knowledge checks ran separately from CI. To validate a fictional transcript or
compare local catalog captures, use the development dependencies and run

```sh
python -m scripts.validate_write_fixture --gateway-version 0.20.0 tests/fixtures/write-clear.json
python -m scripts.compare_contracts --baseline base.json cmdb-only.json --candidate gateway.json
python -m scripts.compare_contracts --baseline knowledge-1.31.9.json --candidate knowledge-1.31.10.json
```

The comparator reads UTF-8 JSON files with a `tools` object keyed by unique
tool name. Each entry has an `input_schema` and optionally an `output_schema`.
Compare captures from the same method. Combine disjoint catalogs only.
Exit codes are 0 for no detected differences, 1 for differences requiring
review and 2 for invalid input. The check compares definitions and references
in place and never fetches external references. A structural difference can
reflect equivalent schema rewrites. A match cannot establish runtime behavior.
