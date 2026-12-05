# Security policy

## Status of this project

LedgerFlow AI is a hackathon project. **It has no authentication or authorisation and is demo-only, on synthetic data.** Anyone who can reach a running instance can read every figure and source file it serves and can record a decision. Do not run it with real client data, and do not treat any hosted instance as private.

All data in the repository is synthetic (Keane & Keith synthetic data, Alfrd, CC BY 4.0). The pack deliberately contains hostile test content: a supplier PDF with an instruction addressed to AI assistants, and a bank-detail-change email from a lookalike domain. These are test fixtures, not incidents.

## Reporting a vulnerability

- Open a private security advisory on the GitHub repository (Security tab, "Report a vulnerability"), if that feature is enabled for the repository.
- Otherwise open an issue that says a security problem exists, without the details, and a maintainer will arrange a private channel.
- Do not put a working exploit, a key or personal data in a public issue.

No dedicated security contact address has been set up. No response time is promised; this is a small volunteer team.

## Scope

In scope:

- The close engine and Flask reference UI in `agent/`.
- The JSON API, review pipeline and frontend, once they are in the repository.
- Anything that lets document, email or reply content change a figure in the return, record a decision, or steer the model into an action.
- Reading files outside the repository through the source viewer.
- A secret committed to the repository or its history.

Out of scope:

- The absence of authentication, authorisation and rate limiting. This is known and stated above.
- The contents of the synthetic data pack.
- Third-party services (the LLM provider, hosting platforms).

## Secrets policy

- No keys, tokens or passwords in the repository, in code, in tests, in documentation or in commit history.
- Secrets are read from environment variables. `.env` is git-ignored.
- The pre-commit configuration runs gitleaks and a private-key check. Install it with `pre-commit install`.
- A secret that is committed is treated as exposed: revoke and rotate it first, then remove it from history.
- Keys are never placed in prompts, logs or traces.

## More detail

See `docs/THREAT_MODEL.md` for assets, trust boundaries, the STRIDE table and the OWASP LLM Top 10 checklist, including the risks accepted for the demo.
