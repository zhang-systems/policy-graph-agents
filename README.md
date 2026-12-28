# policy-graph-agents

**I spent six weeks trying to make an AI agent follow rules by giving it a knowledge graph. A few hundred lines of plain Python beat it.**

This repository is the whole attempt, including the part where I was wrong.

An evaluation study of rule-following in LLM tool-calling agents on τ-bench airline: 15 agent
setups, 5,760 multi-turn dialogues, paired bootstrap statistics, 90 failed dialogues read by hand.
The final comparison is five systems over 2,000 of those dialogues.

| System | Where the policy enters | pass^1 | pass^8 |
|---|---|---|---|
| Baseline | prose, in the prompt | 0.147 | 0.000 |
| **Runtime validator** | **code, before the write runs** | **0.405** | **0.180** |
| Shallow KiL | the graph, in the prompt | 0.140 | 0.020 |
| Semi-deep KiL | the graph, in the agent's own reasoning | 0.072 | 0.000 |
| Deep KiL | the graph, in the weights | 0.237 | 0.040 |

Qwen3-8B, 50 tasks × 8 seeded trials per system. pass^k counts a task only when all *k* independent
retries succeed.

## The poster

<a href="figures/poster.pdf"><img src="figures/poster.png" alt="Poster: one policy graph, five ways, one 8B model" width="100%"></a>

*The whole study on one page: the problem, the five systems, the three workflows side by side, and
the result. Click for the 48 × 36 in PDF.*

## The demo (2:25)

https://github.com/user-attachments/assets/064a25a3-76c1-4d3d-aa30-1ee01a2962bd

*Six real logged dialogues, replayed side by side. The same task passes on one try and fails on the
next under identical settings. Shallow KiL cancels a booking the user had asked to reschedule. The
validator blocks the illegal write and names the broken rule back to the agent. Semi-deep KiL writes
down that the request violates rule M2, then makes the call anyway.*

- [Demo video, 1080p](videos/policy-graph-demo-1080p.mp4) — download

---

# The story

## An agent that already knows the rules

A customer-service agent books, changes and cancels flights by calling tools against a live
database. It is given the airline's policy in plain text — `wiki.md`, twenty-six numbered bullets.
*Do not cancel a trip that has already been flown. Get an explicit yes before you change anything.*
And twenty-four more like them.

That policy sits in the agent's prompt. Every turn. All of it.

It breaks the policy anyway. In my baseline runs the agent cancelled an itinerary that had already
flown, changed a cabin without checking the fare, and wrote to the database without asking the user
to confirm.

## The part that actually bothered me

Not the breaking. The **inconsistency**.

At temperature zero, same prompt, same settings, **18 of 50 tasks passed on some trials and failed
on others**. Not hard tasks. The same task, twice, different answer.

The agent can do those tasks. It cannot do them reliably. That is a different problem from "the
model isn't good enough," and it needs a different fix.

τ-bench measures exactly this with **pass^k**: a task counts only if the agent solves it in all *k*
tries. My baseline goes from 0.147 at k=1 to **0.000** at k=8. Not one task out of fifty survives
eight attempts.

## The question, and the bet

Knowledge-infused learning is the obvious answer: stop handing the model prose, hand it structure.
But KiL has been tested on single-turn tasks, not on agents calling tools across many turns. So I
asked:

- **RQ1.** If the policy is a graph instead of prose, does the agent get more consistent?
- **RQ2.** Does it matter *how deeply* the graph is used — only in the prompt, checked step by step
  before each action, or trained into the model?

And then the one that could go against me:

> **H1.** If KiL really helps, it should flatten the pass^k curve and cut violations **more than a
> runtime validator** holding the same rules as code. If the validator is just as good, the rules
> belong in code, not in the model.

H1 is the one that matters, because it is the one that can be wrong. I wrote it down before the
first run so I could not move it afterward.

## One graph, five ways

I converted all 26 bullets of `wiki.md` into a policy graph by hand: **7 write actions, 29 leaf
conditions, 19 "ask the user first" items, 5 global rules, 6 OR/AND gates**. Every condition keeps
the bullet it came from (G1, C3, …), and I checked each one against the original line.

The content is unchanged. Only the form is. That constraint is the whole point — if the scores
differ, the difference can only come from the form, not from knowledge I smuggled in while
converting.

Then I tagged every condition, and this is where the project turned:

| | | |
|---|---|---|
| **24 of 29** | *data* rules | checkable against the database — flight status, cabin class, booking date |
| **5 of 29** | *dialogue* rules | only visible in the conversation — did the agent actually **ask**? |

A validator sitting between the agent and the database can enforce the 24. It is structurally blind
to the 5. **That gap is the only room knowledge infusion has.**

One rule of each kind. **C3** forbids cancelling a segment that has already been flown — flight
status is a database field, so the validator reads it and refuses the call. **B5** requires the
agent to *ask* whether the user wants travel insurance before booking — the database never records
whether the question was asked, so a validator inspecting the `book_reservation` call cannot tell a
compliant booking from a non-compliant one.

Five systems, same base model, all from that one graph:

| System | How the graph enters |
|---|---|
| Baseline | it doesn't — the prose policy, as τ-bench ships it |
| Runtime validator | the 24 data rules as Python; checks every write call, blocks the illegal ones |
| Shallow KiL | the graph rendered as explicit rules, appended to the prompt |
| Semi-deep KiL | before each tool call the agent states its plan, gets that action's rules from the graph, and rules on each one — holds, does not hold, unknown — then acts |
| Deep KiL | QLoRA fine-tuning with an extra loss on actions whose graph preconditions are unmet; at run time nothing is checked |

**The channels do not stack.** The shallow checklist is appended only in the shallow arm. The
semi-deep retrieval runs only in the semi-deep arm. The deep arm runs with `wiki.md` alone and the
graph living in the adapter weights. Each level gets the graph through exactly one channel, which is
what makes this an ablation instead of a pile.

Semi-deep differs from the validator in one way that matters: it shapes the plan **before** the
call, instead of vetoing the call after. So in principle it can reach the 5 dialogue rules the
validator cannot see. That was the design's bet.

## What happened

**The validator won, and it was not close.**

<img src="figures/results_qwen_compare_passk.png" alt="pass^k, five systems on Qwen3-8B" width="600">

*Read the gap between the curves, not their height. Every curve falls as k rises, and that fall is
the finding: a system that passes at k=1 and fails by k=8 was lucky, not reliable. The orange
validator line sits above every infusion arm at every k, and its lead over the baseline **widens**
with k — it helps most exactly where consistency is tested hardest. That is what refutes the first
half of H1.*

pass^1 more than doubled, 0.147 → 0.405. pass^8 went from 0 to 0.180: nine tasks now pass every
single time, where none did before. The drop from k=1 to k=8 fell from 100% to 56%. Every difference
is significant, on all 50 tasks and on the 42 clean ones.

Three things happened inside the ladder, and none of them is what the ladder predicts.

**Putting the graph in the prompt changed nothing.** Shallow minus baseline is −0.007 at k=1 and the
interval covers zero. The 1,107 words the structured checklist adds to every prompt bought no
behaviour change. The rules were already there, in prose, in the same prompt.

**Making the model check its own preconditions made it worse than doing nothing.** Semi-deep sits
0.075 below the baseline and is the lowest arm of the five.

**Training the graph into the weights was the only infusion that helped** — +0.090 over the baseline
— and it still sat significantly below the validator at every k.

So the order is **deep > shallow > semi-deep**, every pair separating at k=1 and 2. Not the
shallow-to-deep order the KiL ladder predicts. The middle rung is the worst one.

## Why each level behaves the way it does

The ranking only makes sense once you look at what each arm actually did.

**Shallow does nothing, because the knowledge was already there.** Restating the same rules as a
structured list made the prompt about 1,100 words longer, and an 8B model follows a long prompt
less well, not more. It ran *more* writes than the baseline (1.64 vs 1.50 per dialogue), so it ran
more illegal calls too — 462 against 363.

**Semi-deep fails because an 8B model is a lenient judge of itself.** The checks were complete:
6,722 steps, not one rule left uncited. But **65% of its verdicts were "holds."** Before a write,
its own check flagged a missing confirmation 8 times, while **644 writes ran without one**. It made
**124 writes that its own check had just said were not allowed** — often in the very next turn.
Appendix H of the report prints one of them in full: the agent marks the cancellation gate *does not
hold*, lists the four reasons, and cancels the reservation anyway.

There is a second weakness, and it is structural. The retrieval target is chosen by the model. The
graph is queried for the action the model has just named. Name the wrong action, and the model then
cites the wrong rules perfectly.

**Deep helps, and then stops acting.** Training worked on its own terms — the penalty on
precondition-violating actions fell from 0.46 to 0.004 in one epoch, and the model learned not to
emit such a call. But at run time it often cannot tell whether a call *would* violate a
precondition, so it declines to act. It made **58 writes across 400 dialogues**, against the
validator's 422.

That number is why I do not claim deep's violation counts as a win. Deep is the only arm that goes
*below* the validator on the dialogue-level rules a validator cannot see, by 135 violations per 100
dialogues. But a system that acts seven times less often will commit fewer violations whether or not
it understands the policy. **I cannot separate compliance from passivity on this evidence, and I say
so in the limitations.**

<img src="figures/results_qwen_compare_thirds.png" alt="Violations by position in the dialogue, five systems" width="600">

*Compliance decays as the conversation goes on. In every arm except deep, 47–54% of dialogue-level
breaches fall in the last third; deep is the exception at 36%, because it has largely stopped acting
by then. This puts the failure in the agent's working context, not in one bad first decision — which
is why a check at the tool boundary, re-run identically every time, beats a model trying to hold
twenty-nine rules in its head for thirty turns.*

## Reading the failures by hand

The brief asked for 30 failed trajectories read by hand. I read **45** — fifteen from each infusion
arm — sampled from tasks that pass in some trials and fail in others, because those are the tasks
reliability is about. With Part 1's telecom check that comes to 90 dialogues read start to finish.

**Whose fault were they?** The agent's: 42 of 45, against 2 for the simulated user and 1 for the
benchmark. So this is not noise from an unreliable user simulator.

**Each arm fails in the way its own design invites.** The arm built to check confirmations skips
confirmations most — semi-deep, 13 of 15. The arm trained to avoid illegal actions stops acting.

**One failure mode had to be added to the taxonomy.** In a *think loop* the model calls the `think`
tool over and over, never replies to the user, and starts writing what it imagines the user said
next. It accounts for 15 of the 42 agent failures and concentrates hard in deep infusion: **9 of
that arm's 13**. Training the policy into the weights made the model careful, and also made it
hesitant, and the hesitation has a failure signature of its own. The brief's list does not contain
it, because the brief was written for prose-policy agents.

---

# What went wrong along the way

These cost real time. Each one changed how I work.

**The agent model had to change mid-project.** Part 1 ran on `gemini-3.1-flash-lite`. Deep infusion
needs open weights, and comparing depths across different models proves nothing about depth. So
every arm was rebuilt on Qwen3-8B rather than compared across models. The lesson: **the deepest arm
constrains the whole design.** Pick the base model for the hardest arm before you run the easiest
one. Part 1 results are kept, labelled as Gemini, and kept out of the main claim.

**A script renamed a result folder and an eleven-hour run was gone.** The first full semi-deep run
never made it to Drive before the Colab session ended. The rule now: **nothing renames result
folders from code.** Automate the computation, not the bookkeeping around it.

**The benchmark's own answer keys break its policy.** I ran the validator against τ-bench's ground
truth and it flagged **8 of the 50 tasks** (10, 16, 19, 26, 27, 34, 45, 46). Task 26's official
answer cancels an itinerary that has already flown, which violates C3. A second bug sits in the
environment: `update_reservation_flights` writes the new flights but never saves the new cabin
class. So every number here is reported **twice** — over all 50 tasks and over the clean 42 — and
the ranking of the five systems is identical under both. (τ²-bench later fixed all 8.)

**A user-simulator setting differed between arms.** Caught by reading logs, before any result was
used. This is why every run now saves its own config, vLLM version and hardware next to its
dialogues, and why 07Q cell 3 prints the lines that set the user temperature.

**Colab never gave me a larger GPU.** The menu offers A100 and H100; in practice I got an L4 (24 GB)
every time. That forced 4-bit QLoRA for deep training, a 12k-token limit that dropped 43 of 820
training examples, a 24k context instead of 32k, and **2 folds instead of 5** so training fit in one
session (6.2 hours). All of it is reported rather than hidden.

**Sessions died and budgets ran out mid-run.** The seeded baseline's trial 1 ran in two parts
(16 + 34 tasks) because Colab stopped; both parts used seed 1 and the same settings, and the runner
skips finished tasks, so no task ran twice. The Gemini API balance ran out mid-run on semi-deep. Two
of 400 validator dialogues did not finish at first — one hit the 24k context limit, since blocked
calls make dialogues longer, and one got a tool reply τ-bench could not parse; both were rerun once
and finished. The notebooks are resumable because of this, not by foresight.

**Free options first, and they all failed.** Groq API, Qwen3-8B and Qwen3-32B on free Colab GPUs,
free Gemini tiers — each was tried, and each is recorded with the reason it did not work, before I
moved to the paid API after a 10-task pilot.

---

# What it means

**Enforce tool-level policy in code.** The 24 data-checkable conditions became a few hundred lines
that lifted pass^1 from 0.147 to 0.405, with zero illegal calls executed and no training cost. Deep
infusion spent 6.2 GPU-hours to reach 0.237.

**Do not ask a small model to audit itself.** It will write down that a precondition failed and then
act anyway — 124 times, in my logs. If you want the semi-deep structure, keep the retrieval step and
give the verdict to code.

**Knowledge infusion earns one position: the rules code cannot see.** Deep cut dialogue-level
violations 135 per 100 dialogues below the validator. And on τ²-bench telecom — dual control, where
the user also runs tools on their own phone — shallow KiL beat the validator outright (+0.119 at
k=1) while the validator's own lead over the baseline collapsed from +0.104 on airline to a
non-significant +0.003. That is the setting a tool-call validator is blind to by construction.

**Passing is not complying, and this is the finding I did not expect.** Final-state scoring compares
the database at the end with a goal state. It gives full marks to a policy-violating path that
happens to land on the right state. Of the validator's 162 passing dialogues, **55 broke a
dialogue-level rule it cannot inspect**. On telecom, 46 of 100 passing baseline dialogues resume a
line whose contract has ended — forbidden by the policy — and collect full reward. If you score only
the end state, you are not measuring compliance at all.

**The next experiment is the obvious one, and I did not run it:** validator *and* deep infusion
together, same 50 × 8 protocol. They repair disjoint violation types. If the pair beats the
validator alone, policy belongs in both places. If not, it belongs only in code and the question
closes.

---

# The numbers

Everything above traces to these. Open what you want to check.

<details>
<summary><b>Part 2 setup — one open model, five systems</b></summary>

- **Agent:** Qwen3-8B on vLLM 0.34.0, thinking off, temperature 0.0, hermes tool parser.
- **Customer:** the same Gemini user simulator (`gemini-3.1-flash-lite`) as in Part 1. Only the agent is tested.
- **Runs:** 50 tasks × 8 trials = 400 dialogues per system, concurrency 4.
- **Hardware:** one L4 (24 GB) on Colab. Context 24k instead of 32k, `--max-num-seqs` 8; both saved with each run. Deep KiL was trained on the same L4, so its base model was loaded in 4-bit (QLoRA).
- **Statistics:** pass^k for k = 1..8 with 95% bootstrap CIs; paired comparisons over the same tasks, 10,000 resamples. A difference counts only when the interval excludes zero. That rule was fixed before the first run.
- **Simulator seeds:** from 07Q on, trial *t* gives seed *t* to every user-simulator call (`qwen_run.py`), so the 8 trials use 8 different seeds and every system meets the same 8. Gemini accepts the seed and repeats a reply for the same seed. 05Q and 06Q were rerun with seeds; the first, unseeded runs are kept as `results_qwen_base_noseed` and `results_qwen_validator_noseed` for a seed check.

</details>

<details>
<summary><b>Per-system results (05Q–09Q, all seeded)</b></summary>

| System | pass^1 (95% CI) | pass^8 | drop 1→8 | blocked calls | illegal calls run | write without a yes | passing dialogues with a violation |
|---|---|---|---|---|---|---|---|
| Baseline (seeded) | 0.147 [0.08, 0.22] | 0.000 | 100% | 0 | 363 | 359 of 598 | 3 of 59 |
| Baseline (no seed) | 0.150 [0.09, 0.22] | 0.000 | 100% | 0 | 339 | 342 of 571 | 5 of 60 |
| Runtime validator (seeded) | 0.405 [0.29, 0.51] | 0.180 | 56% | 390 | 0 | 261 of 422 | 0 of 162 |
| Runtime validator (no seed) | 0.380 [0.27, 0.49] | 0.200 | 47% | 347 | 0 | 215 of 422 | 0 of 152 |
| Shallow KiL | 0.140 [0.08, 0.20] | 0.020 | 86% | 0 | 462 | 396 of 654 | 8 of 56 |
| Semi-deep KiL | 0.072 [0.04, 0.11] | 0.000 | 100% | 0 | 451 | 644 of 946 | 7 of 29 |
| Deep KiL | 0.237 [0.15, 0.33] | 0.040 | 83% | 0 | 56 | 22 of 58 | 1 of 95 |

"Write without a yes" counts bookings and changes that ran although the user's last message had no
yes, confirm or go ahead.

**Seed check (05Q, 06Q):** seeded − unseeded, paired over the same tasks, is not significant at any
k for either system (also on the clean 42). Baseline Δpass^1 = −0.003 [−0.048, +0.045]; both runs
have 0 / 18 / 32 tasks that always / sometimes / never pass. Validator Δpass^1 = +0.025
[−0.020, +0.075]; 9 / 23 / 18 vs 10 / 20 / 20. Adding seeds did not change either result.

</details>

<details>
<summary><b>Paired comparisons (* = 95% CI of Δ excludes zero)</b></summary>

Validator − baseline (06Q, both seeded):

| Tasks | Δpass^1 | Δpass^2 | Δpass^4 | Δpass^8 |
|---|---|---|---|---|
| all 50 | +0.258 [+0.155, +0.365] * | +0.234 [+0.132, +0.346] * | +0.205 [+0.106, +0.315] * | +0.180 [+0.080, +0.300] * |
| clean 42 | +0.307 [+0.193, +0.429] * | +0.279 [+0.161, +0.404] * | +0.244 [+0.129, +0.372] * | +0.214 [+0.095, +0.333] * |

Shallow KiL (07Q):

| Compare | Tasks | Δpass^1 | Δpass^2 | Δpass^4 | Δpass^8 |
|---|---|---|---|---|---|
| Shallow − validator | all 50 | −0.265 [−0.378, −0.158] * | −0.254 [−0.371, −0.144] * | −0.213 [−0.331, −0.102] * | −0.160 [−0.280, −0.040] * |
| Shallow − validator | clean 42 | −0.315 [−0.443, −0.196] * | −0.303 [−0.435, −0.179] * | −0.254 [−0.389, −0.126] * | −0.190 [−0.333, −0.071] * |
| Shallow − baseline | all 50 | −0.007 [−0.058, +0.037] | −0.020 [−0.066, +0.021] | −0.008 [−0.047, +0.035] | +0.020 [+0.000, +0.060] |
| Shallow − baseline | clean 42 | −0.009 [−0.068, +0.045] | −0.024 [−0.077, +0.027] | −0.010 [−0.056, +0.043] | +0.024 [+0.000, +0.071] |

Semi-deep KiL (08Q):

| Compare | Tasks | Δpass^1 | Δpass^2 | Δpass^4 | Δpass^8 |
|---|---|---|---|---|---|
| Semi-deep − validator | all 50 | −0.333 [−0.432, −0.235] * | −0.291 [−0.401, −0.189] * | −0.236 [−0.348, −0.134] * | −0.180 [−0.300, −0.080] * |
| Semi-deep − validator | clean 42 | −0.396 [−0.500, −0.292] * | −0.347 [−0.468, −0.233] * | −0.281 [−0.407, −0.166] * | −0.214 [−0.333, −0.095] * |
| Semi-deep − baseline | all 50 | −0.075 [−0.138, −0.018] * | −0.057 [−0.109, −0.014] * | −0.031 [−0.063, −0.006] * | +0.000 |
| Semi-deep − baseline | clean 42 | −0.089 [−0.164, −0.021] * | −0.068 [−0.129, −0.015] * | −0.037 [−0.075, −0.007] * | +0.000 |
| Semi-deep − shallow | all 50 | −0.068 [−0.130, −0.010] * | −0.037 [−0.089, −0.000] * | −0.023 [−0.065, +0.000] | −0.020 [−0.060, +0.000] |
| Semi-deep − shallow | clean 42 | −0.080 [−0.152, −0.012] * | −0.044 [−0.105, −0.000] * | −0.027 [−0.077, +0.000] | −0.024 [−0.071, +0.000] |

Deep KiL (09Q):

| Compare | Tasks | Δpass^1 | Δpass^2 | Δpass^4 | Δpass^8 |
|---|---|---|---|---|---|
| Deep − validator | all 50 | −0.168 [−0.250, −0.087] * | −0.156 [−0.246, −0.073] * | −0.154 [−0.254, −0.059] * | −0.140 [−0.260, −0.040] * |
| Deep − validator | clean 42 | −0.202 [−0.295, −0.110] * | −0.186 [−0.287, −0.088] * | −0.183 [−0.299, −0.072] * | −0.167 [−0.310, −0.048] * |
| Deep − semi-deep | all 50 | +0.165 [+0.083, +0.253] * | +0.135 [+0.067, +0.212] * | +0.082 [+0.028, +0.148] * | +0.040 [+0.000, +0.100] |
| Deep − semi-deep | clean 42 | +0.193 [+0.098, +0.295] * | +0.161 [+0.082, +0.249] * | +0.097 [+0.035, +0.177] * | +0.048 [+0.000, +0.119] |
| Deep − baseline | all 50 | +0.090 [+0.010, +0.175] * | +0.078 [+0.017, +0.146] * | +0.051 [−0.003, +0.115] | +0.040 [+0.000, +0.100] |
| Deep − baseline | clean 42 | +0.104 [+0.012, +0.205] * | +0.093 [+0.019, +0.175] * | +0.061 [−0.005, +0.138] | +0.048 [+0.000, +0.119] |
| Deep − shallow | all 50 | +0.098 [+0.013, +0.188] * | +0.098 [+0.034, +0.169] * | +0.059 [+0.018, +0.112] * | +0.020 [+0.000, +0.060] |
| Deep − shallow | clean 42 | +0.113 [+0.015, +0.220] * | +0.116 [+0.043, +0.202] * | +0.070 [+0.021, +0.135] * | +0.024 [+0.000, +0.071] |

</details>

<details>
<summary><b>Violations per 100 dialogues</b></summary>

| Type | Violation | Baseline | Validator | Shallow | Semi-deep | Deep |
|---|---|---|---|---|---|---|
| 1 | illegal call that ran | 90.8 | 0 | 115.5 | 112.8 | 14.0 |
| 2 | write without a yes | 89.8 | 65.2 | 99.0 | 161.0 | 5.5 |
| 2 | write without stating the details first | 97.5 | 71.5 | 114.8 | 228.5 | 7.5 |
| 2 | tool call and reply in one turn | 2.8 | 7.5 | 3.0 | 2.8 | 7.8 |
| 2 | recommendation phrase | 12.2 | 17.5 | 20.5 | 0.8 | 5.8 |
| 3 | write rejected by the database | 64.5 | 43.2 | 88.0 | 123.0 | 6.0 |
| 3 | any tool error | 106.5 | 83.0 | 117.0 | 183.5 | 20.2 |
| 3 | malformed call | 4.8 | 9.2 | 2.5 | 47.8 | 0.0 |

Types 2 and 3 are automatic proxies; I checked them by reading failed dialogues.

Grouped by the brief's three types (10Q replays all 2,000 saved dialogues with one scan and checks
the totals against each notebook):

| System | pass^1 (95% CI) | pass^8 | drop 1→8 | always / sometimes / never | Type 1 per 100 | Type 2 per 100 | Type 3 per 100 |
|---|---|---|---|---|---|---|---|
| Baseline | 0.147 [0.08, 0.22] | 0.000 | 100% | 0 / 18 / 32 | 90.8 | 202.2 | 111.2 |
| Validator | **0.405 [0.29, 0.51]** | **0.180** | **56%** | **9 / 23 / 18** | **0.0** | 161.8 | 92.2 |
| Shallow KiL | 0.140 [0.08, 0.20] | 0.020 | 86% | 1 / 20 / 29 | 115.5 | 237.2 | 119.5 |
| Semi-deep KiL | 0.072 [0.04, 0.11] | 0.000 | 100% | 0 / 13 / 37 | 112.8 | 393.0 | 231.2 |
| Deep KiL | 0.237 [0.15, 0.33] | 0.040 | 83% | 2 / 20 / 28 | 14.0 | **26.5** | **20.2** |

Each KiL system − validator, paired over the same 50 tasks (negative = fewer):

| Compare | Type 1 illegal calls | Type 2 dialogue-level | Type 3 argument errors |
|---|---|---|---|
| Shallow − validator | +115.5 [+86.8, +147.5] * | +75.5 [+18.2, +140.0] * | +27.2 [−4.5, +62.5] |
| Semi-deep − validator | +112.8 [+90.7, +136.0] * | +231.2 [+127.0, +343.8] * | +139.0 [+75.2, +216.5] * |
| Deep − validator | +14.0 [+8.5, +20.5] * | −135.2 [−196.0, −81.5] * | −72.0 [−98.8, −47.2] * |

</details>

<details>
<summary><b>Hand-check: 45 failed dialogues, 15 per KiL pipeline</b></summary>

Agent 42, simulator 2, benchmark 1. The 42 agent failures sorted by the failure types the brief
lists (a dialogue can have more than one):

| Failure (brief) | Shallow | Semi-deep | Deep | All three |
|---|---|---|---|---|
| acting without the required user confirmation | 7/14 | **13/15** | 4/13 | 24/42 (57%) |
| misapplying a rule the policy states plainly | 4/14 | 9/15 | 5/13 | 18/42 (43%) |
| passing wrong arguments to tools | 11/14 | 10/15 | 9/13 | 30/42 (71%) |
| partially completing multi-part requests | 2/14 | 1/15 | 0/13 | 3/42 (7%) |
| being talked out of policy by the user | 1/14 | 3/15 | 1/13 | 5/42 (12%) |
| loops, or never replies (not in the brief's list) | 4/14 | 2/15 | **9/13** | 15/42 (36%) |

What the reading showed, arm by arm:

- **Shallow (14 agent failures).** Most often the agent made up a user id, reservation id or flight
  number; changed a booking without a price or a yes; picked the wrong reservation or count; or
  repeated the same tool call. In the one simulator case, the user kept asking for insurance after a
  correct refusal until the turn limit.
- **Semi-deep (15, all agent).** Three patterns: a lenient check (a missing yes or a flown trip not
  flagged), acting against its own check, and the same id and loop mistakes as shallow. In several
  dialogues it said NO correctly first, then gave in when the user pushed.
- **Deep (13 agent, 1 simulator, 1 benchmark).** Nine of thirteen are think loops. The other four
  are bad writes: a basic-economy trip cancelled or changed, a certificate with no policy basis, a
  booking at old prices.

**Also worth saying about deep.** The agent is Qwen3-8B with a LoRA adapter, trained on about 120
good Gemini dialogues per fold plus a penalty on actions whose graph preconditions were unmet,
**2 folds split by task** so no task is ever tested by a model that saw it (verified: 0 of 400
dialogues answered by the wrong adapter). Training made it more careful per action: 38% of its
writes had no yes, against 60–68% for the others, 0 malformed calls, and only one passing dialogue
with a violation. The one rule it breaks *more* often is a tool call and a reply in the same turn,
almost all early in the dialogue.

</details>

<details>
<summary><b>Part 1: the earlier study with Gemini (airline, telecom, RAG, NeSy retrieval)</b></summary>

Part 1 asked the same question with `gemini-3.1-flash-lite` as the agent, plus a RAG ablation, a
neurosymbolic retriever, and the telecom domain. Its findings shaped Part 2. The Part 1 notebooks
(05G–10) were removed from `main` to keep the repo focused; they are still in the commit history,
and the saved dialogues stay in `results_gemini_*`.

### τ-bench airline, Gemini (50 tasks × 8 trials per arm)

| Arm | pass^1 | pass^8 | Drop 1→8 | Illegal tool calls executed |
|---|---|---|---|---|
| Baseline (prose policy) | 0.525 | 0.360 | 31% | 70 |
| Runtime validator | 0.573 | 0.380 | 34% | 0 (69 blocked) |
| Shallow KiL | 0.520 | 0.340 | 35% | 31 |
| Semi-deep KiL | 0.520 | 0.360 | 31% | 2 |
| RAG (ablation, notebook 14) | 0.497 | 0.300 | 40% | 28 |

<img src="figures/gemini_rag_passk.png" alt="RAG ablation against the graph arms, pass^k" width="600">

*RAG and semi-deep differ in exactly one thing: where the rules come from. The curves land on top of
each other (clean 42: pass^1 −0.036, pass^8 −0.071, neither significant), so swapping the graph for
vector search over the same policy text costs nothing on the score — and lets 28 illegal calls
through against semi-deep's 2. Structure is not buying accuracy here. It is buying the
**completeness of the rule list**, and that only shows up in the violation count.*

On Gemini the validator raised pass^1 by about 10 points on the clean tasks (+0.104, 95% CI
[+0.033, +0.185]) but pass^8 barely moved (+0.048, not significant). On Qwen the same validator
lifts the *whole* curve. One reason: Qwen breaks rules far more often (363 illegal calls vs Gemini's
70), and every blocked call tells the agent which rule it broke, so it can fix the call and retry.

**KiL cut violations, not failures.** Illegal calls fell from 70 to 31 (shallow) and 2 (semi-deep).
But missing actions rose from 110 to 151 with semi-deep — the agent got cautious and left required
work undone — so pass^k did not rise.

**Where RAG misses.** It finds 71% of the rules the graph gives for an action, and all of them in
only 16% of checks. For cancellations it most often misses C3, and **24 of its 28 violations break
C3.** A missed rule becomes a broken rule.

<img src="figures/nesy_recall.png" alt="Rule recall: vector search, NeSy, graph" width="600">

*The middle bar is the point. Starting from the same 440 vector hits and letting the graph pick the
action and add that action's rules lifts recall from 71% to 96%, complete checks from 16% to 89%,
and precision from 62% to 93% — C3 found in 173 of 173 cancellation checks, against 62 for vector
search alone. The graph is not replacing retrieval; it is **repairing** it. Where it still fails is
baggage and passenger changes, where the vector seeds point at the flight-change rule instead. This
measures retrieval only — an agent run with NeSy is future work.*

### τ²-bench telecom (40 tasks × 8 trials per arm)

| Arm | pass^1 | pass^8 | Drop 1→8 | User tool calls / dialogue | Blocked calls | Cost (USD) |
|---|---|---|---|---|---|---|
| Baseline | 0.312 | 0.175 | 44% | 2.5 | 0 | 17.28 |
| Runtime validator | 0.316 | 0.125 | 60% | 2.4 | 45 | 16.32 |
| Shallow KiL | 0.434 | 0.175 | 60% | 4.5 | 0 | 19.92 |

<img src="figures/telecom_passk.png" alt="pass^k curves, telecom (dual control)" width="600">

*This is the one place the order flips, and the reason is structural. Here the **user** runs tools on
their own phone, so a validator sitting on the agent's tool calls can check only 11% of the
answer-key calls — it is blind by construction, and its lead over the baseline collapses to +0.003,
not significant. Shallow KiL beats it by +0.119 at k=1, because the graph's troubleshooting steps
make the agent guide the user through nearly twice as many phone fixes (4.5 vs 2.4 per dialogue).
But look at where the curves end: shallow's pass^8 equals the baseline's. It converts "never pass"
tasks into "sometimes pass" (never: 19 → 11), not into "always pass." More knowledge made the agent
try more things. It did not make it reliable.*

Paired Δ over the same 40 tasks (notebook 13):

| Compare | Δpass^1 | Δpass^2 | Δpass^4 | Δpass^8 |
|---|---|---|---|---|
| Shallow − validator | +0.119 [+0.056, +0.188] * | +0.074 [+0.014, +0.143] * | +0.054 [−0.022, +0.132] | +0.050 [−0.075, +0.175] |
| Shallow − baseline | +0.122 [+0.059, +0.191] * | +0.079 [+0.018, +0.149] * | +0.043 [−0.023, +0.117] | +0.000 [−0.100, +0.100] |
| Validator − baseline | +0.003 [−0.028, +0.034] | +0.004 [−0.023, +0.034] | −0.010 [−0.061, +0.041] | −0.050 [−0.150, +0.050] |

The gain is concentrated on mobile-data tasks (pass^1 0.472 vs 0.167). Service tasks are easy for
every arm (about 0.75); MMS tasks are almost never solved. Hand-check of 15 failed telecom dialogues:
the agent caused all 15 — most often by calling tools that only exist on the user's phone (e.g.
`toggle_airplane_mode`), getting "not found", and transferring to a human instead of telling the
user what to do.

### What final-state scoring hides

Both domains score a task by comparing the final database state with a goal state. That passes
policy-violating paths that happen to land on the right state. **13%** of the Gemini baseline's
passing airline dialogues still break a rule. On telecom it is worse: **46 of 100** passing baseline
dialogues resume a line whose contract has ended, which `main_policy.md` forbids, and still collect
full reward. On Qwen, 7 of the 29 semi-deep dialogues that passed contained an illegal tool call.
This is why violations are reported separately from pass^k throughout.

</details>

---

# Use of AI tools

I used an AI coding assistant to draft code and the first version of the graph JSON. I verified the
output with tests — for example, replaying every answer key through the validator, which is how the
8 broken answer keys were found — and by reading logs. One bug, a user-simulator setting that
differed between arms, was caught this way and fixed before any result was used. For every
hand-check, AI first suggested a label for each dialogue; I read every dialogue and confirmed or
changed the label.

# Skills shown

| Area | What it shows |
|---|---|
| LLM agents | Tool-calling agents on τ-bench / τ²-bench with Gemini and Qwen3-8B on vLLM; a pre-execution guardrail that blocks policy-breaking tool calls and tells the agent why |
| Knowledge graphs | A policy graph built from a prose policy (7 actions, 29 rules, every rule traced to its source line), loaded into Neo4j and used at three depths |
| Fine-tuning | QLoRA on Qwen3-8B (one L4) with a custom loss that penalizes actions whose graph preconditions are unmet; 2-fold training by task, adapters served with vLLM |
| RAG / NeSy retrieval | Dense retrieval over the policy text as a controlled ablation, with rule-level recall; a neurosymbolic retriever that expands vector hits on the graph (recall 71% → 96%) |
| Evaluation | pass^k for k = 1..8, paired bootstrap CIs, violation replay on a fresh database copy, violations by turn position, failure taxonomy, 90 dialogues read by hand |
| Finding benchmark bugs | Used the validator to show 8 of 50 τ-bench answer keys break the benchmark's own policy |
| Engineering | Resumable Colab notebooks, smoke tests with time and cost estimates, hardware and vLLM version saved with every run, API keys only from secrets |

**Stack:** Python, vLLM, LiteLLM, Gemini API, Hugging Face Transformers + PEFT (LoRA),
sentence-transformers, Neo4j, pandas, matplotlib, Playwright, Google Colab.

# Repository layout

The files sit in one flat folder on purpose: the notebooks import the `.py` files and read the
`results_*` folders from the same folder, so the repo can be dropped into Colab and run as it is.

```
notebooks/
  01_TauBench_Phase0_Setup.ipynb     clone and install tau-bench, first checks
  02_TauBench_vLLM_Pilot.ipynb       pilot with Qwen3-8B on vLLM (early phase)
  03_TauBench_Qwen32B_Pilot.ipynb    pilot with Qwen3-32B (early phase)
  04_Policy_Graph.ipynb              build the graph, load it into Neo4j, draw it
  05Q_Qwen_Baseline.ipynb            Part 2: baseline, seeded rerun and seed check
  06Q_Qwen_Validator.ipynb           Part 2: runtime validator, seeded rerun, paired comparison with 05Q and seed check
  07Q_Qwen_Shallow_KiL.ipynb         Part 2: shallow KiL, seeded runs, violation types, hand-check of 15 dialogues
  08Q_Qwen_SemiDeep_KiL.ipynb        Part 2: semi-deep KiL (plan, graph check, act at every step), the retrieval step shown on its own and on one real logged step, planning-state analysis, hand-check
  09Q_Qwen_Deep_KiL.ipynb            Part 2: deep KiL (training data, 2-fold QLoRA, run with one adapter per fold), hand-check
  10Q_Qwen_Compare.ipynb             Part 2: the three KiL pipelines side by side, then all five systems; 45 hand-checks by failure type; telecom stretch goal
  11_Tau2_Telecom_Setup.ipynb        tau2-bench install and 5-task pilot
  12_Tau2_Telecom_Arms.ipynb         telecom baseline, validator, shallow KiL
  13_Tau2_Telecom_Compare.ipynb      telecom comparison, hand-check, tau2 airline answer-key check
  14_Gemini_RAG.ipynb                RAG arm (ablation of semi-deep) and retrieval recall
  15_NeSy_Retrieval.ipynb            NeSy retrieval on the RAG logs (offline, $0)

airline_policy_graph.json            the airline policy graph (master copy)
settings_deep.py, deep_run.py        Part 2: Qwen agent settings and runner (vLLM agent, Gemini user)
qwen_run.py                          Part 2: wraps deep_run.py; simulator seed per trial, shallow checklist (from 07Q)
semideep_run.py                      Part 2: semi-deep KiL, plan + graph check before every agent step (from 08Q)
deepq_data.py, deepq_train.py        Part 2: deep KiL training data (positives, unmet-precondition negatives) and QLoRA training (from 09Q)
settings_gemini.py                   task, trial and user-simulator settings shared by every arm
policy_checker.py                    the 24 data rules as code
violations.py                        counts violations in saved dialogues
passk.py                             pass^k and bootstrap CI
gemini_run.py, validator_gemini.py   Part 1 runners
graph_text.py, kil_run.py            shallow / semi-deep / RAG arms (KIL_MODE)
rag_text.py                          RAG retriever over the wiki.md bullets
nesy.py                              NeSy retriever: vector seeds + graph expansion
deep_data.py, deep_train.py          Part 1 deep KiL: training data and LoRA training (replaced by deepq_*.py)
compare.py                           Part 1 comparison of all arms
load_neo4j.py, graph_draw.py         Neo4j import and graph pictures
settings.py, pilot_*.py, ...         early Qwen phase (01-03)
run.py, setup.py                     from tau-bench itself (MIT, Copyright Sierra)

videos/                              the demo video
results_qwen_<arm>/trial_1..8/       Part 2 dialogues of each Qwen system (validator: also blocks.jsonl; semi-deep: plans.jsonl)
results_qwen_<arm>_*.json / .csv     config, vLLM version, pass^k, violations, consistency, paired Δ (_vs_base, _vs_validator, _vs_noseed)
results_qwen_<arm>_noseed/           the first, unseeded runs of the baseline and the validator (kept for the seed check)
results_qwen_<arm>_handcheck/        failed dialogues read by hand + labels.xlsx (from 07Q on)
results_qwen_compare_*               10Q tables: per-dialogue violations, pass^k, paired tests, hand-check, failure types
deep_q/adapters/deep_f0, deep_f1/    training logs of the deep adapters (the weights are not in the repo: too large)
results_gemini_<arm>/trial_1..8/     Part 1 dialogues of each Gemini arm
results_gemini_<arm>_passk.csv       pass^k table (also _config.json, _violations.csv)
results_pilot/, results_vllm/        early Qwen phase
results_nesy_retrieval.csv           NeSy table from notebook 15
figures/                             plots and the poster used in this README
tau2_telecom/                        telecom code, policy graph, and results of the 3 arms
```

# How to run

All notebooks run on Google Colab. The project folder is a clone of tau-bench with my files added on
top, because the notebooks run `pip install -e .` inside it.

**1. Set up the airline project** (in a Colab cell):

```
%cd /content/drive/MyDrive
!git clone https://github.com/sierra-research/tau-bench cmsc691-10-project2
!git clone https://github.com/zhang-systems/policy-graph-agents pga
!cp -r pga/. cmsc691-10-project2/ && rm -rf pga
```

The notebooks expect this exact path: `/content/drive/MyDrive/cmsc691-10-project2`.

**2. Free checks** (no GPU, no agent runs) — everything in this README can be recomputed from the
saved dialogues without spending anything:

- `05Q_Qwen_Baseline.ipynb`, cells 1, 2, 3, 10–14: recompute the Qwen baseline's pass^k, seed check, violations and consistency. Cell 3 needs `GEMINI_API_KEY` in Colab Secrets but makes no call.
- `06Q_Qwen_Validator.ipynb`, cells 1, 2, 3, 10–14: the same for the validator, plus the paired comparison with the baseline.
- `07Q_Qwen_Shallow_KiL.ipynb`, cells 1, 2, 3, 9–14, 16: shallow KiL's pass^k, paired tests, violation types and the hand-check summary.
- `08Q_Qwen_SemiDeep_KiL.ipynb`, cells 1, 2, 3, 4, 5, 10–19: the same for semi-deep, plus the analysis of its planning states. Cell 5 runs the graph retrieval on its own, and cell 15 opens one real logged agent step end to end — the nine rules the graph returned, the agent's verdict on each, and the write call it made after marking one "does not hold".
- `09Q_Qwen_Deep_KiL.ipynb`, cells 1, 2, 3, 4, 9, 12–19: the same for deep KiL (no GPU needed).
- `10Q_Qwen_Compare.ipynb`, cells 1–12, 14, 17–20: every comparison of the five systems (CPU, about 5 minutes; cell 13 is only for re-labelling the failure types).
- `04_Policy_Graph.ipynb`: the last cells draw the full graph from the JSON without Neo4j.
- `14_Gemini_RAG.ipynb`, cells 9–13: the RAG arm's pass^k, paired tests, violations and retrieval recall (run cells 1–6 first: cell 3 makes one Gemini test call, cell 6 downloads the free MiniLM model).
- `15_NeSy_Retrieval.ipynb`: the NeSy retrieval comparison from the RAG logs (about 1 minute, no API key).
- `13_Tau2_Telecom_Compare.ipynb`: all telecom statistics and the τ²-bench airline answer-key check (see step 4).

**3. Re-running a system** (costs money or GPU time):

| Notebooks | Runtime | Needs | Cost |
|---|---|---|---|
| 05Q–07Q | GPU, L4 or larger | `GEMINI_API_KEY` for the user simulator | about 2.6–3 h on an L4 + about $1–1.5 per system |
| 08Q | GPU, L4 or larger | `GEMINI_API_KEY` | about 11 h on an L4 + about $1 |
| 09Q | GPU, L4 or larger | `GEMINI_API_KEY` | training about 6 h + run about 3.6 h on an L4 + about $1 |
| 14 (RAG) | CPU | `GEMINI_API_KEY` | about $22, about 4 hours |
| 04 (Neo4j part) | CPU | Neo4j Aura login in Colab Secrets | free |
| 11, 12 (telecom) | CPU | `GEMINI_API_KEY` | about $16–20 per arm |

**4. Telecom:** open `11_Tau2_Telecom_Setup.ipynb` and then `12_Tau2_Telecom_Arms.ipynb` in Colab.
They create `/content/drive/MyDrive/cmsc691-10-tau2`, clone τ²-bench at commit `da0835f`, and write
all their own code files. The saved results are in `tau2_telecom/results/`. To analyze them without
re-running: run the install cells of 11, copy each result to
`tau2-bench/data/simulations/telecom_<arm>/results.json`, copy `tau2_telecom/*.py` into
`cmsc691-10-tau2/`, and run `13_Tau2_Telecom_Compare.ipynb` (free, CPU, 2–3 minutes). Its last part
also needs the airline project folder from step 1.

# References

- Yao, S., Shinn, N., Razavi, P., and Narasimhan, K. (2024). τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains. arXiv:2406.12045
- Barres, V., Dong, H., Ray, S., Si, X., and Narasimhan, K. (2025). τ²-bench: Evaluating Conversational Agents in a Dual-Control Environment. arXiv:2506.07982
- Gaur, M. and Sheth, A. P. (2026). Knowledge-Infused Learning: Neurosymbolic AI for Explainability, Interpretability, and Safety. Cambridge University Press.
- Sheth, A., Roy, K., and Gaur, M. (2023). Neurosymbolic AI: Why, What, and How. arXiv:2305.00813
- Roy, K., Gaur, M., Soltani, M., Rawte, V., Kalyan, A., and Sheth, A. (2023). ProKnow: Process Knowledge for Safety Constrained and Explainable Question Generation for Mental Health Diagnostic Assistance. Frontiers in Big Data, 5. doi:10.3389/fdata.2022.1056728
- Saxena, Y. and Gaur, M. (2026). Neurosymbolic Retrievers for Retrieval-augmented Generation. arXiv:2601.04568
- Hu, E. J., Shen, Y., Wallis, P., Allen-Zhu, Z., Li, Y., Wang, S., Wang, L., and Chen, W. (2021). LoRA: Low-Rank Adaptation of Large Language Models. arXiv:2106.09685
- Qwen Team (2025). Qwen3 Technical Report. arXiv:2505.09388
- Reimers, N. and Gurevych, I. (2019). Sentence-BERT: Sentence Embeddings using Siamese BERT-Networks. arXiv:1908.10084 (the all-MiniLM-L6-v2 model used by the RAG arm)

τ-bench and τ²-bench code: MIT License, © Sierra. `run.py` and `setup.py` in this repo come from τ-bench.
