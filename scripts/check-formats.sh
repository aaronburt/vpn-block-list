#!/usr/bin/env bash
# Load every file in formats/ with the program it is made for. Needs root, nftables,
# ipset, nginx and unshare. Runs in its own network namespace, so the firewall of the
# machine it runs on is not touched.
set -Eeuo pipefail

if [ "${1:-}" != "--inside" ]; then
  exec unshare --net "$0" --inside
fi

for file in formats/nftables/*.nft; do
  # Twice, because users reload the file over the previous version.
  nft -f "$file"
  nft -f "$file"
  echo "ok $file"
done

for file in formats/ipset/*.ipset; do
  ipset restore < "$file"
  ipset restore < "$file"
  echo "ok $file"
done

conf=$(mktemp)
trap 'rm -f "$conf"' EXIT
{
  echo "events {}"
  echo "http {"
  for file in formats/nginx/*.conf; do
    echo "  include $PWD/$file;"
  done
  echo "}"
} > "$conf"
nginx -t -q -c "$conf"
echo "ok formats/nginx/*.conf"
