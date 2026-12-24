# 8. Allow models from other companies

December 2026. Accepted.

## The problem

A key for Claude costs money. Somebody who only wants to see what Confute does shouldn't need a credit card first, and neither should I while I build it.

## Options

1. Claude only. One thing to test, and the setup that Anthropic supports.
2. A second agent for the format that most other companies use. Then I would write and maintain the loop that the Agent SDK already gives me.
3. The same agent with another address. Some companies answer in Anthropic's format, so the SDK can talk to them without knowing the difference.

## Decision

Option 3. Claude stays the default. An address and a key switch to another company, and `--model` names the model.

The two always go together. If only one is set, Confute stops, because a key for Claude would otherwise be sent to the other company. For the same reason the agent doesn't get the keys for Claude when another address is set.

The model can be a weak one without making Confute less honest. It still has to prove each bug with a test, so a weaker model mostly means more missed bugs.

## What it costs

- Anthropic doesn't support this. A new version of the SDK can break it.
- Nobody tells the SDK the price of such a model, so the budget works with a guess.
- Free models are slow and have a limit per day. OpenRouter allows 50 requests. The first complete review, of 20 changed lines, took 15 of them and six minutes.
- The code goes to one more company, and the ones that give models away often keep what they get. That is fine for public code only.
