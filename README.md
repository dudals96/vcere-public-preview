# Vibe Clarity Engine (VC-ERE)

**Read the evidence behind an AI-assisted code change.** VC-ERE turns one Git commit and one structured test result into a local *Knowledge Capsule*: three levels of explanation, a visual evidence chain, and one comprehension question.

![Evidence chain from a synthetic note-counter project](demo/evidence.svg)

[Read the sample capsule](demo/capsule.md) · [Inspect its JSON](demo/capsule.json) · [Grok Build experiment proposal](docs/GROK-BUILD.md)

## Run the 60-second demo

Requires **Python 3.14** and **Git 2.31+** on macOS or Linux. The release preview has been verified on macOS; Linux is not yet verified. There are no Python packages to install and no API keys to enter.

```sh
python3.14 scripts/demo.py
python3.14 -m unittest discover -s tests -v
```

The demo creates an isolated, fictional note-counter repository, makes two commits, runs three real unit tests against that fictional project, and writes JSON, Markdown and SVG to `.demo-output/`. The checked-in files in `demo/` were generated from this workflow. In the sample change, pasted blank lines stop counting as notes and leading/trailing whitespace is normalized. The report cites the changed files and records three passing tests. Capsule explanations and the comprehension question are currently in Korean; the CLI and this guide are in English.

## Use it with a trusted local repository

From an unpacked copy or clone, use Git for the output workspace. For a ZIP snapshot, run `git init -b main` in this directory if it is not already a Git repository. Use a **separate** target workspace:

```sh
VCERE_ROOT="$PWD"
TARGET=/absolute/path/to/a/trusted/project

# Run the target project's unittest suite to create evidence for its current revision.
PYTHONPATH="$VCERE_ROOT" python3.14 -m vcere.runtests \
  --repo "$TARGET" --start tests --out evidence/unittest.json

# Read that revision and result; write the capsule only under this output workspace.
python3.14 -m vcere capsule --repo . --source "$TARGET" \
  --commit "$(git -C "$TARGET" rev-parse HEAD)" \
  --tests-result "$TARGET/evidence/unittest.json" --tests-class real
```

Only run tests you trust. For accurate provenance, start with a clean target, keep it on the same revision between the test and capsule steps, and read the result before sharing it. The tool checks the evidence format; it does not independently prove that a supplied test result belongs to the commit. It does not judge patch correctness or turn a passing suite into a release approval.

## What this preview is and is not

- **Local by default:** the capsule command reads Git and a result file; it does not run target tests, call a model, or upload data. The separate `runtests` command does execute the selected tests.
- **Evidence you can check:** explanations refer to a commit, its changed files, or test records. Skipped tests are not passes.
- **Review before sharing:** capsule output can contain commit authors, messages, filenames and test names. Use synthetic or approved inputs in anything you publish. The demo contains fictional project data only.
- **Public preview:** single-commit workflow, POSIX environment, no built-in Grok integration. Public preview metadata may differ from internally generated capsules. [MIT license](LICENSE).

