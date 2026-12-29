# Contributing to `poli-page`

Thanks for your interest. A few short rules:

## Working method

We use **TDD**: write a failing test first, then the minimum code to pass.

## Commit messages

[Conventional Commits](https://www.conventionalcommits.org/):
`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`.

## Local development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

pytest                     # unit and contract tests (see "API contract tests")
ruff check . && ruff format --check .   # lint + format
pyright                    # strict on src/, basic on tests/
mypy src/                  # secondary type-checker (not a CI gate; informational)
python -m build            # build wheel + sdist into dist/
```

The `dev` extra installs `pytest`, `pytest-asyncio`, `respx`, `ruff`,
`pyright`, `mypy`, and `build`. No other dev tooling is required.

### API contract tests

CI also runs `tests/test_contract.py` against the
[Poli Page API contract](https://github.com/poli-page/api-contract), pinned by
commit in `api-contract.pin`: every SDK case of `contract.json` runs
against a local mock server, with both the sync and the async client, and
every case must pass. `tests/test_examples.py` and
`tests/test_docs_examples.py`, which run the files of `examples/`, take their
answers from the same `contract.json`. Without `POLI_CONTRACT` these three
files fail. To run them, download that commit's `contract.json` and run
`POLI_CONTRACT=<path to contract.json> pytest`.

The same test downloads the mirror's census (`census/census.py`) from that
commit, so it needs the network, and runs it on `surface.map`: the public
methods, params and error codes of the SDK must be those of the contract,
nothing missing and nothing extra. Every other public member of the two clients
is listed with its reason in `clientMembers`. `surface.map` names the files and classes it
reads; `src/poli_page/error_codes.py` is the one file of the error codes. The
`tree-sitter` grammars it needs are in the `dev` extra.

## Snippets

A snippet of the README or of a docs page is a file under `examples/`. A docs
page imports it (`?raw`); the README holds a copy under an
`<!-- example: <file> -->` marker, so edit the file and copy it over.
`tests/test_docs_examples.py` type-checks every example, runs it against the
contract's answers (it needs `POLI_CONTRACT`, see above), and fails on an
inline or outdated snippet in the pages it lists.

## API reference site

The reference at https://docs.poli.page/reference/sdk/python/ is the
`reference/` section of the docs site in `docs/`, deployed by
`.github/workflows/docs.yml`. `scripts/extract-api/main.py` generates its
pages, which are gitignored. The methods, params and error codes are those of
the contract commit in `api-contract.pin`, mapped to the SDK by `surface.map`;
signatures, types and most descriptions come from the source. The build fails
on a contract method or param that the SDK lacks, on a method that no file of
`examples/` calls, and on a code without a docstring in
`src/poli_page/error_codes.py`. To preview locally:

```bash
cd docs
npm ci
npm run dev
```

The extractor downloads the pinned `contract.json`; `POLI_CONTRACT` names a
local file instead.

`tests/test_contract.py` also generates the pages and runs the mirror's docs
check (`check-consumer.py docs`) on them: every method has a page, an example
and a mention in the README, every code is on the errors page, and a pin that
moved since the last release tag is announced in the CHANGELOG, under
"Unreleased" or under the section of a version not tagged yet (so the release
commit passes). The check reads the release tags, so the test clones this
repository from GitHub when the checkout is shallow.

If your change touches the public API, eyeball the generated pages before
merging.

## Lockfile (`uv.lock`)

The repo ships a `uv.lock` for reproducible dev environments. CI does not
yet consume it (see `.github/workflows/ci.yml`), but contributors who want
the exact same dependency set can use [`uv`](https://docs.astral.sh/uv/):

```bash
uv sync --all-extras          # creates .venv from uv.lock
uv run pytest                 # runs tests against the locked set
```

Regenerate after editing `pyproject.toml` dependencies:

```bash
uv lock                       # rewrite uv.lock to match pyproject.toml
```

Commit the resulting `uv.lock` change in the same PR as the dependency edit.

## Integration tests

Integration tests hit the live API. They're gated on `POLI_PAGE_API_KEY`
and skipped when the env var is unset:

```bash
export POLI_PAGE_API_KEY=pp_sandbox_...
pytest tests/integration/ -m integration
```

The full set of integration tests round-trips every public method against
the `getting-started` project's `welcome` template, provisioned in every
organization's sandbox.

## Releasing

Version numbers follow the Poli Page API's major.minor: see
[RELEASING.md](RELEASING.md#versions).

Releases are **manual**. There is no CI workflow that auto-publishes — by
design. The only supported publishing path is `scripts/release.sh`.

1. Check the version in `src/poli_page/_version.py` (`__version__ = "X.Y.Z"`):
   `main` already carries the next one.
2. Move `[Unreleased]` to `[X.Y.Z] - YYYY-MM-DD` in `CHANGELOG.md`.
3. Open a pull request titled `chore(release): X.Y.Z` and merge it once CI is
   green.
4. From a clean, up-to-date main branch, run:
   ```bash
   ./scripts/release.sh             # full release to PyPI
   ./scripts/release.sh --dry-run   # everything except the actual publish
   ./scripts/release.sh --testpypi  # publish to TestPyPI instead
   ```
   The script runs pre-flight checks (clean tree, on main, tag doesn't
   exist, the pinned API contract has the version's major.minor, no public
   symbol of the last release is removed without a breaking bump), lint /
   typecheck / unit and contract tests, builds the wheel + sdist,
   inspects with `twine check`, prints contents + size, and asks you to
   confirm before publishing. On success, it creates a local `vX.Y.Z` tag.
5. Push the tag manually when you're ready: `git push origin vX.Y.Z`.

You must have a PyPI token in `~/.pypirc` (or be using `twine`'s OS-keychain
support). The script does not touch CI secrets — it's a local-machine
release.

### Stable vs. prerelease channels

PyPI natively supports prereleases — `pip install` ignores them unless
`--pre` is passed. Suffix scheme (PEP 440): `1.2.3rc1`, `2.0.0b0`,
`1.3.0a2`.

#### Cutting a prerelease

1. Bump `__version__` in `src/poli_page/_version.py` to e.g. `2.0.0rc1`.
2. Move `[Unreleased]` entries under `[2.0.0rc1] - YYYY-MM-DD` in
   `CHANGELOG.md`.
3. Merge that through a pull request, pull `main`, then run `./scripts/release.sh`. PyPI auto-detects the suffix
   and ships it to the prerelease channel; stable installs are
   unaffected.
4. Tag the commit locally and push: `git tag v2.0.0rc1 && git push origin v2.0.0rc1`.

Users opt in:

```bash
pip install --pre poli-page          # latest prerelease
pip install poli-page==2.0.0rc1      # specific prerelease
```

#### Promoting a prerelease to stable

When the prerelease is ready, cut a stable release at the same semver
minus the suffix:

1. Bump `__version__` to `2.0.0` (drop the suffix).
2. Move the prerelease entries in `CHANGELOG.md` under `[2.0.0] - YYYY-MM-DD`.
3. Run `./scripts/release.sh`.

Stable and prerelease channels must never point at the same version —
once a prerelease is promoted, the next prerelease starts a new pre-suffix
sequence (e.g. `2.1.0b0`).

## PyPI Trusted Publishing

The `workflow_dispatch`-gated `.github/workflows/publish.yml` provides a
signed-attestation path for releases that want PEP 740 attestations
attached automatically. The local `scripts/release.sh` remains the
primary, recommended path; the workflow is the optional augment.
