# Reporting a flaw

**This is experimental, and not for real funds.** No version of it is supported for holding anybody's money.

**Please report privately** what could cost the users of a program built on this: open the repository's *Security* tab on GitHub and choose *Report a vulnerability*. Only the maintainers see it. If that button is missing, open an issue that asks for a private way to talk, and leave the details out.

Everything else may go into a public issue: a mistake in a document, a check that fails, a question.

## What helps most

- A history of calls, with numbers, after which somebody has lost what [the rules](docs/kernel.md) say they keep. `tests/cross_margin_reference.py` is a small ledger to try one on.
- A statement in [invariants.md](docs/invariants.md) that says less than the sentence beside it.
- A rule that is kept exactly and still is a bad rule. No proof can notice that.
- A way to make a check pass that shouldn't.

A flaw in Rattle or AnTT belongs to [their repository](https://github.com/anthropics/rattle). Tell us too if a proof here rests on it.

What is known and accepted already is in [assumptions.md](docs/assumptions.md) and [section 13 of the rules](docs/kernel.md). There is no reward for reports, and nobody promises how fast an answer comes. Fixes go to the newest version only.
