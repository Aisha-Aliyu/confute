# 6. Give the agent three tools and nothing else

December 2026. Accepted.

## The problem

The agent reads text that a stranger wrote, and some of that text may try to give it orders. Whatever the agent can do, the author of a pull request can try to make it do.

## Options

1. The tools that come with the Agent SDK, with rules about which commands are allowed. Powerful, and the rules have to be right every time.
2. Only the built-in tools for reading, with a check on every path. Smaller, but their details change with new releases of the library.
3. All of those switched off, and three small ones instead: read part of a file, search for text, prove a claim.

## Decision

Option 3. The three tools are plain Python functions, and they can be tested without a model. Reading stops at the edge of the repository. There is no shell, no web and no way to write a file. The only way to report a bug is to prove it.

The agent starts in an empty folder and loads no settings, so no file in the pull request can configure it. Text stays text: a description that mentions `@/etc/passwd` doesn't bring in that file.

If somebody does talk the agent into something, it can waste the budget, keep quiet about a bug, or put words of theirs into a claim. It can't do more than that.

## What it costs

- The search finds text exactly as written. It knows no patterns.
- The agent can't try something out. Every idea has to go through a test.
- The SDK brings a program of its own, about 300 MB, so the first install is slow.
