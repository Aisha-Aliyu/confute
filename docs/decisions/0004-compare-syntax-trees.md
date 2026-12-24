# 4. Compare syntax trees and match uses by name

December 2026. Accepted.

## The problem

The agent needs to know where to start: which functions changed, and which code depends on them. A diff answers in lines. Lines also change when somebody runs a formatter, fixes a comment or moves a function.

## Options

1. Take the changed lines from the diff and look up the function around each one. Works for any language. A pull request that only reformats code would light up everywhere.
2. Read both versions into syntax trees and compare them function by function. Then search the repository for the names of the ones that differ.
3. Use the index of a type checker. It knows which class a method belongs to, but only after the project and everything it depends on are installed.

## Decision

Option 2. A tree has no comments and no formatting in it, so what differs is code. Finding uses by name needs nothing but the files, and it usually takes under a second.

## What it costs

- Common names bring strangers along. Change one `save` in Django and the map lists every `.save` in the repository. Uses in nearby folders come first, and the agent has to judge the rest.
- A name put together while the program runs is missed. Django calls `_get_next_day` through `getattr(view, "_get_next_%s" % period)`, so the map finds no use of it.
- Confute reads code with the Python it runs on. A file written for Python 2 is reported as skipped.
- Python only. Another language would need its own reader.
