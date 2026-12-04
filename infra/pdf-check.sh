#!/bin/sh
# Lay out a made-up CV in an image as the worker does on the server, and fail if the app user
# has no usable font cache.
#
#   infra/pdf-check.sh <image>
#
# A build on the server stored the font directories' times to the second, while the cache made
# in the image had recorded them to the nanosecond, so fontconfig took the cache as stale. A
# local build keeps the nanoseconds and never showed it. The times are cut to the second here,
# as root, before the check runs as the app user, so every build is checked the way the server's
# behaves.
set -eu

image="${1:?usage: infra/pdf-check.sh <image>}"

if out=$(docker run --rm --user root --entrypoint sh \
  -e DJANGO_SECRET_KEY=pdf-check -e DATABASE_URL=postgres://none@localhost/none \
  "$image" -c '
    find /usr/share/fonts /usr/local/share/fonts -type d | while read -r dir; do
      touch -m -d "@$(stat -c %Y "$dir")" "$dir"
    done
    exec runuser -u app -- entrypoint manage check_cv_pdf' 2>&1); then
  status=0
else
  status=$?
fi

printf '%s\n' "$out" | grep -v 'Fontconfig error' || true
errors=$(printf '%s\n' "$out" | grep -c 'Fontconfig error' || true)

if [ "$status" -ne 0 ]; then
  exit "$status"
fi
if [ "$errors" -ne 0 ]; then
  echo "pdf-check: fontconfig printed $errors error(s): the app user has no usable font cache" >&2
  exit 1
fi
