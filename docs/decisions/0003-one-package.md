# 3. One package, no services

December 2026. Accepted.

## The problem

A review has clear stages: read, map, investigate, test, report. They could be separate services with a queue between them, or modules in one program.

## Options

1. A service per stage. Each could scale and deploy alone.
2. One package with a module per stage.

## Decision

Option 2. One review is one process on one machine, and the stages wait for each other anyway. Splitting them would add a network, a queue and several deployments to a program that finishes in minutes.

The modules still have to stay apart. Each has one job and a small set of functions, and only `review` puts them together.

## What it costs

- One release covers everything, so a fix to the report also ships the agent.
- If Confute becomes a hosted service, the stages will need a queue between them. The module boundaries are where the cuts would go.
