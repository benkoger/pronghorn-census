#!/bin/sh
set -eu

ESCAPED_API_URL=$(printf '%s' "${VITE_API_URL:-}" | sed 's/\\/\\\\/g; s/"/\\"/g')
printf 'window.__ENV__ = { VITE_API_URL: "%s" };\n' "$ESCAPED_API_URL" > /usr/share/nginx/html/config.js
