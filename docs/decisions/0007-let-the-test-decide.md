# 7. Let the test decide whether a bug is still there

December 2026. Accepted.

## The problem

People push again after a review. Confute then has to know which of its earlier findings are fixed, and it must not report the others a second time. The model finds new words for the same bug every time, so comparing texts doesn't help.

## Options

1. Compare the place, meaning the file and the function. Easy, but a second bug in the same function would never be reported.
2. Ask the model whether two findings are the same. That costs money, and it can be wrong.
3. Keep the test in the comment and run it again on the new code.

## Decision

Option 3. Each comment ends with the claim and its test, in a form that GitHub doesn't show. The next review runs these tests on the new code before anything else. If one still fails as predicted, the agent is told that this bug is known. If it passes, Confute puts "Fixed" on top of the comment.

Only comments from Confute's own account count. Otherwise the author of a pull request could write one that says a bug is known, and Confute would keep quiet about it.

## What it costs

- The comments are the only memory. If somebody deletes one, Confute may report that bug again.
- Each finding that is still open adds a container run to every review.
- The agent can still take a known bug for a new one and prove it again.
- In GitHub Actions, all workflows of a repository share one account. Another workflow could imitate a comment, but whoever can add one can do worse.
