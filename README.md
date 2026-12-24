# Confute

Confute reviews pull requests and proves the bugs it reports.

When it suspects a bug, it writes a small pytest test and runs it against your code in a locked container. If the test fails the way Confute predicted, you get a comment on that line with the test attached. If it doesn't, the suspicion is dropped and you never hear about it.

To confute something is to prove it wrong with evidence.

## Where it stands

Confute is under construction. Today the command line can read any pull request you have access to and print what it changes. Reviewing comes next, and the [roadmap](docs/roadmap.md) shows the order.

## Try it

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). It downloads Python 3.14 if you don't have it.

```shell
git clone https://github.com/Aisha-Aliyu/confute
cd confute
uv run confute show pallets/flask#5014
```

```text
pallets/flask#5014: Require a non empty name for blueprints
require-a-non-empty-name-for-blueprints into main, by evgenymozhaev
Files changed: 3 (+10 -0)

  modified  +2     -0     CHANGES.rst
  modified  +3     -0     src/flask/blueprints.py
  modified  +5     -0     tests/test_blueprints.py
```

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
