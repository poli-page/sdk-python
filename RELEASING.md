# Releasing

## Versions

`poli-page` shares its major.minor with the Poli Page API: SDK `0.19.x` talks
to API `0.19`, passes the [API contract](https://github.com/poli-page/api-contract)
`v0.19.0`, and is released once the API runs that version. Patch numbers are
free: a fix to the SDK alone is a patch, whatever the API's patch. A change of
the API contract, a new SDK feature and a raise of the minimum Python version
are each a minor. The SDK may skip minors when it has nothing to ship for one.
Both `scripts/release.sh` and the Publish workflow refuse a version whose
major.minor differs from the contract version pinned in
`api-contract.pin` (`scripts/check-contract-version.sh`).

`main` carries the next version in `src/poli_page/_version.py`, so an install
from one of its commits reports it. The first change with a CHANGELOG entry after
a release bumps it.

The same script refuses a release that removes a public symbol of the last one
without a breaking bump: a new major, or a new minor while on 0.x. It compares
the checkout with the newest `vX.Y.Z` tag of `origin` below the release
(`scripts/public_symbols.py` lists the symbols of each). It also refuses to run
while the tag of a release is only local: push it first.

## Steps

The release steps, from the version check to the upload, are in
[CONTRIBUTING.md](CONTRIBUTING.md#releasing).
