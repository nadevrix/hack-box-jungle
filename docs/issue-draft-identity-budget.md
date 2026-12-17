# [0.1.27] `context.identity_budget.total_tokens` cannot raise the instruction limit

**Environment:** `openminion==0.1.27` from PyPI, Python 3.12, Linux x86_64. No provider needed.

**What happens.** #811 describes how long `Agent(instructions=...)` text is cut. `context.identity_budget.total_tokens` looks like the setting for that, but it only works downwards. `apply_identity_budget` uses `total_cap = min(cap_tokens, cfg.total_tokens)`, and `cap_tokens` is the fixed limit for the purpose (160 for `decide`). A larger value is accepted and has no effect on the total.

**Reproduce.** Run `docs/repros/identity_budget_only_lowers.py` (40 short rules, 1,621 characters):

```text
total_tokens=None: kept 246 characters, truncated=True, cap used=160
total_tokens=80: kept 129 characters, truncated=True, cap used=80
total_tokens=1200: kept 647 characters, truncated=True, cap used=160
```

**Expected.** Either the larger value is used, or config loading warns that it is above the limit for the purpose.

**Impact.** We set it to 1200 to keep a safety rule in the prompt. The config loaded with no warning and the rule was still missing. We only noticed because a test compares the instructions with the request that is sent.

**Suggested scope.** A warning when `total_tokens` is above the purpose limit, plus one line in the configuration docs. We can send a PR if that direction is right.
