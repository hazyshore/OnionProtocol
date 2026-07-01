#!/usr/bin/env bash
set -euo pipefail

image="volador/rapidocr:slim"
out="rapidocr-slim.tar"

echo "Pulling ${image} ..."
docker pull "${image}"

echo "Saving ${image} to ${out} ..."
docker save -o "${out}" "${image}"

echo "SHA256:"
sha256sum "${out}" || shasum -a 256 "${out}"

echo
echo "Done. Upload ${out} to Feiniu NAS, then run:"
echo "docker load -i /path/to/${out}"
