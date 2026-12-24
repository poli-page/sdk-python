#!/usr/bin/env bash
# scripts/check-contract-version.sh — the release's major.minor must be the
# pinned API contract's, and a release that removes a public symbol must be a
# breaking bump.
#
# Usage: scripts/check-contract-version.sh [X.Y.Z]   (or vX.Y.Z, or a PEP 440
#        prerelease such as 0.13.0rc1; the version of _version.py by default)
#
# The SDK shares its major.minor with the Poli Page API, so a release X.Y.z
# must pass the API contract X.Y. This reads the contract commit pinned in
# api-contract.pin (never its `vX.Y.Z` label), lists the contract
# repository's tags, and fails unless that commit carries a stable tag vX.Y.Z
# with the release's major.minor. Patch numbers are free.
#
# It then compares the public symbols of the checkout with those of the last
# release, the newest `vX.Y.Z` tag of `origin` below this version, which it
# fetches (scripts/public_symbols.py). A removed one needs a new major, or a
# new minor while on 0.x. It fails when a newer local tag below this version is
# not on `origin`.
#
# Run by scripts/release.sh and by the Publish workflow. API_CONTRACT_REMOTE
# overrides the contract repository (the tests point it at a local one).

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REMOTE="${API_CONTRACT_REMOTE:-https://github.com/poli-page/api-contract.git}"

fail() { echo "check-contract-version: $1" >&2; exit 1; }

[ "$#" -le 1 ] || fail "usage: $(basename "$0") [X.Y.Z]"
if [ "$#" -eq 1 ]; then
	requested="$1"
else
	requested="$(sed -n 's/^__version__ = "\([^"]*\)".*/\1/p' "$REPO_ROOT/src/poli_page/_version.py")"
fi
version="${requested#v}"
if ! [[ "$version" =~ ^(([0-9]+)\.([0-9]+)\.[0-9]+)([^0-9].*)?$ ]]; then
	fail "release version '$requested' is not X.Y.Z"
fi
release_numbers="${BASH_REMATCH[1]}"
release_major="${BASH_REMATCH[2]}"
release_minor="$release_major.${BASH_REMATCH[3]}"

# The first line of api-contract.pin: "<40-hex commit> vX.Y.Z", read by every workflow that runs the contract.
contract_sha="$(sed -n '1s/^\([0-9a-f]\{40\}\) v[0-9][0-9A-Za-z.-]*$/\1/p' "$REPO_ROOT/api-contract.pin" 2>/dev/null || true)"
[ -n "$contract_sha" ] || fail "api-contract.pin: the first line must be '<40-hex commit> vX.Y.Z'"

tags="$(git ls-remote --tags "$REMOTE")" || fail "cannot list the tags of $REMOTE"

# An annotated tag is listed twice: its own object, then `^{}` with the commit
# it points at. A lightweight tag is listed once, with its commit.
stable_tags="$(
	awk -v sha="$contract_sha" '$1 == sha { ref = $2; sub(/^refs\/tags\//, "", ref); sub(/\^\{\}$/, "", ref); print ref }' <<<"$tags" |
		grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sort -u -V || true
)"
short_sha="${contract_sha:0:8}"
if [ -z "$stable_tags" ]; then
	fail "release v$version needs the API contract v$release_minor.x, but the pinned contract commit $short_sha has no stable vX.Y.Z tag: pin a released contract"
fi

matching=""
while IFS= read -r tag; do
	if [[ "$tag" =~ ^v([0-9]+)\.([0-9]+)\. ]] && [ "${BASH_REMATCH[1]}.${BASH_REMATCH[2]}" = "$release_minor" ]; then
		matching="$tag"
		break
	fi
done <<<"$stable_tags"

if [ -z "$matching" ]; then
	pinned="$(tr '\n' ' ' <<<"$stable_tags" | sed 's/ $//')"
	# The newest of the commit's tags, which may carry two (an unchanged contract).
	[[ "$(tail -n 1 <<<"$stable_tags")" =~ ^v([0-9]+)\.([0-9]+)\. ]]
	fail "release v$version and the pinned API contract $pinned ($short_sha) differ in major.minor: pin the contract v$release_minor.x, or release v${BASH_REMATCH[1]}.${BASH_REMATCH[2]}.x"
fi
echo "API contract $matching ($short_sha) matches release v$version"

# The last release: the newest stable tag below this version. The release's own tag, which
# the Publish workflow runs on, is not below it.
sdk_tags="$(git -C "$REPO_ROOT" ls-remote --tags origin)" || fail "cannot list the tags of origin"
released="$(awk '{ sub(/^refs\/tags\//, "", $2); print $2 }' <<<"$sdk_tags" | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' || true)"
# scripts/release.sh tags locally: a release whose tag is not pushed yet counts too.
local_tags="$(git -C "$REPO_ROOT" tag --list 'v*')" || fail "cannot list the local tags"
local_released="$(grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' <<<"$local_tags" || true)"
last="$(printf '%s\n' "$released" "$local_released" "v$release_numbers" | sed '/^$/d' | sort -u -V |
	awk -v this="v$release_numbers" '$0 == this { print previous; exit } { previous = $0 }')"
if [ -z "$last" ]; then
	echo "no release before v$version: no public symbol to compare"
	exit 0
fi
grep -Fxq "$last" <<<"$released" || fail "origin lacks the tag of the last release: push $last first"

# Breaking, as `^` ranges read it: a new major, or a new minor while on 0.x.
[[ "$last" =~ ^v([0-9]+)\.([0-9]+)\. ]]
if [ "$release_major" != "${BASH_REMATCH[1]}" ] ||
	{ [ "$release_major" = 0 ] && [ "$release_minor" != "0.${BASH_REMATCH[2]}" ]; }; then
	echo "v$version is a breaking bump from $last: it may remove public symbols"
	exit 0
fi

# The interpreter release.sh picks: the project's .venv when present.
python="$REPO_ROOT/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3 || command -v python)" || fail "no python interpreter found"
git -C "$REPO_ROOT" fetch --quiet --no-tags origin "refs/tags/$last" || fail "cannot fetch $last from origin"
before="$("$python" "$REPO_ROOT/scripts/public_symbols.py" "$REPO_ROOT" FETCH_HEAD)" || fail "cannot list the public symbols of $last"
after="$("$python" "$REPO_ROOT/scripts/public_symbols.py" "$REPO_ROOT")" || fail "cannot list the public symbols of the checkout"
removed="$(grep -Fxv -f <(printf '%s\n' "$after") <<<"$before" || true)"
if [ -n "$removed" ]; then
	fail "release v$version removes public symbols of $last: release a new major (a new minor while on 0.x), or keep them
$removed"
fi
echo "every public symbol of $last is still there"
