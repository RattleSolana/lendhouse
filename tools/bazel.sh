#!/bin/bash
# Bazel of tools/setup.sh, for this repository. For example:
#
#   tools/bazel.sh build //kernel                                  proves the kernel
#   tools/bazel.sh run //kernel:kernel.dev -- --only ledger-repay  a quick trial of some functions
root=${LENDHOUSE_TOOLCHAINS:-$HOME/.cache/lendhouse}
cd "$(dirname "$0")/.."
exec "$root/bazel" --output_user_root="${BAZEL_ROOT:-$root/bazel-root}" "$@"
