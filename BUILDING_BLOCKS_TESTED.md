# Building Blocks Tested

OpenMinion 0.1.27 from PyPI, Python 3.12, Linux x86_64. Models through Cortensor Portal unless noted.

| Block | How we used it | Result |
|---|---|---|
| `Agent` | Two roles: one compares with no tools and answers one number, the other one writes the list with a tool. A new agent for each question | Works |
| Several `Agent` at once | Two questions at the same time, and for the hands the same question twice: the first good answer wins | Works in our tests. `cancel_event` stops the slower one |
| `timeout_seconds` | A limit for each turn | It covers the retries inside the turn too. See 7 |
| `@tool` with `READ_ONLY` | `submit_groups`; also `read_code` and `submit_review` in the optional judge | Works, and runs with no approval prompt |
| `forced_tools` | In the judge, makes the first step read the code | Works |
| `instructions` | The method and the safety rule | Cut short without a warning. See 1 |
| `context.identity_budget` | Tried to fit longer instructions | Can lower the limit, not raise it. See 2 |
| `task_update` | Added by the runtime to the first tool call | Gemma4 filled it wrong and the tool did not run. See 3 |
| `brain.auto_fact_extraction` | Turned off | The switch works and saves one model call per turn |
| Freshness check | Not chosen, runs by itself | Finished answers were lost behind it. We replaced the function. See 4 |
| `cancel_event` | Stops the turn when the decision is saved | Works, but raises a plain `RuntimeError`. See 5 |
| Closure judge | Not chosen, runs by itself | Can replace the model's answer. See 6 |
| `ProviderError`, `TurnTimeoutError` | Another try, and then the report comes out without the AI | Works |
| Portal setup preset | `openminion setup --provider cortensor-portal` | Works on the first try |
| Memory, skills, delegation, approvals | Not used | Not tested |

## Details

**1. Long instructions are cut.** Our solved examples and half of the rules never reached the model. Already reported as [#811](https://github.com/openminion/openminion/issues/811). Workaround: keep `instructions` under about 600 characters and put the method in the message. Our test `test_full_turn_hides_secrets_and_keeps_every_instruction` fails if this comes back.

**2. `context.identity_budget.total_tokens` cannot raise the limit.** We found no existing report. Setting 1200 still uses 160, because the code takes the smaller of the two.

```bash
python docs/repros/identity_budget_only_lowers.py
```

```text
total_tokens=None: kept 246 characters, truncated=True, cap used=160
total_tokens=80: kept 129 characters, truncated=True, cap used=80
total_tokens=1200: kept 647 characters, truncated=True, cap used=160
```

Expected: 1200 fits all 1,621 characters, or the setup warns that the value has no effect.

**3. A wrong optional `task_update` stops the tool.** Gemma4 sent `"operation": "start"` with no objective, and `read_code` never ran. Already reported as [#719](https://github.com/openminion/openminion/issues/719). Workaround: give the model the exact value to send.

**4. The freshness call can lose a finished answer.** When the model calls a tool without freshness data, OpenMinion holds that call and first asks the model whether the request depends on current facts. On Portal this second call failed every time we saw it (502, `model_tool_contract_violation`), after 20 to 220 seconds. In our log, OSS-20B had already written two complete answers, and both were lost while the turn waited. Our tools are local, so the question is never useful here, and we found no setting to turn it off. Workaround: [quiet.py](src/check_audit/quiet.py) replaces the function, and `test_the_answer_is_not_held_by_another_question` fails if the call comes back. Related: [#635](https://github.com/openminion/openminion/issues/635), [#718](https://github.com/openminion/openminion/issues/718).

**5. Cancel has no error type of its own.** The caller has to catch `RuntimeError`. Already reported as [#952](https://github.com/openminion/openminion/issues/952).

**6. The answer can be replaced.** When the closure judge failed, the text became "closure judgment unavailable" and `run_state` stayed `completed`. Already reported as [#1021](https://github.com/openminion/openminion/issues/1021) and [#1207](https://github.com/openminion/openminion/issues/1207).

**7. The limit of a turn includes its own retries.** We gave a turn 420 seconds, a little more than the slowest good answer. The provider returned 502 after 176 seconds, OpenMinion asked again inside the same turn, and the second answer was right but arrived 21 seconds after the limit. This is how it is documented, but it is easy to miss: the limit has to cover two or three requests, not one.

**8. Some right answers come as text.** With one tool and clear instructions, OSS-20B wrote the arguments of the call as plain JSON text, with `"operation": "submit_groups"`. The text was right for five of six pairs, and we threw it away. Now `AgentRunResult.text` goes through the same checks as the tool.

**9. Cancel frees the agent, not the network.** `cancel_event` stops our turn at once. On Portal, the question we left behind seems to keep its place: after a few cancelled questions, new ones got `router_capacity_full` for several minutes. So asking again has a price, and we send the same question twice at most.

## How we measured

`tools/measure_proxy.py` sits between OpenMinion and the provider and logs each request without the key. `tools/show_log.py` prints the summary.
