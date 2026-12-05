# Preview scope and release checks

The MIT-licensed local engine is distributed as a new source snapshot, not a fork or export of its complete Git history. It includes no real test logs, team handoffs or capsules from private projects. Public-preview versions of the contract and provenance labels are deliberate; no compatibility promise is made for private historical output.

The demo builds a fictional Git repo with stable author, timestamps and commit contents. The output checks cover schema, real synthetic test evidence, distinct pass/fail/skip outcomes, commit identity, evidence references, the quiz, and reproducibility of the Markdown, JSON and SVG. The JSON records the Python patch version, which may differ across environments.

Verified locally with Python 3.14.6 and Git 2.55.0 on macOS arm64. Do not infer compatibility on Windows or Linux from this run. The Grok Build proposal has not been implemented or submitted.

## Before publishing

- Create a new GitHub repository with only these reviewed files. Do not copy the original `.git` directory, branches, remotes, worklogs, or private evidence.
- After uploading, clone the new repository into an empty directory and run the README commands. Verify anonymous readability before using the URL in an application.
- Run a new content and secret check after any edit. Review any new sample or generated capsule before including it publicly.
