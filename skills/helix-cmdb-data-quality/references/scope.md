# cmdb data quality scope

For live reads or plans, use the target explicitly selected for this task. If it is unclear, ask for the environment. If the connection or account lacks permission there, report the limitation and stop that operation. Keep the Gateway target distinct from the authorized Knowledge project. Preserve the scope, age and coverage of the available evidence.

Missing identity or an incomplete page leaves duplicates unconfirmed. Exclude merges, deletion and automatic correction.

## Class metadata lookups

- To list visible active classes, use `query_form` on `OBJSTR:Class`. Filter by the exact namespace and active status at source. Keep the same qualification and ascending sort on `Class Name`, then `Request ID`, across bounded ARAPI offset/limit pages. Record offsets, IDs, native provenance and totals when supplied. A changing catalog can skip or repeat rows. Matching pages or totals establish neither a stable snapshot nor CMDB hidden-class enforcement.
- To locate an attribute declaration, identify its AR field name and field ID on the selected form. From the exact namespace/class row follow each `ForeignKeyID` to the parent row's `instanceId`. Require unique rows and stop at a missing, ambiguous or repeated key or a scope limit. Filter `OBJSTR:AttributeClass_join` at source by the resolved lineage (namespace and class), field name and field ID. A unique matching ancestor row identifies the declaring class for that attribute. An incomplete lineage leaves the effective definition partial.
- For `BMC_Dependency`, pair `Role1` with `Class1InstanceId` and `Role2` with `Class2InstanceId`. Resolve each key against `OBJSTR:Class.instanceId` and report the namespace and class for each role. One unique lookup can serve both roles when the keys are identical. A schema role describes an allowed endpoint class. Identifying an actual endpoint or a relationship-name-specific rule takes separate evidence.
