# ArrHub: notes for Claude

## Releases

The owner wants Claude to cut new releases **when asked** ("make a release", "release it", "ship 1.2.0").
Do not release unprompted.

A release is triggered by pushing a `vX.Y.Z` tag. `.github/workflows/release.yml` runs the tests,
builds and pushes `ghcr.io/mousawm/arrhub:{X.Y.Z, X.Y, latest}` (amd64 + arm64), and then creates
the GitHub release with generated notes. Running ArrHub instances check that release for updates.

Steps:

1. `git fetch origin main --tags`, then `git log --oneline <latest tag>..origin/main`.
   If nothing is new, say so and stop.
2. Choose the version from the latest tag, unless the owner names one:
   - patch (`1.0.3` → `1.0.4`): fixes and small tweaks, which is the default
   - minor (`1.0.x` → `1.1.0`): new user-facing features
   - major: breaking changes, and only when the owner asks for one
   - pre-release: add a suffix such as `1.1.0-beta.1`. These are marked as pre-release and do not move `latest`
3. Tag the tip of `main`, never a feature branch, through the API:
   `gh api repos/mousawm/ArrHub/git/refs -f ref=refs/tags/vX.Y.Z -f sha=<origin/main sha>`
4. Watch the "Release" workflow run (`gh api repos/mousawm/ArrHub/actions/runs?event=push&per_page=5`)
   until it finishes. Then confirm that the release exists (`gh api repos/mousawm/ArrHub/releases/tags/vX.Y.Z`).
5. Report the version, the changes it includes, and the release URL. If the workflow fails, report the failing
   job and do not retag silently.

Work that is still on an unmerged PR is not on `main` and so will not be in the release. Point this out.
