#!/usr/bin/env bash
# Point the package at your own GitHub container registry path and re-validate.
#
#   ./set-owner.sh your-github-username
#   ./set-owner.sh your-org my-image-name
#
# After the first GitHub Actions build, make the package public in GitHub
# (Profile -> Packages -> <image> -> Settings -> Change visibility -> Public),
# otherwise Pi Desktop cannot pull it.
set -euo pipefail
cd "$(dirname "$0")"

OWNER="${1:-}"
IMAGE="${2:-zerofee-local-shop}"

if [ -z "$OWNER" ]; then
  echo "usage: ./set-owner.sh <github-user-or-org> [image-name]" >&2
  exit 2
fi

OWNER="$(echo "$OWNER" | tr '[:upper:]' '[:lower:]')"

python3 - "$OWNER" "$IMAGE" <<'PY'
import re, sys, pathlib
owner, image = sys.argv[1], sys.argv[2]
p = pathlib.Path("docker-compose.yml")
text = p.read_text()
text = re.sub(r"image: ghcr\.io/[^/]+/[^:\s]+:[^\s]+",
              f"image: ghcr.io/{owner}/{image}:1.0.1", text, count=1)
p.write_text(text)
print("image ->", re.search(r"image: (\S+)", text).group(1))

w = pathlib.Path(".github/workflows/docker-publish.yml")
wt = w.read_text()
wt = re.sub(r"IMAGE_NAME: .*", f"IMAGE_NAME: {image}", wt, count=1)
w.write_text(wt)
print("workflow IMAGE_NAME ->", image)
PY

echo
echo "Validating the package against SoloHost's validator…"
python3 scripts/validate_api.py .
