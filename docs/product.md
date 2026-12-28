# Product

## The problem

Review bots are cheap to run and expensive to read. Most of what they say is a guess, and a person has to check every guess. A [study of AI review tools on GitHub](https://arxiv.org/abs/2508.18771) looked at what happened to their comments. Depending on the tool, between 0.9% and 19.2% led to a change in the code. For human reviewers it was 60%.

People stop reading a tool like that, and then they miss the one comment that was right.

## The idea

Make the tool do the checking. Before Confute reports a bug it has to write a test that shows it, and the test has to fail on the new code. A claim it can't prove never reaches the pull request.

## Who it is for

- The author of a pull request, who wants to hear about a bug before the reviewer finds it, with a way to reproduce it.
- The reviewer, who has twenty changed files and wants to know where to look first.
- The maintainer of an open source project, who gets changes from strangers and has little time for opinions.

Version 1 is for Python projects that already use pytest.

## What it does

1. Reads the pull request: title, description and changed lines.
2. Reads the code around it: the functions that changed, what calls them, their tests and docstrings.
3. States each suspected bug as a claim: this input, this result, and the line in the repository that says it should be something else.
4. Writes a pytest test for the claim and runs it on the code before and after the change.
5. Drops the claim unless the test fails on the new code in the predicted way.
6. Comments on the line, with the test and its output.
7. Looks again after each push without repeating itself.

## How well it has to do it

These are the targets. The [results](https://confute.vercel.app/results) show how far it still has to go.

| Quality | Target | How it is measured |
| --- | --- | --- |
| Trust | At least 9 of 10 reported bugs are real | Benchmark of pull requests with known bugs and clean ones |
| Speed | Under 5 minutes for a pull request of up to 400 changed lines | Timed in GitHub Actions, 95th percentile |
| Cost | A spending limit on every review, set by the user | Recorded in each report |
| Safety | Code from a pull request never sees a token, a key or the network | Tests that try to break out, run in CI |
| Repeatability | Reviewing the same commit twice adds no second comment | Integration test |

When trust and coverage pull in different directions, trust wins. A missed bug leaves you where you were. A false alarm costs you time and the habit of listening.

## Rules

- No proof, no comment.
- No comments on style, naming or formatting. Linters do that better.
- It never approves, blocks, merges or edits code. People do.
- It says when a review is partial, and why.

## Cases it has to handle

- A pull request with no Python in it, or with thousands of files.
- A project whose tests can't be installed or don't run.
- A test that passes on one run and fails on the next. That proves nothing, so it doesn't count.
- A bug that was already there before the change. Worth knowing, but not this author's fault.
- A title, comment or file that contains instructions aimed at the model.
- A force push while a review is running.

## Left out of version 1

| Left out | Why |
| --- | --- |
| Languages other than Python | The proof has to run, and every language needs its own test runner. Better to do one well. |
| Accounts, a dashboard, a database | Confute runs in your repository and stores nothing, so there is nothing to sign in to. |
| Fixing the bug for you | A fix needs its own review. The failing test already tells you when yours works. |
| Pull requests from forks, inside GitHub Actions | GitHub doesn't give those runs any secrets, for good reason. You can still review one from your own machine. |

## What could go wrong

- The model writes a test with the wrong expectation, and the test "proves" a bug that isn't one. That is why every claim has to point at the line that says what the code should do, and why the benchmark includes clean pull requests.
- Some real bugs are hard to show in a small test, such as race conditions. Confute will miss them, and the docs should say so.
- Reviews cost money. The limit is enforced by the tool and not left to the model.
