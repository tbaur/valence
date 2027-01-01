# Releasing

[release-please](https://github.com/googleapis/release-please) reads the pull request titles and updates the version, `CHANGELOG.md`, the Git tag, and the GitHub Release. Nothing is published to a package registry.

## How it works

1. You squash-merge a pull request with a **Conventional Commit title** into `main`. The title becomes the commit subject, and its prefix decides the next version:

   | Subject prefix | Example | Version |
   |---|---|---|
   | `fix:` | `fix: keep a room that answered in the group` | patch |
   | `perf:` | `perf: read the group once per tap` | patch |
   | `revert:` | `revert: read the group twice per tap` | patch |
   | `feat:` | `feat: show the last tap on the group page` | minor |
   | `feat!:` or `fix!:`, or a `BREAKING CHANGE:` footer | `feat!: require Python 3.14` | major |
   | `chore:`, `docs:`, `refactor:`, `style:`, `test:`, `ci:` | `docs: fix a typo` | no release |

2. release-please opens or updates a **Release PR** titled `chore(main): release X.Y.Z`. It sets the version in `.release-please-manifest.json`, `backend/pyproject.toml`, `backend/app/__init__.py`, `frontend/package.json`, and `frontend/package-lock.json`, and adds the new section to `CHANGELOG.md`. If you merge more changes before the release, they go into the same Release PR.
3. When you merge the Release PR, release-please creates the `vX.Y.Z` tag and the GitHub Release.

So to release, merge your changes, approve the checks on the Release PR, wait until they pass, and merge it. Don't edit the version or the changelog by hand.

To choose the version yourself, add this footer to the squash commit message in the merge dialog:

```
Release-As: 2.1.0
```

If one pull request has several changes for the release notes, add a Conventional Commit line for each extra one at the end of the squash commit message, with a blank line between them.

## Approve the Release PR's checks

`github-actions[bot]` opens the Release PR, and GitHub doesn't run the checks on a bot's pull request until someone with write access approves them. Click **Approve and run** on the Checks tab, or use the CLI:

```sh
sha=$(gh pr view <PR> --repo tbaur/valence --json headRefOid --jq .headRefOid)
gh api "repos/tbaur/valence/actions/runs?head_sha=$sha" --jq '.workflow_runs[] | select(.conclusion=="action_required" or .status=="action_required") | .id' |
  while read -r id; do gh api -X POST "repos/tbaur/valence/actions/runs/$id/approve"; done
```

Each workflow is held separately, so there are several runs to approve. Every update to the Release PR needs a new approval. You can't merge it until the checks pass.

GitHub explains this in [bot-created pull requests can run workflows](https://github.blog/changelog/2026-06-11-bot-created-pull-requests-can-run-workflows-if-approved/). You can't turn it off for a repository. A GitHub App or a personal access token would avoid it, but then there is another secret to look after.

## Repository settings

**Actions, General:** workflows can only read by default, and each one asks for more if it needs it. "Allow GitHub Actions to create and approve pull requests" is on, because release-please needs it to open the Release PR. Actions must be pinned to a commit, and only GitHub's own actions and release-please can run. To use another one, add it to the list first. Runs from outside contributors need an approval.

**Pull requests:** only squash merges are allowed. The title becomes the commit subject, and the body is empty. GitHub deletes the branch after the merge.

**Branch protection on `main`:** changes need a pull request, and the checks `Tests passed` and `Dependency review` must pass. CodeQL must have scanned the change and found no error, and no security problem of medium severity or higher. History stays linear, and nobody can force-push or delete the branch. This applies to administrators too. `Tests passed` waits for all the test jobs, so this setting stays the same when the list of Python versions changes.

**Release tags:** nobody can move or delete a `v*` tag, administrators included. Immutable releases are on, so a published release keeps its tag and its files. If a release is broken, publish a new one.
