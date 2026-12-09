# Test before every push

Install the local hook once:

```bash
git config core.hooksPath .githooks
```

The hook runs `python3 scripts/pre_push.py`. It performs the repository sharing checks, root tests, prompt-caching evidence reconstruction and corruption checks, a fresh 72-task local rehearsal, the full research-and-review build, and its two-service HTTP checks. Failed checks block the push. Working reports are written under ignored `.runs/` directories.

On Apple Silicon, the hook selects the native Python architecture even when Git itself runs under Intel emulation. This keeps compiled Python dependencies compatible with the verification process. Linux and Intel Macs use the normal interpreter.

The prompt-caching reference must be a completed live study covering Sonnet, Opus and Fable through both Python and Java clients. Producing-source hashes must match active code. If those inputs change, rerun the full live study, audit it and export the reviewed evidence before pushing. Paid calls require explicit user authorization and a new stated allowance; the hook itself never makes paid calls.

Documentation-only changes do not change measured execution code. They still receive the provider-free software checks before a push. GitHub Actions repeats the checks after the commit reaches GitHub.

Never publish credentials, local environment files, internal notes or machine state. The release scan examines the candidate Git files, not merely the working-tree README. Use a public GitHub noreply address in commit metadata.
