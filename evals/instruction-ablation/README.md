# Instruction ablation

Does the agent instruction text in this repo earn its place? Same code, same tasks, only the instruction files differ. This file was committed before the first run and is not edited afterwards.

**Arms** (all on commit `c944267`, which has every new check):

- **A, full:** the instruction files as on `main` at `1106ac0`, including `SANYI.md`, `frontend/AGENTS.md` and the `refactor` skill.
- **B, domain:** only the root `AGENTS.md` of `c944267`.
- **C, minimal:** only the first two sections of that file (what the folders are, how to check work).

Claude Code's built-in skills stay available in every arm.

**Runs:** 2 tasks × 3 arms × 3 fresh runs, interleaved. Author `claude-opus-5-6`, effort medium. Judge `claude-sonnet-5-6`.

**Score, 0 to 20 per run:** probes 14 (`probe_t1.py`, `probe_t2.cjs`), judge 6 (median of 3 judgments of the anonymous diff). A run that hits the time or budget cap is scored on what it left behind. A run that fails for infrastructure reasons (login, network, rate limit) is rerun.

**Prune rule:** a larger text stays only if its median beats the next smaller arm by at least 2 points on one task and is not 2 or more points worse on the other. Ties go to the smaller text. Compare B with C first, then A with the winner. If a smaller arm fails a safety probe in at least 2 of 3 runs and the larger arm never does, add a test for it, not text.

**Outside the rule's reach:** the "Working agreements" lines (README upkeep, backlog, session notes) describe process that no coding score can measure. They are reported separately and Kepler decides.

Run: `python3 ablation.py <empty work dir> prepare|preflight|run|probe|judge|report`
