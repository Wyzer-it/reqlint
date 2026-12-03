# Releasing

Releases are cut by pushing a version tag. The `Release` workflow then runs the tests, builds the
package, publishes it to PyPI and creates the GitHub release.

## One-off setup (repository owner)

1. **PyPI trusted publisher.** On PyPI, open the `wyzer-reqlint` project, then *Publishing*, and add a
   GitHub trusted publisher with:
   - Owner: `Wyzer-it`
   - Repository: `reqlint`
   - Workflow: `release.yml`
   - Environment: `pypi`
2. **GitHub environment.** In the repo settings create an environment called `pypi`. Optionally add
   yourself as a required reviewer so each publish needs an approval click.

No API token is stored anywhere.

## Cutting a release

1. Set the same version in `pyproject.toml` and `reqlint.py` (`__version__`), merge to `main`.
2. Add release notes at `.github/release-notes/vX.Y.Z.md`. The first line is the title (`# ...`), the
   rest is the body. Without a file, GitHub generates notes from merged PRs.
3. Tag and push:

   ```bash
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```

The workflow refuses to publish if the tag, `pyproject.toml` and `reqlint.__version__` disagree, or if
the tests fail. The GitHub release is created only after PyPI accepted the upload.

PyPI never accepts the same version twice. If a publish fails after PyPI took the files, bump the
version and tag again.
