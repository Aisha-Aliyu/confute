# 1. Prove every finding

December 2026. Accepted.

## The problem

A language model will tell you about a bug that isn't there in the same tone as one that is. If Confute passes everything on, the reader has to do the checking.

## Options

1. Trust the model and ask it for a confidence score. Cheap, but the score comes from the same place as the mistake.
2. Ask a second model to check the first. Better, but two models can agree on the same wrong idea.
3. Make every claim pass a test that runs on the real code.

## Decision

Option 3. A finding is a claim, the line that says what the code should do, and a pytest test that fails on the new code in the way the claim predicted.

## What it costs

- Confute misses bugs that don't fit in a small test: races, slow queries, bad design.
- It only works where pytest works.
- Every claim costs a container run, so a review takes minutes.
- The test itself can be wrong. The benchmark has to measure how often.
