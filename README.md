# Hack Box Jungle

**There are beasts in your code.** Paste a public GitHub link, choose what you want to know, and get one ordered list of what is dangerous and how to fix it.

Ten security tools look at the project. Each one speaks its own language and several tell the same problem. Two [OpenMinion](https://github.com/openminion/openminion) agents on Cortensor Portal find the repeated ones and write one line with what all of them said.

Built for Cortensor Hackathon #5 on `openminion==0.1.27`. MIT license. Photo credits are in [credits.txt](src/check_audit/web/credits.txt).

## What you can ask

| Question | Tools | Box |
|---|---|---|
| Are my keys in plain sight? | Gitleaks, Trivy | White: we read the code |
| Can my code be abused? | Bandit (Python), Semgrep with our own rules (JavaScript, TypeScript) | White |
| Am I using broken parts? | OSV-Scanner | White |
| Is my server built well? | Trivy, Hadolint, ShellCheck, Zizmor | White |
| Does it start? | Docker: Flask, FastAPI, Django, Next.js, Vite and simple Node servers | Black: we turn the project on |
| What does a stranger see? | Our probe, Feroxbuster, Wapiti | Black |

Each tool is like a Swiss army knife. *Edit* shows its blades, so you can pick only some. The page looks at your repo first and marks what does not apply. [Tools we tried](docs/tools-tried.md) says which ones we left out, and why.

## Run it

You need Linux, Python 3.11 to 3.13, git, Docker, and a key for one model provider.

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e .
docker/build.sh                             # four images, about 2.2 GB

export CORTENSOR_API_KEY=...                # free at https://portal.cortensor.network
check-configure --model oss-20b --comparer gemma4    # writes .openminion/, without the key
check-audit examples/leaky-shop             # in the terminal: it starts, but is full of holes
check-audit examples/broken-shop            # it does not start, and the report says why
check-web                                   # or the page, at http://127.0.0.1:8000
```

No key? `check-audit examples/leaky-shop --no-ai` gives the same list without joining the repeated lines.

Any OpenMinion provider works, for example `check-configure --provider openai --model gpt-4.1-mini` with `OPENAI_API_KEY`.

## Let your AI use it

Most people already work with an AI agent, so nobody has to learn an API. The page has a button that copies one sentence, such as "Read https://.../llms.txt and use it to check my project". The agent reads [those instructions](src/check_audit/web/llms.txt) and opens one address:

```text
GET /check/OWNER/PROJECT                    202 while it works, then 200 with the report in Markdown
GET /check/OWNER/PROJECT?only=secrets,deps  only some of the six questions
```

No key and no account, for public GitHub projects. The same limits as the page apply. For private projects, see below.

## The public page

https://hack-box-jungle.pages.dev

```text
visitor -> the door (Cloudflare Worker + D1) <- the kitchen (a computer with Docker, check-kitchen)
```

- **The door** is always open. It shows the page, keeps the line in order of arrival and the reports, and lets people in. It never sees the code of a project.
- **The kitchen** asks the door for work, so it needs no open port and no fixed address. When that computer is off, the page says that the jungle is resting, and the projects keep their place.
- **Private projects:** the person enters with a GitHub App that can only read the projects they choose. GitHub gives the permission. A key, made on the page, only tells us whose account it is, so that an AI agent can use it.

The code is in [cloud/](cloud). To run your own: create a D1 database and put its id in `cloud/wrangler.jsonc`, load `cloud/schema.sql`, set the secrets `KITCHEN_KEY` and `VAULT_KEY`, and run `wrangler deploy`. `cloud/short` is a Cloudflare Pages project that only gives the door a shorter address. Then start `check-kitchen` with `DOOR_URL` and the same `KITCHEN_KEY`. `python cloud/test_door.py` and `cloud/test_private.py` test a door that runs with `wrangler dev`.

## Tests

```bash
pip install -e '.[dev]' && pytest
```

They need no key. Nine of them run the real OpenMinion loop against a scripted model on localhost. Tests that need Docker are skipped if `docker/build.sh` was not run.

With a key, `python evals/join.py .openminion/agents.json oss-20b` asks the real model to find three repeated pairs among ten warnings.

## How the OpenMinion SDK is used

```text
GitHub link -> line -> tools -> a small translator per tool -> comparer -> hands -> ordered list
```

1. Plain code runs the tools and turns each format into the same short line. Wapiti alone writes about 50,000 characters for a five-page app, and the models never see them.
2. **The comparer** is an `Agent` with no tools. It gets one new warning and the list, and answers with one number: which line tells the same problem, or 0. Then a new agent takes the next warning with a fresh mind. Code asks only the questions that make sense: the same file, or a page and the code behind it.
3. **The hands** are a second `Agent` with one `@tool`, `READ_ONLY`: `submit_groups(groups, lines)`. For the warnings that match, it writes one line with what all of them said.
4. Plain code checks every answer. A number that is not in the list is rejected and the question goes out again. If a joined line has a version, CVE or other number that no tool said, we drop that line and keep the tool's own words.
5. When an answer is saved, `cancel_event` ends the turn. This skips the closing model calls.
6. `ProviderError` and `TurnTimeoutError` mean another try for that one question. What was answered is remembered.
7. On the page, the report is out as soon as the tools finish. The agents improve it afterwards, and never hold the line. If they do not finish, the list is complete and says so.
8. Plain code puts the list in order, using the severity that came with each warning.

On Portal we use `gemma4` to compare and `oss-20b` as the hands. With one model, the hands do both things, in parts of 25 lines.

The agents do not decide if a warning is true. We tried that and turned it off: see [What We Learned](WHAT_WE_LEARNED.md). It is still there as `check-audit --judge`.

## Safety

Starting a stranger's code is the risky part, so it is split in two containers:

1. **Install.** It reaches the package stores and nothing else, through a small proxy with a fixed list. Pip takes ready-made wheels only. npm gets a new `package.json` with plain versions, and runs no install scripts. No code of the project runs here.
2. **Run.** It has no network at all, a read-only disk, no privileges, and small limits for memory, CPU and processes. The outside tools join this same closed network, so they can only reach our own copy of the app.

Both are removed at the end. Containers share the kernel of the machine, so do not run this next to something valuable.

- The audited repo cannot silence the tools: its ignore files and `# nosec` comments do not count.
- Every secret Gitleaks finds is covered before anything reaches the model, the logs or the page. A secret it misses is not.
- The model gets the warnings, with file names and lines. It does not get the code.
- Anyone with the link of a public report can open it. The report of a private project opens only for the account it belongs to.

## Use it well

Check projects that are yours, or that you have permission to check. The outside tests run only against our own copy, in a container with no network: there is no way to point them at a live website. `examples/leaky-shop` is broken on purpose, so never deploy it. More in [SECURITY.md](SECURITY.md).

## Limits

- Git history is not scanned.
- In a repo with several packages that use each other, it installs one package only.
- Projects that need a package without a wheel, a database, keys or a lot of memory do not start here. The report says so.
- Languages without a tool, such as Go or PHP, are named in the report as not looked at.
- The outside test makes about 150 quick visits. It is not a real load test.
- The comparer takes up to 24 questions for each project, the most serious warnings first.
- A clear result means these tools found nothing. It does not mean the project is safe.

More: [Building Blocks Tested](BUILDING_BLOCKS_TESTED.md), [What We Learned](WHAT_WE_LEARNED.md).

## License

The code is MIT. The security tools keep their own licenses: they are not in this repository, and `docker/build.sh` downloads them. The photos and fonts keep theirs too, listed in [credits.txt](src/check_audit/web/credits.txt).
