# Add an experiment

1. Create `experiments/<descriptive-slug>/` using the template. Keep it independent of sibling experiments and the author's original workspace.
2. Add code, required inputs, a dependency lockfile, recorded outputs, a result checker and the applicable license.
3. Write its README: question, method, exact commands, expected counts, observed result, negative control, environment and limits.
4. Add `experiment.json` and a catalog entry in the root `experiments.json`. Commands are argument arrays, executed from that experiment's folder. The shared runner reads this data; do not add a branch for its name.
5. Supply a provider-free `verify` command. Add `recorded` or `rehearsal` modes where meaningful. Explain why automation is unavailable if a step needs hardware, restricted data or an interactive service.
6. Add a GitHub Actions job only when the dependencies and checks can run there. Keep provider secrets out of automatic jobs. Pin external actions to full commit hashes.
7. Run `python3 scripts/verify_repository.py`, its actual experiment checks and a credential scan. Record current outcomes without upgrading older observations into a new measurement.
8. Keep a stable folder and use result subdirectories for new runs. Add the related link only only when it is real and verified.

Build outputs belong in ignored `target/`, `.cache/`, `.runs/` or equivalent folders. Recorded evidence is tracked. A source or result hash detects a changed file; it does not prove that a method or interpretation is correct.
