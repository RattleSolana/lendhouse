# Working agreement

This is a neutral, configurable lending kernel, written and proved in Rattle and AnTT, that anyone can build a program on. `kernel/` holds only the lending rules and knows of no chain. `programs/minimal` is an example of its use. Products are separate and built on top, and nothing here speaks of one. It must not be represented as safe for real funds.

- **One candidate.** `docs/integration-status.md` says what it is, what blocks it and what comes next. Keep it right as work lands. Before another model or fork, name the open question that it settles.
- **Each financial rule** says its units, who owns what, its transitions, who may ask, how it rounds, how it fails and who bears a loss. Properties are linked to the functions that run: a checked statement about a model isn't evidence that a program keeps it.
- **Never get a pass** by weakening a statement, adding a hypothesis or an axiom, leaving a hole or switching off a test. A statement that changes on purpose is written down in `docs/decisions.md`, with the reason.
- **Proved** means that the checker accepted it from an empty cache. Each file for Solana is proved to its bytes, and its hash is recorded.
- **Verify in proportion**, at each boundary: proofs, bytes of accounts and custody, the compiled file, real runs, attacks. Record versions, hashes, failures and what stays assumed. Have someone who hasn't seen the reasoning review what matters.
- **Keep it simple:** one source of truth for each rule, checked arithmetic, explicit failures, and little said twice. Mark all of it experimental.
