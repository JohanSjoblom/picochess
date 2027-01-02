# Temporary shared-core corrections

`upstream-fixes.json` is the authoritative additional register for approved core
corrections that Android must retain while using Johan's official source.
Permanent Android integration remains in `stage_core.py` and the referenced
`packaging/` adapters; never copy a modified Mac checkout over the upstream tree.

The current register contains the previously shipped corrections for issues
700 (obsolete announced engine move after interruption), 701 (engine label
while ENGINE_READY is queued), 706 (node-menu range and UCI node-limit conversion),
and 707 (do not launch a watcher on the stale engine-turn position).
#706 and #707 restore the verified .213 behavior lost in Code220. It does not imply that
unrelated proposals or Randy's PR 709 are included.

For every selected upstream commit, staging applies each exact registered
operation only when its original form is present. If the replacement is already
present, it is retained without duplication and recorded as already included.
Unknown, ambiguous or structurally changed source stops the candidate build.
A closed issue or merged PR alone does not establish that the selected commit
contains the fix. An equivalent upstream rewrite requires source review and the
regression checks before retiring a local operation. Retain the issue reference
and acceptance history when retiring it; never silently drop it during refresh.

`UPSTREAM-FIXES.json` in each newly staged core payload records the selected
commit, exact register SHA-256, operation status and input/output file hashes.
The candidate becomes usable only after its platform regression and actual
artwork acceptance checks pass. The ordinary APK command delegates to `Johan-Update prüfen und bauen.command
--build-latest`. This fetches official master and builds in the existing isolated
candidate even when the PIN is already current. Its guarded call back to the
ordinary builder avoids recursion. Check-only modes remain non-promoting.
Source-first staging, exact source audit and actual device acceptance still apply;
a successful fetch or candidate build is not permission to publish a release.

Run `venv/bin/python -m unittest discover -s Tests -p test_upstream_fixes.py`.
The tests cover required application, already-contained fixes, partial upstream
integration, ambiguous/unrecognized source and unrelated files. These machinery
tests complement the behavioral tests for each individual correction.
