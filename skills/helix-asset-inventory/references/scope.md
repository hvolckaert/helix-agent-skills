# Asset forms, joins and counts

Use the target explicitly selected for this task. When it is unclear, ask for the environment. If the account lacks permission for a form, field or qualification, identify the affected result. Each total describes the records visible to that account.

## Resolve the fields on each form

BMC documents the standard `AST:ComputerSystem` join between `BMC.CORE:BMC_ComputerSystem` and `AST:Attributes`. The standard dataset field originates on `BMC.CORE:BMC_BaseElement` (field 400127400), inherited by the CI class. The standard asset lifecycle field originates on `AST:Attributes` (field 7). The join exposes its own field names. This mapping comes from Asset Management 25.1 documentation. It does not identify the deployed release. [Asset form hierarchy](https://docs.helixops.ai/bin/Service-Management/IT-Service-Management/BMC-Helix-ITSM-Asset-Management/asset251/Getting-started/Key-concepts/Asset-forms-and-their-hierarchy/) · [Asset search field mappings](https://docs.helixops.ai/bin/Service-Management/IT-Service-Management/BMC-Helix-ITSM-Asset-Management/asset251/Planning/Adding-indexes-for-improving-asset-search/)

Use `list_form_fields` on each selected form and look up candidate field IDs with `get_form_field_definition`. Verify the visible names, IDs, stored types and suitability for filtering. Check for display-only, temporary and similarly named fields. For each filter record both the join field and its parent field when verified. Use `get_form_field_selection_values` on the join's own lifecycle field ID. Require an unambiguous label/code pair on this form. A label such as *In Inventory* may have a different code on another form. An unresolved mapping leaves that form's count unknown.

A catalog of visible names and types cannot prove a custom form's parents, join type, cardinality or keys. Use verified deployed join information from an authorized source before attributing a field or explaining an absence. A count on a custom form can still proceed if both filter roles and their values are independently established.

## Count visible asset rows

Use the [Gateway request template](count-reads.json). Bind field identifiers from the catalog, the dataset as an exact quoted AR string literal, and the status as the verified integer selection. Escape literals using the target's supported AR syntax. Never interpolate untrusted qualification fragments. Stop if the binding cannot be represented safely. Apply any additional operator scope, including a requested time window, at source as well. For each requested form, use `query_form` with `include_total: true`, `limit: 1`, `offset: 0` and only the lifecycle field in the projection.

Check the response target, form, page and provenance against the request. Read the native `total`. A one-row page can stand for many records. An empty page and an explicit zero total establish zero. An omitted or null total, invalid or contradictory result, timeout or denial leaves that count unconfirmed. Keep a successful count for another form even if this one fails. Never infer total from page size or count all CIs on a base form as a substitute.

## Partition a timed-out count

After a timeout, use partitioned reads only within the authorized scope and budget. Discover the stored, queryable creation-time field on the same asset form, its precision and time zone. Bind typed AR date/time literals at that precision. Choose a bounded number of ranges and a call limit before reading. Keep the original dataset, lifecycle and any other filters on **every** request. Append the applicable partition filter from the template with AND and parentheses. Keep the projection, limit and request for total unchanged.

- For a bounded period cover exactly the requested interval with adjacent half-open ranges [start, end). A boundary record belongs in the range that starts there. Respect the original endpoint semantics and field precision.
- For all dates cover both unbounded tails plus the null-date bucket. Null dates are outside an explicitly dated window.
- Track ranges by form, predicates, observation and bounds. If a range times out, split only that range if budget permits. Replace its parent with successful children. A retried observation of one range contributes at most once.
- Sum only disjoint leaf ranges with explicit successful totals. Missing totals, denied or exhausted ranges, overlaps and detected changes leave a partial result. Report which ranges succeeded, the covered subtotal if safe and which ranges are unresolved. A permission denial cannot be worked around by splitting the query.
- Report the earliest and latest data-read times and cache states. Even complete coverage gives a sum over the observation interval. Separate reads do not establish a single consistent snapshot. If consistent point-in-time evidence was requested, explain this limit.

The optional [count checks](../scripts/count_totals.py) accept a request and its matched response, or ordered final leaf ranges for a single verified form and filter. Exclude superseded parents before calling `covered_total`. A return value of None leaves the full total unknown. The same checks work in clients without a script runner.

## Diagnose a missing CI or count unique CIs

Use the [identity read templates](identity-reads.json). Bind the native row field from field 1 on each form. Add the verified join key components to the core projection when needed, and the lifecycle field to the asset projection when checking its value. Build the attributes predicate from every deployed key component with its own typed literal. A two-row identity lookup detects possible multiplicity. Follow additional pages only if necessary and permitted.

1. Verify the exact CI tuple (dataset, class, instance) on the authorized core form and check the same identity in the asset view. For this diagnostic lookup, omit the lifecycle predicate when authorized so a null or different status can be observed. Report which predicates an empty lookup actually tested.
2. Follow the deployed join keys to the verified attributes parent (`AST:Attributes` in the documented standard join) only when both the mapping and lookup are authorized. Keep the CI's native identity, the join key and each form's AR entry ID distinct. Queryable keys can be composite. Use a minimal projection and preserve all candidate rows up to the agreed bound. Use `get_entry` only if the selected row's native AR key is known.
3. Report a visible core CI, an empty asset lookup, a verified unmatched attributes lookup, a returned null lifecycle value, an omitted field and denied access as separate facts. Explain an absent joined row only when the deployed join type, keys, matching scope and visibility support that explanation. A left join can preserve a CI with null projected attributes. Multiple attribute matches can produce more than one joined row.
4. Return per-form row counts by default. If explicitly asked for unique CIs across forms, first verify a common dataset/class/instance identity, preserving the concrete class across parent and subclass views. Within the authorized read budget, request only the identity fields and page the original exact predicates with verified stable ordering and native row keys. Deduplicate complete tuples within and across forms. A missing key, partial page, page drift or unknown overlap leaves a distinct total unconfirmed. Names, a form label and sums of per-form counts cannot resolve overlap.
