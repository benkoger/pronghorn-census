# Feature Specification: Recommended Stop, Finish and Resume

Branch `recommended-stop` off `origin/indev`. Follows the active measurement module
([active-measurement-module.md](active-measurement-module.md)).

## 1. Overview

The stop rule recommends stopping; it no longer finishes the measurement. The reviewer
can finish at any time from the review strip, and once the rule is met the strip says the
target is reached. A completed estimate can be resumed with Continue Refining: review goes
on in the same order from where it stopped. The only automatic finish left is running out
of tiles, which the estimator needs.

Nothing new is stored. The step at which the rule was first met is recomputed from the
review log, and where the review stopped is the number of reviewed units when
`final_count` was written.

## 2. Goals

**User-facing.**
- The count in the review strip is green while the interval is at or below target, as
  before.
- Beside the interval and target, the strip always offers "Finish active measurement?"
  with a Yes button. Once the stop rule is met it reads, in green, "Target reached, finish
  active measurement?" and stays until Yes is clicked.
- Yes before the target is reached shows a warning that the estimate may be biased and
  its interval wider than the target at this stage, with Finish anyway and Keep reviewing.
- Finishing returns to the Abundance Estimation overview, which shows a Completed
  Estimate; the dashboard card reads Completed Estimate.
- A completed estimate with tiles left offers Continue Refining, which resumes the
  measurement and opens the review.

**Engineering.**
- `next_unit` finishes only when `_exhausted`; it closes the units at each check as now.
- `POST /active-measurements/<id>/finish` and `POST /active-measurements/<id>/resume`,
  under the same advisory lock as `next_unit`, which now re-reads the row after taking it.
- No column, no migration.

## 3. Core Concepts

- **Recommended stop.** `stop_recommended_at` (was `_target_met`) returns the step at which
  the rule was first met, or None. The estimate carries it, and the status is `target met`
  from then on. It is recomputed on every request from the current counts, so an edit to
  an earlier tile can move it or remove it.
- **Finish.** `finish_measurement`: replay the estimator, `_close_units`, then the existing
  `finish`. The route then puts a 24 hour expiry (`FINISHED_TTL`) on the cache keys, so a
  finished measurement leaves Valkey by itself; the estimate and a resume rebuild them from
  the rows after that, which takes seconds. Resuming lifts the expiry. A unit served but not yet reviewed is left
  pending; the estimate already ignores it.
- **Resume.** `resume_measurement`: clear `final_count`, `final_ci_lower` and
  `final_ci_upper` with an explicit `UPDATE ... SET ... = NULL` (`db._update` drops `None`
  fields, so it cannot clear them). The serving state rebuilds from the rows on the next
  `load`; the order depends only on the seed and the stored proposals, so serving continues
  exactly where it stopped, a pending unit first.
- **Estimate fields.** `stop_recommended_at` and `can_resume` (finished with tiles left).
- **Statuses.** `finished`, `exhausted` (shown as Completed estimate), `target met` (shown
  as Target reached; reviewing continues), `measuring`, and the waiting states as before.

**Invariants.**
- The estimate at any point is the replay of the reviewed units; finishing writes that value
  and resuming discards nothing but the written copy.
- The serving order is unchanged by finishing or resuming.

## 4. Edge Cases

| Scenario | Expected behaviour |
| :--- | :--- |
| Target met | Status `target met` with `stop_recommended_at`; `next-unit` keeps serving. |
| Finish before the target is met | Warning, then a second click finishes. |
| Finish with no reviewed tile | 409; the strip hides the prompt until a tile is reviewed. |
| Finish twice | 409: finished already. |
| Finish while a tile is on screen unsubmitted | It does not count; it is served first on resume. |
| Resume a measurement that is not finished | 409. |
| Resume when the tiles ran out | 409; `can_resume` is false and no button is shown. |
| An edit after finishing | The live estimate moves; `final_count` stays until finished again. |
| An edit removes the recommendation | Status returns to `measuring`. |
| Finish and next-unit at once | The lock serialises them; next-unit re-reads the row and returns 204. |

## 5. Acceptance Criteria

Verified 2026-12-02 on the local stack (long-lived dev database, not a fresh restore).

**Backend.**
- [x] Finish writes the count equal to the live estimate, closes the reviewed units, puts
      the expiry on the cache keys; `next-unit` and `upcoming-unit` answer 204.
- [x] Resume clears the final figures; the pending unit is served first, then the serving
      order continues; the estimate is unchanged by finish then resume.
- [x] The 409s: finish without a reviewed tile, finish twice, resume when not finished,
      resume after exhaustion.
- [x] `stop_recommended_at` from a synthetic log: met at 150 with the interval within
      target from 100; at 250 when it leaves the target at 150; never when outside.
- [x] Route docstrings in the Google and OpenAPI form, dual-identifier schemas.
- [x] 106 tests pass (`testing/`), run from the API image on the host network:
      `podman run --rm --network host --add-host prong_dev_valkey:127.0.0.1 -v ./airial_api:/app -w /app --entrypoint "" localhost/airial-core-infrastructure_pronghorn-api-dev:latest .venv/bin/python -m pytest testing -p no:cacheprovider -q`
- [ ] The same on a fresh `compose down -v && up -d` stack.
- [x] `ruff check --select E,F,W,I` clean apart from line length, which the files already
      exceed throughout.

**Frontend.**
- [x] `vue-tsc --build` passes in the webapp container.
- [ ] The strip prompt, the early-finish warning, the Completed Estimate overview and
      Continue Refining checked in a browser.

## 6. Open Questions

- Who may finish and resume: any annotator with access to the survey, or admins only?
  Both routes use `permission_required("access")`, like the rest of the measurement routes.
