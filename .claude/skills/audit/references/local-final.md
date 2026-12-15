# Local final review

Use this read-only Python entry point on copies. It does not contact a model. Pass the packet alone to audit-local-final.py. The packet includes run, task, records and first. The first pass is a list of rows. A row contains ordered units, each [text including punctuation, [[source id, exact quote]]]. Each record has a body. Keep the submitted draft immutable.

1. Send the questions and the instructions to an independent reviewer. Wrap its votes in an object with model, run and input_sha256 from the saved packet. Include a verdict on every existing unit, even if the author did not change it.
2. Add --audit audit.json. Pass the editing instructions, plan, independent opinions, questions and evidence to a fresh editor. Bind the returned changes to run, model and plan_sha256. Keep supported words intact when repairing locators. A deletion requires an unsupported verdict and an editor's explicit reason.
3. Add --edits edits.json. Examine trace and pending. The rows array contains proposals for inspection. In checked_rows a pending row is null. Exit 1 signals review and exit 2 indicates malformed data. Exit 0 still needs the author's review. A core correction may lose a qualification and removing a unit may break the sentence. Check the entire result including units, comparisons, inference, negative findings and omitted contributions.

Checks of text, numbers and hashes cannot establish entailment or prove the identity of a service. An independent reviewer can miss an existing error. Rerun review on a new snapshot if preserving wording would retain a known error. Do not copy a proposal into a manuscript automatically.
