# Confute

Confute reviews pull requests and proves the bugs it reports.

When it suspects a bug, it writes a small pytest test and runs it against your code in a locked container. If the test fails the way Confute predicted, you get a comment on that line with the test attached. If it doesn't, the suspicion is dropped and you never hear about it.

To confute something is to prove it wrong with evidence.

## Where it stands

Confute is under construction. Today the command line reads any pull request you have access to, works out which functions it changes and finds the code that uses them. Proving bugs comes next, and the [roadmap](docs/roadmap.md) shows the order.

## Try it

You need git and [uv](https://docs.astral.sh/uv/getting-started/installation/). uv downloads Python 3.14 if you don't have it.

```shell
git clone https://github.com/Aisha-Aliyu/confute
cd confute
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
