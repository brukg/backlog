#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BINARY_PATH="${BINARY_PATH:-${REPO_ROOT}/backlog}"
OUT_DIR="${OUT_DIR:-${REPO_ROOT}/dist}"

if [[ ! -x "${BINARY_PATH}" ]]; then
  echo "Building release binary at ${BINARY_PATH}..."
  (cd "${REPO_ROOT}" && blood build --release --opt 3 --lto thin -o "${BINARY_PATH}")
fi

VERSION="${1:-$("${BINARY_PATH}" --version | tr -d '[:space:]')}"
COMPLETIONS_DIR="$(mktemp -d)"
trap 'rm -rf "${COMPLETIONS_DIR}"' EXIT

mkdir -p "${OUT_DIR}"
"${BINARY_PATH}" completion bash > "${COMPLETIONS_DIR}/backlog.bash"
"${BINARY_PATH}" completion zsh > "${COMPLETIONS_DIR}/_backlog"
"${BINARY_PATH}" completion fish > "${COMPLETIONS_DIR}/backlog.fish"

export VERSION BINARY_PATH COMPLETIONS_DIR
RENDERED_CONFIG="${COMPLETIONS_DIR}/nfpm.yaml"
sed \
  -e "s|\${VERSION}|${VERSION}|g" \
  -e "s|\${BINARY_PATH}|${BINARY_PATH}|g" \
  -e "s|\${COMPLETIONS_DIR}|${COMPLETIONS_DIR}|g" \
  "${REPO_ROOT}/packaging/nfpm.yaml" > "${RENDERED_CONFIG}"

for pkg in deb rpm archlinux apk; do
  echo "Building ${pkg} package for backlog ${VERSION}..."
  nfpm package \
    --config "${RENDERED_CONFIG}" \
    --packager "${pkg}" \
    --target "${OUT_DIR}"
done

(
  cd "${OUT_DIR}"
  sha256sum \
    "backlog_${VERSION}_amd64.deb" \
    "backlog-${VERSION}-1.x86_64.rpm" \
    "backlog-${VERSION}-1-x86_64.pkg.tar.zst" \
    "backlog_${VERSION}_x86_64.apk" \
    > SHA256SUMS.txt
)

echo "Built packages in ${OUT_DIR}:"
ls -lh "${OUT_DIR}"
