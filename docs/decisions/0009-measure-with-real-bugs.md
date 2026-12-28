# 9. Measure with bugs that really happened

December 2026. Accepted.

## The problem

I want to know two things about Confute and the model behind it. How many bugs does it find? And how often does it prove something that isn't a bug?

## Options

1. Plant bugs myself. I would plant the kind I already think of, and a swapped operator is easier to spot than a real mistake.
2. Let a second model judge the findings. Then the opinion of one model is the measure for another one.
3. Take pull requests that broke something in real projects, and look at how they were repaired.

## Decision

Option 3. `benchmark/cases.toml` lists twelve pull requests from 2026, from seven Python projects. Six of them broke something. The other six are clean as far as anybody knows: all their lines are still there, and no later commit mentions them.

A bug got into the list when a test for it passed before the pull request, failed with it, and passed again after the repair. These tests are in `benchmark/bugs`.

The repair also decides whether Confute found the bug. Every finding comes with a test, and that test runs on the repaired code. If it passes there, the finding is about that bug. I read the other findings by hand, and `cases.toml` says what they turned out to be.

A review that runs out of time or steps counts as it is, because that is what a user would get too. A review that breaks off because of an error doesn't count, and is repeated.

## What it costs

- Twelve is a small number. It shows a direction, and not a percentage that anybody should rely on.
- Somebody noticed each of these bugs. The ones that nobody noticed are missing.
- A model may have seen these projects in its training, and even the repairs.
- A clean pull request can have a bug that nobody knows of. A finding there isn't wrong by itself.
- OpenRouter gives 50 free requests a day, and one review can need half of them. A full round takes several nights.

marshmallow#2894 also broke something. It isn't in the list, because I looked at it while I wrote the instructions.
