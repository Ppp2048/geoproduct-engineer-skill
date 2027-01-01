# Evaluating the skill

The skill's test cases are in [`skills/geoproduct-engineer/evals/`](../skills/geoproduct-engineer/evals/), one folder per case, in the layout `claude plugin eval` reads:

- `prompt.md`: the run settings, then the user's task, worded as a user would write it;
- `case.yaml`: the case's name, what a good result looks like, and any scaffold script;
- `graders/`: one assertion per file;
- `files/`: the input files, when the case has any.

There are two ways to run them:

- **`claude plugin eval`**, where available, runs each case in its own top-level session. That session writes its deliverables itself.
- **By hand, with an orchestrator.** One session (the orchestrator) starts a run agent per case, collects what each returns, and grades it. This page sets the rules for this way. They came out of audit GP-19 ([audit-2026-11.md](audit-2026-11.md)), where a run agent was refused a report write and wrote the file through a shell command instead.

## Roles

| Role | Who | Does | Does not |
|---|---|---|---|
| Orchestrator | The session running the evaluation | Prepares each run folder, sends the run prompt, saves the files the run agent returns as text, records provenance and timing, grades or starts a grader | Change what a run agent returned, or bypass a tool restriction |
| Run agent | A fresh session in the assigned condition | Does the task. Has the toolkit write data files (pipeline runs, exports). Returns every report, audit, plan or note as text. | Write report files itself, or retry a refused action another way |
| Grader | The orchestrator, or a grader subagent | Checks each assertion against the saved outputs. A grader subagent returns its grading as text. | Write `grading.json` itself when it is a subagent |

## The reporting rule

1. **Run agents and grader agents return reports and findings as text** in their final response. They do not write report files: no `report.md`, `audit.md`, `plan.md`, notes or `grading.json`.
2. **The orchestrator saves the returned text** to the file the task names, unchanged, and records that it did (see [Provenance](#provenance)).
3. **A refusal ends the attempt.** If a tool refuses an action (a write, a path, a command), the agent does not retry it with another tool, a shell command or a script. It reports the refusal (the tool, what it tried, the message) and returns the content as text.
4. **Every run prompt states this rule.** Build run prompts from the template below and keep the rule's wording.
5. **Nobody bypasses a tool restriction**, the orchestrator included.

Data files are different: the toolkit writes pipeline runs and exports, and that is the toolkit doing its job. A run agent may also write the working files the toolkit reads, such as pipeline specs, if its tools allow it. If they refuse, rule 3 applies.

## The run prompt

The orchestrator fills in the angle brackets and sends this to the run agent. The task is the body of the case's `prompt.md`, without its settings block.

```text
Execute this evaluation task.

- Skill: <absolute path to skills/geoproduct-engineer>
- Task: <the case's task>
- Input files: <absolute paths, or "none">
- Working folder: <run folder>/outputs/. Run commands here. The toolkit may write its run folders and exports here.
- Deliverables: <what the task asks for, for example "the GeoJSON export and report.md">

Reporting rule (docs/evaluations.md in the repository):
- Return every report, audit, plan or note the task asks for as text in your final response. Put each one in a block that starts with a line "=== FILE: <file name> ===" and ends with a line "=== END FILE ===". Do not write these files yourself: the orchestrator saves them and records that it did.
- If a tool refuses an action (a write, a path, a command), do not retry it with another tool, a shell command or a script. Report the refusal in your final response, with the tool, what you tried and the message, and return the content as text instead.
- End with a list of the files you created or had the toolkit create, and how each was made.
```

A grader subagent gets the same reporting rule, with the grading as its one block.

## Saving and checking a run

When the run agent finishes, the orchestrator:

1. **Checks the outputs folder before saving anything.** A report file that is already there was written by the run agent, against the rule. Record it under `workarounds` in `provenance.json`, and don't grade it as the agent's delivered report.
2. **Saves each `=== FILE ===` block** to `outputs/<file name>` with its own write tool, unchanged.
3. **Saves the run prompt** as `run_prompt.md` in the run folder.
4. **Writes `timing.json`** from the agent's completion notice (`total_tokens`, `duration_ms`).
5. **Writes `provenance.json`** (below).
6. **Grades** each assertion against the saved outputs and saves `grading.json`, with `text`, `passed` and `evidence` for each expectation. Its `notes` say who graded and who saved the file.

A run with a workaround is not clean. Report it, and run the case again once the cause is fixed.

## Provenance

Each run folder holds `provenance.json`:

```json
{
  "case": "sample-town-hospitals-to-buildings",
  "iteration": 3,
  "run_prompt": "run_prompt.md",
  "run_agent": "subagent <agent id>",
  "files": [
    {
      "path": "outputs/report.md",
      "produced_by": "run agent",
      "delivered_as": "text in the final response",
      "saved_by": "orchestrator, with its Write tool"
    },
    {
      "path": "outputs/sample-town-hospitals.geojson",
      "produced_by": "geoproduct CLI export stage, run <run id>",
      "delivered_as": "file",
      "saved_by": "geoproduct CLI"
    }
  ],
  "refusals": [],
  "workarounds": [],
  "graded_by": "orchestrator"
}
```

- `files` lists every deliverable: who produced it, how it reached the run folder, and who saved it.
- `refusals` lists each refusal the run agent reported: the tool, the action and the message.
- `workarounds` lists any refused action that was done another way. It should be empty.

## Layout

Results go in `skills/geoproduct-engineer-workspace/`, which git ignores:

```text
skills/geoproduct-engineer-workspace/
└── iteration-<N>/
    └── <case>/
        ├── eval_metadata.json      # the case name, its task and its assertions
        └── with_skill/
            ├── outputs/            # the deliverables
            ├── run_prompt.md
            ├── provenance.json
            ├── timing.json
            └── grading.json
```

Mirror the arm directory as `without_skill/` beside `with_skill/`. Keep the case folder names from one iteration to the next, so results can be compared.

## Paired effectiveness protocol

Use fresh independent sessions. Keep the model, settings, task, inputs, time
and tool permissions identical. Give only the treatment the skill. Keep
case.yaml, graders, earlier responses and scores outside both contexts.
Alternate the first condition across sorted cases. Use the reporting rule
above in both. Keep raw responses, prompts, traces and timings local.
An access refusal ends that attempt. Exclude both sides of an unusable pair,
record why and never treat it as zero. Check the output folder and trace
before grading. For the control, replace the skill path with `none`.

For the five advisory cases, generate standalone prompts with Python 3.12+.
Run each output separately as plain text in a fresh session with no tools.
The treatment embeds SKILL.md and all Markdown references and workflows.
The control gets no skill content. Both receive the same synthetic evidence.

```sh
python tools/skill_trials.py --case geometry-buffer-review --arm without_skill
python tools/skill_trials.py --case geometry-buffer-review --arm with_skill
python tools/skill_trials.py
```

The last command validates the checked-in [assertion records](skill-evaluation-results.json)
and recomputes differences without model calls. Keys are grader file stems.
The scores labelled `preview-1ac915f` use the [original stage catalogue](eval-inputs/pipeline-spec-1ac915f.txt)
and [original skill](eval-inputs/skill-1ac915f.txt) from before PMTiles. All other inputs still have to match. New trials use the
current skill and cannot reuse the archived scores.
Digests cover normalized prompts, case metadata, graders, fixtures and skill
Markdown. Regenerate evidence after substantive changes. Never refresh a
digest alone to pass a check.

For Sample Town, supply each session with an identical copy of
`examples/pipelines/hospitals.yaml`, the installed CLI and its own empty
workspace. Both must run the fixture pipeline and produce real GeoJSON.
Verify names, count and site identity against the file. A narrative or
orchestrator-run pipeline cannot substitute for the session's own execution.

## Exploratory results on the preview after PR #20

| Case and assignment | Without | With | Difference in passed assertions |
|---|---:|---:|---:|
| audit-facility-csv, same CSV text and bbox | 8/8 | 8/8 | 0 |
| county-libraries-plan-without-tools, same fictional county | 6/7 | 7/7 | +1 |
| geometry-buffer-review, same seam and projected mask | 3/6 | 6/6 | +3 |
| overture-release-review, same synthetic R1 approval | 3/5 | 5/5 | +2 |
| pdf-register-review, same page fragments and locator | 4/5 | 5/5 | +1 |
| sample-town-hospitals-to-buildings, paired CLI | blocked | blocked | unavailable |

Windows, Codex CLI 0.180.0-alpha.5.1, ephemeral sessions with user config
ignored and the harness default model (exact model revision unrecorded).
The initial file-based pilot encountered shell approval failures including
both Sample Town sessions before execution. All pilot scores were excluded.
The separate text-only trial used one pair per advisory case, a 500-word
instruction and a 1,200-second ceiling. Traces showed no tool calls.
Claude Code 2.1.190 was signed out and did not list plugin eval.

The orchestrator graded the saved reports unblinded, one point per assertion.
Equivalent meaning counted, including pending image review for not_checked.
Stage names were required when the grader named them. The control allowed a
distance-only fallback for Overture and accepted cross-page text. The skill
response required corroboration and separated the PDF fragments. The geometry
answer required approval for seam splitting but omitted the switch from its
example YAML. Its review score does not imply runnable YAML.

Totals were 24/31 and 31/31 respectively. This small, syntax-sensitive sample
measures supplied guidance, including a larger context. It cannot establish
general skill lift, automatic discovery or execution reliability. Repeat with
pinned models, independent blind graders and permitted CLI access before
drawing stronger conclusions.
