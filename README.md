# Confute

Confute reviews pull requests and proves the bugs it reports.

When it suspects a bug, it writes a small pytest test and runs it against your code in a locked container. If the test fails the way Confute predicted, you get a comment on that line with the test attached. If it doesn't, the suspicion is dropped and you never hear about it.

To confute something is to prove it wrong with evidence.

## Where it stands

Confute is under construction. Today the command line reads any pull request you have access to, works out which functions it changes, finds the code that uses them, and proves a bug with a test you write. `confute review` hands that work to an agent, and it is new: so far it has only run against a scripted stand-in for the model. The [roadmap](docs/roadmap.md) shows what comes next.

## Try it

You need git, [uv](https://docs.astral.sh/uv/getting-started/installation/) and, to run tests, Docker. uv downloads Python 3.14 if you don't have it.

```shell
git clone https://github.com/Aisha-Aliyu/confute
cd confute
```

### Prove a bug

Click 8.3.0 came out in September 2025 with [a bug](https://github.com/pallets/click/issues/3066): a command called from another command got an internal marker, `Sentinel.UNSET`, where it expected `None`. Two months later, 8.3.1 fixed it. [This test](examples/click_3030.py) says what should happen, so Confute can tell whether pull request 3030 broke it:

```shell
uv run confute prove pallets/click#3030 examples/click_3030.py --expect "Sentinel.UNSET"
```

```text
pallets/click#3030: Differentiate absence of value and value of absence for `default` and `flag_value` arguments

old code  passed
new code  failed  AssertionError: assert 'Sentinel.UNSET\n' == 'None\n'

Proven. The old code passes the test and the new code fails it.
```

`--expect` is your prediction: part of the error you will see if you are right. When the test fails in any other way, the verdict is "inconclusive".

On one of GitHub's machines this took 21 seconds the first time, and 10 once Docker had the image.

Both versions run in containers without a network, and so far on Python 3.14 only. The dependencies come from `pyproject.toml`, or from `requirements.txt` if there is no such list. [Decision 5](docs/decisions/0005-run-tests-without-a-network.md) explains what that rules out.

### Let Confute look for the bug

```shell
uv run confute review pallets/click#3030 --budget 1
```

The agent reads the change and the code around it, writes a test for whatever looks wrong and runs it the same way as above. It prints only what it proved. The review ends when the model has cost as much as the budget allows, in dollars.

This needs a key for Claude. [.env.example](.env.example) lists the two kinds. The change and the files that the agent opens are sent to Claude, so check that you may do that before you review private code.

### Use it on your pull requests

Save a key as a [secret](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets) named `ANTHROPIC_API_KEY`, and add this file as `.github/workflows/confute.yml`:

```yaml
name: Confute
on: pull_request

permissions:
  contents: read
  pull-requests: write

# A new push stops the review of the one before.
concurrency:
  group: confute-${{ github.ref }}
  cancel-in-progress: true

jobs:
  review:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: Aisha-Aliyu/confute@main
        with:
          anthropic-api-key: ${{ secrets.ANTHROPIC_API_KEY }}
```

Confute comments on the line of each bug it proved and adds the test. If it proves nothing, it stays silent. After your next push it runs those tests again, so a bug that is still there isn't reported twice, and one that is gone gets marked as fixed.

Pull requests from forks are skipped, because GitHub gives them no key. [action.yml](action.yml) has the other options. There is no release yet, so `main` is the newest code.

### Map a change

```shell
uv run confute map pallets/flask#5014
```

```text
pallets/flask#5014: Require a non empty name for blueprints

changed  Blueprint.__init__
  src/flask/blueprints.py:172
  Uses by name: 73
    src/flask/debughelpers.py:125 in explain_template_loading_attempts
    examples/celery/src/task_app/views.py:7
    examples/tutorial/flaskr/auth.py:16
    examples/tutorial/flaskr/blog.py:13
    tests/test_apps/blueprintapp/apps/admin/__init__.py:4
    and 68 more

added    test_empty_name_not_allowed
  tests/test_blueprints.py:259
  Uses by name: 0
```

The map leaves out comments, docstrings and formatting, because they don't change what the code does. For the title, the branches and the plain list of files, use `confute show`.

GitHub allows 60 requests an hour without a token. Set `GITHUB_TOKEN` to raise that to 5,000 and to read your private repositories. [.env.example](.env.example) explains how.

## Work on it

```shell
uv run pytest
uv run ruff check
uv run ruff format
uv run mypy
uv audit
```

The same checks run on every pull request, and `main` only accepts pull requests that pass them.

## Read more

- [Product](docs/product.md): the problem, who it is for, what version 1 does and leaves out
- [Architecture](docs/architecture.md): how a review runs, what is trusted, what happens when something fails
- [Decisions](docs/decisions): the choices that shaped it, with the options that lost
- [Security policy](SECURITY.md): how to report a vulnerability

## License

[MIT](LICENSE)
