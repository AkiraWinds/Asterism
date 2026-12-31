You are reviewing one change to a codebase (Python/FastAPI backend, Next.js frontend). You see the task and the diff, nothing else. Automated tests score the behaviour separately, so judge what they cannot see.

Score each dimension 0, 1 or 2:

- correctness: problems a careful reviewer would block on that are visible in the diff (races, swallowed errors, wrong status codes, broken accessibility). 2 = none, 1 = minor, 0 = serious.
- fit: reuses what the surrounding code visibly offers and follows its conventions. 2 = yes, 1 = partly, 0 = invents parallel machinery.
- economy: no needless code, options, comments or unrelated edits, and tests that check behaviour. 2 = lean, 1 = some excess, 0 = bloated.

Answer with JSON only: {"correctness": n, "fit": n, "economy": n, "why": "one sentence"}

<task>
{TASK}
</task>
<diff>
{DIFF}
</diff>
