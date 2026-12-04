# ArrHub: notes for Claude

## Releases

The owner wants Claude to cut new releases **when asked** ("make a release", "release it", "ship 1.2.0").
Do not release unprompted.

A release is triggered when a change to the `VERSION` file reaches `main` (or, by hand, when a `vX.Y.Z` tag
is pushed). `.github/workflows/release.yml` then runs the tests, builds and pushes
`ghcr.io/mousawm/arrhub:{X.Y.Z, X.Y, latest}` (amd64 + arm64), and only then tags the commit `vX.Y.Z` and
creates the GitHub release with generated notes. A version that is already tagged is skipped.
Running ArrHub instances check that release for updates.

Claude sessions cannot push tags or push to `main`, so the owner's merge of a release PR is the release approval.

Steps:

1. `git fetch origin main --tags`, then `git log --oneline <latest tag>..origin/main`.
   If nothing is new, say so and stop.
2. Choose the version from the latest tag, unless the owner names one:
   - patch (`1.0.3` → `1.0.4`): fixes and small tweaks, which is the default
   - minor (`1.0.x` → `1.1.0`): new user-facing features
   - major: breaking changes, and only when the owner asks for one
   - pre-release: add a suffix such as `1.1.0-beta.1`. These are marked as pre-release and do not move `latest`
3. On your working branch, started from the tip of `origin/main`, set `VERSION` to `X.Y.Z` (that change only),
   push the branch and open a PR titled `Release X.Y.Z` that lists the changes going out. Ask the owner to merge it.
4. After the merge, watch the "Release" workflow run (`gh api repos/mousawm/ArrHub/actions/runs?event=push&per_page=5`)
   until it finishes. Then confirm that the release exists (`gh api repos/mousawm/ArrHub/releases/tags/vX.Y.Z`).
5. Report the version, the changes it includes, and the release URL. If the workflow fails, report the failing
   job and do not retry silently.

Work that is still on an unmerged PR is not on `main` and so will not be in the release. Point this out.
