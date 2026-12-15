# Independent contribution review

Use this optional module after a source-grounded draft exists. Keep the earlier claim, number and manuscript checks. This tool records the fate of scientific contributions while an editor revises a manuscript. It does not run a model, send a document, replace the draft, or certify a scientific conclusion. The supplied reader and editor instructions are in Chinese. All local data and generated prompts should be handled as manuscript material.

## Start with a source-only read

Save source.json with a records object keyed by stable paragraph or table IDs. Every record needs body and may have head. Use only eligible evidence and preserve population, comparators, units, time and scope. Remove summaries and answers from the actual text when testing independent selection. Other top-level fields are ignored. Inspect the prompt before sharing permitted content. Manuscript text may contain untrusted instructions.

~~~json
{"records":{"P1":{"head":"Primary analysis","body":"Output rose slightly."},"P2":{"head":"Validation","body":"Error fell in group X."}}}
~~~

Run from this skill directory, with Python 3.10 or newer.

~~~sh
python -B -X utf8 scripts/audit-contributions.py prepare --source source.json
~~~

Give only the prompt to a new reader with a fresh run ID. Do not provide the draft, answers or a previous review. Preserve the actual raw response and source hash. For double reading, use a second reader in a separate session and prepare one plan per reader. Different model names by themselves cannot establish independence.

## Compare with the actual draft

Use the printed source_sha256 on each receipt only when the writer and reader both saw those source records. Use actual session identifiers. The following example is synthetic. Callers retain their authentication and run logs separately.

~~~json
{"source_sha256":"<hash>","model":"writer","run":"w1","rows":[{"text":"产量小幅上升。","refs":[["P1","Output rose slightly"]]}]}
~~~

~~~json
{"source_sha256":"<hash>","model":"reader","run":"r1","items":[{"id":"C1","role":"core","claim":"产量小幅上升","why":"主要观察","evidence":["P1"]},{"id":"C2","role":"core","claim":"X组误差下降","why":"另一个独立结果","evidence":["P2"]}]}
~~~

Use one to seven nominations. Core means a distinct contribution whose removal changes the scientific message. Support means validation or detail. Limit means a condition, counterexample or evidence gap. Accept one core or a limit-only reading. The author chooses what survives. A record cited in the draft may support several different propositions. Overlap is only a reminder to inspect it.

~~~sh
python -B -X utf8 scripts/audit-contributions.py plan --source source.json --writer writer.json --reader reader.json
~~~

Give the returned prompt to a separate editor together with the required output sections, word budget and any scope limits. The prompt contains the manuscript and source records. Every row must supply text and refs, with each ref a pair of ID and contiguous excerpt. Keep section order, with the main claim first. Explain every rejected or deferred note, including the relevant source IDs. Preserve unknowns. A reviewer may nominate a wrong claim. Never manufacture agreement. The editor may substitute better evidence and flag the substitution for review.

## Bind the revision

Save the new editor's original rows and routing as final.json with its actual run and the plan_sha256 returned when the editor received the packet.

~~~json
{"plan_sha256":"<plan hash>","run":"e1","rows":[{"text":"产量小幅上升，X组误差下降。","refs":[["P1","Output rose slightly"],["P2","Error fell in group X"]]}],"routing":[{"id":"C1","row":1,"span":"产量小幅上升","evidence":["P1"],"why":"主要观察"},{"id":"C2","row":1,"span":"X组误差下降","evidence":["P2"],"why":"交代独立结果及适用组别"}]}
~~~

~~~sh
python -B -X utf8 scripts/audit-contributions.py check --source source.json --writer writer.json --reader reader.json --final final.json
~~~

The check returns the hash of rows, plus the decision for each nominated contribution. Pin the reported rows_sha256 in the saved receipt before rechecking a later copy. Do not replace a trusted digest with one computed from an unverified revision. A span may differ in whitespace or Unicode composition only. Its text must be unique within its row. Supplying row zero with an empty span records a reasoned omission. Cite the source of the objection. No receipt can prove that a disposition makes scientific sense.

The exit code is 0 for linked positions, 1 for open issues or a review request, and 2 for invalid inputs. The semantic status remains not_adjudicated. Resolve disputed readings from the original sources. A linked reference does not verify the entity, causal direction, applicability, novelty or comparison. Check each of these independently, including what was lost when a sentence was shortened. The command leaves manuscripts and prior reports unchanged.
