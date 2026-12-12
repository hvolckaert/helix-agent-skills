# reconciliation diagnostics scope

For live reads or plans, use the target explicitly selected for this task. If it is unclear, ask for the environment. If the connection or account lacks permission there, report the limitation and stop that operation. Keep the Gateway target distinct from the authorized Knowledge project. Preserve the scope, age and coverage of the available evidence.

An end time with a native Started status is conflicting evidence. A nearby run or SourceList cannot establish causality. Use permitted structured metadata only and never trigger a job or retrieve unbounded logs.

## Saved identification and merge rules

Use bounded `query_form` reads for the selected job. Follow stored keys and active records only where the local form and ENUM mapping is established. Detect ambiguity on single-row lookups and record each read's time and coverage.

1. Take the unique active `RE:Job.instanceId`. Select its active `RE:Activity` rows by `Job Instance ID`, ordered by `Activity Sequence`, then `Activity ID`. Keep each activity's own `instanceId`.
2. For Identification, follow the activity's `RE:Activity_Group_Assoc` source association by `Activity Instance ID` and type. Resolve its `RE Group Instance ID` to the identification `RE:Group.instanceId` for namespace/class and to `RE:Identify_Rules` for that group. Preserve execution order (tie-break on `Identify Rules ID`), matching qualification and `FindInDataSet`. Resolve a dataset label to its `CoreDatasetId` on `BMC.CORE.CONFIG:BMC_Dataset` if needed. Treat the qualification as observed configuration.
3. For Merge, take `SourceDataset` from the merge association, `DataSet2` and `Dataset Merge Precedence Set` from the activity. Match the set to `RE:Dataset_MergePrecedence_Set.datsetMergePrecedSetId` (native spelling). Follow `RE:Dataset_MergePrecedence_Assoc` by that set and each dataset separately. Its `Merge Precedence Set ID` identifies the precedence group. Read the dataset default from `RE:Group.Precedence Weight` and class and field weights from active `RE:Precedence` rows keyed by `RE Group Instance ID`. Keep the dataset, class and field with each weight.

A null association or an empty visible list leaves implicit rules and exclusions unresolved. These reads describe saved configuration at their individual read times. Determining which rule produced a past value requires the effective configuration and evidence from that run.

## Run participation and retained failures

The [selection examples](history-reads.json) show native key mappings. Bind `<target>` to the selected Gateway environment for every read. The other placeholders take values from the indicated evidence. Only use the operator's preapproved request shapes. Keep identifiers as strings, including leading zeros. Use the selected job and bounded time window to identify the run.

- Select the unique `RE:Job_Runs` row by job instance and `Job Run ID`. Use its `instanceId` for `RE:Job_Events.Job Run Instance ID` within that job. If the event ID is unknown, a separately permitted bounded event list for those two keys can identify the activity and its `Job Event ID`. Otherwise leave the event unresolved. Counters describe the event as a whole.
- On the scoped CI form, match its full dataset/class/instance key and `LastREJobrunId` to the **run row's instanceId**. A match confirms last recorded participation only. A later run can replace this marker.
- For retained failures, match `CMDB:JobRunInfo` module 0 and `Job Run Instance Id` to the **event's Job Event ID**. Page by `Request ID` and report the number read and visible total when supplied. Retain the detail's namespace, class and `CIInstanceId`. Verify the current CI separately using its full key in the event's unambiguous source dataset. Detail dataset text can differ. An ambiguous source leaves current identity unresolved. Later runs can replace details, so an empty page cannot exclude a historical failure.
- To confirm the known blank-required-field update failure, use the event ID and the `Request ID` and `CIInstanceId` from the **same detail row**. Apply both documented phrase filters at source and project only `Request ID`. One exact match confirms that diagnostic for this CI and detail. The field name remains unknown. No match leaves the reason unconfirmed. Discovering an unfamiliar reason requires separately reviewed redaction. Do not project the description or open logs or attachments.
