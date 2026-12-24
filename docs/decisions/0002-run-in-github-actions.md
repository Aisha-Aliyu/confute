# 2. Run in the user's GitHub Actions

December 2026. Accepted.

## The problem

Confute runs code from pull requests, which is code nobody has reviewed yet. It has to run somewhere, and somebody has to pay for that and keep it safe.

## Options

1. A hosted GitHub App. One click to install, history in one place. I would be running strangers' code on my servers, holding access to their repositories and paying for their reviews.
2. A command line tool only. Safe and free, but people forget to run it.
3. A GitHub Action, with the same command line underneath.

## Decision

Option 3. Each review gets a fresh virtual machine from GitHub that is deleted afterwards. The code never leaves the place it already lives, except for the parts the model reads.

## What it costs

- Users bring their own API key.
- No history across repositories, and no dashboard.
- Pull requests from forks get no secrets from GitHub, so they are skipped there. The command line still works for them.
- Private repositories spend their own Actions minutes.
