# Maintaining Helix Agent Skills

Edit the operational procedures in `skills/`. Keep the library portable and all repository content in English. See [the security rules](SECURITY.md) for target selection, documentary scope, plan approvals and evidence handling.

- Verify tool names and argument shapes against the pinned Gateway and Knowledge contracts in `contracts/`. Update the contract reference and applicable tests when changing an integration.
- Keep examples and tests fictional. During development use the offline suite or explicitly authorized synthetic DEV data. Preserve effective permissions and the later human decision for each SQL or write plan.
- Keep technical reports evidence-based, distinguish observed from unverified values and preserve cache and scope information. Knowledge Curator produces drafts for human review.
- Keep credentials, private configuration, operational transcripts and customer data outside the repository. Publishing an official project release or changing the visibility of the owner's repository requires the owner's express authorization.
- Run `python -m scripts.ci` and report separately what was tested offline and what was verified with a client or server.
