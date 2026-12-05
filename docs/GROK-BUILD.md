# Proposed Grok Build experiment

Grok Build would make a small change in a synthetic repository. VC-ERE would then produce an independent, local summary from the resulting Git commit and recorded tests. The first integration would accept the commit SHA and result JSON rather than ask a model to infer what was run.

## First experiment

1. Use the demo note counter and give Grok Build a small task with a measurable outcome.
2. Record two runs for the same task: one with all required tests passing, one with a deliberate failing assertion or a skipped check.
3. Generate one capsule per run. Check that the displayed outcome, test counts and cited files match the captured inputs. Do not mark a test as passed if it did not run.
4. Ask a reader to identify what changed and what remains unverified using the capsule alone. Record any gaps before adding automation.

This is a proposed experiment, not an existing integration. Use synthetic inputs; no private Git history, customer data, or secrets are needed.

## Application draft

I’m building Vibe Clarity Engine, a local evidence tool for AI-assisted coding. It turns a Git commit and a structured test run into a readable summary with references to the evidence and a visual record. I’d like to test it with Grok Build on small, reproducible changes so users can tell what the agent changed, what actually ran, and what remains unverified.
