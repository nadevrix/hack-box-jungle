# What We Learned

## Building the agent

**Give the model the smallest job that only a model can do.** We started with an agent that opened the code and judged every warning. On Portal one project took 20 minutes, and our own exam never gave it a mark, because it was too slow to finish. Then it wrote a whole report, and no report was ever saved. Now it does one thing that code cannot: see that two tools say the same in different words, and write that in one line.

**Let plain code do what plain code can do.** Running tools, reading their formats, hiding secrets and putting the list in order need no AI. Wapiti wrote about 50,000 characters for a five-page app. The model gets a short line for each problem.

**One question with the whole list beats many small ones.** Comparing warnings one by one sounds lighter. On a network where each answer takes minutes, the number of questions is the cost.

**Read the log before blaming the model.** For a day we thought the model was failing. The log showed right answers that we lost ourselves: one behind an extra question, one written as text, one that came 21 seconds after our own limit.

**Do not crowd a shared network.** Two exams left running at the same time filled the five places of the model, and then every request said "capacity full". We had made our own outage.

**Keep what the tools said.** The joined line is the title, and the original words stay under it. Code drops a joined line that has a number no tool said.

**A failure must never look like a pass.** When a tool cannot run, or no tool reads a language, the report says so. If the model never answers, the list comes out complete, only with repeated lines.

**The audited project fights back.** A repo can carry its own ignore files. Our test found that Gitleaks still obeys a `.gitleaksignore` in the project when another path is given, so we delete it from our copy.

**Read the scale of each tool.** Wapiti uses 0 to 4. We guessed it wrong at first, and a command hole came out as "medium". Running it on our own broken sample showed it.

## Results with the real model

`evals/join.py`: ten warnings about one Dockerfile, with three repeated pairs.

| Model on Portal | Runs | All three pairs, none wrong | No answer |
|---|---|---|---|
| `oss-20b` | 6 | 5, in 115 to 623 seconds | 1 |
| `gemma4` | 1 | 0 | 1 |

It is one small exam, so it shows that the idea works, not how often it fails on other projects. Only the last `oss-20b` run also asked for the joined lines.

## Feedback for OpenMinion

1. **Do not hold a finished tool call behind another question.** The freshness check made us lose complete answers. A setting to turn it off for local tools would fix it.
2. **Say when instructions are cut.** The agent looks fine and only behaves a little worse. A warning in `AgentRunResult` would be enough.
3. **Ignore a wrong optional `task_update` on the first turn** instead of dropping the tool call.

## Feedback for Cortensor Portal

1. **Sign-up and the first key took minutes**, and the OpenMinion preset worked at once.
2. **The strict tool check is useful, but hard to act on.** `model_tool_contract_violation` does not say which field was wrong.
3. **Show the status in the API error.** On December 17, 2026 at 04:45 UTC the [public stats](https://api.cortensor.app/public/stats/summary) reported a partial disruption: 757 requests in 24 hours, 55% failed, and the slowest 5% took more than 7 minutes. A client only sees a timeout.
4. **Busy and lost look different, and that helps.** "Capacity full" comes back at once, so waiting 25 seconds works. A lost task says nothing for minutes, so a client needs its own limit.
