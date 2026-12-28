# Confute

Confute reviews pull requests and proves the bugs it reports.

When it suspects a bug, it writes a small pytest test and runs it against your code in a locked container. If the test fails the way Confute predicted, you get a comment on that line with the test attached. If it doesn't, the suspicion is dropped and you never hear about it.

To confute something is to prove it wrong with evidence.

Website, with a real review to read: [confute.vercel.app](https://confute.vercel.app)

![Confute on a laptop and a phone: its test passes on the old code and fails on the new code](docs/screenshots/banner.png)

## Where it stands

Confute is under construction. Today the command line reads any pull request you have access to, works out which functions it changes, finds the code that uses them, and proves a bug with a test you write. `confute review` hands that work to an agent. I'm measuring now how many bugs it finds in pull requests of other projects, and the [results](https://confute.vercel.app/results) grow every night. One of the bugs it found is in the newest release of pydantic-settings, and I know of no report of it. The [roadmap](docs/roadmap.md) shows what comes next.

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

This needs a key for Claude. The change and the files that the agent opens are sent to the company behind the model, so check that you may do that before you review private code.

It also works with a model of another company, if that company answers in Anthropic's format. OpenRouter does, and some of its models are free:

```shell
export ANTHROPIC_BASE_URL=https://openrouter.ai/api
export ANTHROPIC_AUTH_TOKEN=...
uv run confute review marshmallow-code/marshmallow#2894 --model "nvidia/nemotron-3.5-super-vl:free" --budget 10
```

Free models are slow, and Anthropic [doesn't support](https://code.claude.com/docs/en/llm-gateway) this setup. Confute doesn't know what such a model costs, so it counts with a high price. That is why the budget here is 10. [.env.example](.env.example) lists all the keys that Confute takes.

On 25 December 2026 this command printed the following, after three and a half minutes:

```text
marshmallow-code/marshmallow#2894: Fix Constant field rejecting None values during load

1. src/marshmallow/fields.py:2068
   Constructing ``fields.Constant(42, required=True)`` used to succeed but now raises ValueError because ``load_default`` is injected into kwargs before ``super().__init__()`` trips Field's "'load_default' must not be set for required fields." guard.

   src/marshmallow/fields.py:2067 says: def __init__(self, constant: _ContantT, **kwargs: Unpack[_BaseFieldKwargs]):
   The old code passes the test and the new code fails it.
   ValueError: 'load_default' must not be set for required fields.

   | from marshmallow import fields
   |
   |
   | def test_constant_field_accepts_required():
   |     # Constant's signature accepts base field kwargs via
   |     # ``**kwargs: Unpack[_BaseFieldKwargs]`` (which includes ``required``),
   |     # so ``Constant(42, required=True)`` must construct without error.
   |     field = fields.Constant(42, required=True)
   |     assert field.required is True
   |     assert field.load_default == 42

Claims tested: 1 proven. Cost: unknown, 82,685 tokens in 9 steps.
```

The bug was real. The maintainers [repaired it](https://github.com/marshmallow-code/marshmallow/pull/2901) seven weeks after the pull request.

I knew this one while I wrote the instructions for the agent, so it shows that the idea works, and not how often. To find that out, a workflow reviews twelve other pull requests, a few every night. [Decision 9](docs/decisions/0009-measure-with-real-bugs.md) explains how I chose them and what counts as found.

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
- [Security review](docs/security-review.md): who might attack Confute, what stops them, and what is still open
- [Security policy](SECURITY.md): how to report a vulnerability

## License

[MIT](LICENSE)
