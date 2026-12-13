#!/bin/sh
# Release generation embeds the two archive identities and the reviewed CPython locks.
set -eu
umask 077
unset CEREBRO_BOOTSTRAP_ARCHIVE
python=python3
if ! command -v openssl >/dev/null || ! python3 -I -B -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    [ "$(uname -s)" = Linux ] || { echo 'Cerebro requires Linux.' >&2; exit 1; }
    case "$(uname -m)" in
        # @RUNTIME_CASES@
        *) echo 'Cerebro requires 64-bit Linux x86_64 or ARM64.' >&2; exit 1 ;;
    esac
    offline=
    expect_directory=no
    use_offline=no
    for arg do
        if [ "$expect_directory" = yes ]; then
            offline=$arg
            expect_directory=no
        else
            case "$arg" in
                --offline) use_offline=yes; expect_directory=yes ;;
                --offline=*) use_offline=yes; offline=${arg#--offline=} ;;
            esac
        fi
    done
    [ "$expect_directory" = no ] || { echo '--offline requires a release directory.' >&2; exit 1; }

    stage=$(mktemp -d "${TMPDIR:-/tmp}/cerebro-bootstrap.XXXXXXXX")
    trap 'rm -rf -- "$stage"' EXIT
    trap 'exit 1' HUP INT TERM
    if [ "$use_offline" = yes ]; then
        [ -n "$offline" ] || { echo '--offline requires a release directory.' >&2; exit 1; }
        [ -f "$offline/$asset" ] && [ ! -L "$offline/$asset" ] || {
            echo "Missing or unsafe offline runtime source: $offline/$asset" >&2; exit 1;
        }
        cp -- "$offline/$asset" "$stage/$asset"
    else
        curl -q -fsSL --proto '=https' --proto-redir '=https' --connect-timeout 15 --max-time 600 \
            --max-filesize 8589934592 --output "$stage/$asset" "@RELEASE_URL@/$asset"
    fi
    # Verify both inputs before executing even the bootstrap interpreter.
    (
        cd -- "$stage"
        printf '%s  %s\n' "$asset_sha" "$asset" | sha256sum --check --strict --quiet
        tar -xOzf "$asset" -- "cerebro-linux-$arch/runtime/$runtime" > runtime.tar.gz
        printf '%s  runtime.tar.gz\n' "$runtime_sha" | sha256sum --check --strict --quiet
        tar -xzf runtime.tar.gz --no-same-owner --no-same-permissions
    )
    python="$stage/python/bin/python3.12"
    CEREBRO_BOOTSTRAP_ARCHIVE="$stage/$asset"
    export CEREBRO_BOOTSTRAP_ARCHIVE
fi
