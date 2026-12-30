#!/usr/bin/env bash
set -Eeuo pipefail

ASN_JSON="asn.json"
OPTIONAL_JSON="optional-lists.json"
RETIRED_JSON="retired-lists.json"
ASN_LIST_DIR="asn_list"
INDIVIDUAL_DIR="individual_blocklists"
CATEGORY_DIR="lists"
OUTPUT_FILE="vpn-blocklist.txt"
SOURCE_REPO="ipverse/as-ip-blocks"
SOURCE_BRANCH="master"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="$(command -v python3 || command -v python)"
# Fail the build instead of shipping a silently smaller or outdated list.
MAX_MISSING_ASNS="${MAX_MISSING_ASNS:-2}"
MAX_SHRINK_PERCENT="${MAX_SHRINK_PERCENT:-20}"
MAX_SOURCE_AGE_DAYS="${MAX_SOURCE_AGE_DAYS:-7}"

slug() {
  echo "$1" | tr '[:upper:]' '[:lower:]' | sed -e 's/[^a-z0-9]/-/g' -e 's/-\+/-/g' -e 's/^-//' -e 's/-$//'
}

# Look up the newest data commit, check its date, then download from exactly that
# commit. An unversioned jsDelivr URL must not be used here: the source repository has
# a tag named "latest", which jsDelivr treats as a fixed version and never refreshes.
api_args=(--silent --show-error --fail --location --retry 3 --connect-timeout 5 --max-time 30)
if [ -n "${GITHUB_TOKEN:-}" ]; then
  api_args+=(--header "Authorization: Bearer $GITHUB_TOKEN")
fi
if ! source_info=$(curl "${api_args[@]}" "https://api.github.com/repos/${SOURCE_REPO}/commits?sha=${SOURCE_BRANCH}&path=as&per_page=1" |
  jq -er '.[0] | [.sha, .commit.committer.date, ((now - (.commit.committer.date | fromdateiso8601)) / 86400 | floor)] | @tsv'); then
  echo "Error: could not find out how old the source data is. Refusing to publish." >&2
  exit 1
fi
IFS=$'\t' read -r source_sha source_date source_age_days <<< "$source_info"
if [ "$source_age_days" -gt "$MAX_SOURCE_AGE_DAYS" ]; then
  echo "Error: source data is $source_age_days days old, last updated $source_date (limit $MAX_SOURCE_AGE_DAYS days). Refusing to publish." >&2
  exit 1
fi
echo "Using source data from $source_date ($source_sha)"

previous_count=0
if [ -s "$OUTPUT_FILE" ]; then
  previous_count=$(grep -c . "$OUTPUT_FILE" || true)
fi

# Start without earlier downloads, so a failed one counts as missing instead of stale.
rm -rf "$ASN_LIST_DIR" "$INDIVIDUAL_DIR"
mkdir -p "$ASN_LIST_DIR" "$INDIVIDUAL_DIR" "$CATEGORY_DIR"
: > "$OUTPUT_FILE"

# Optional lists live next to the category lists but are built by build-optional-lists.py,
# which needs the previous version when a source is down.
optional_names=" "
if [ -f "$OPTIONAL_JSON" ]; then
  optional_names=" $(jq -r '[.[].name] | join(" ")' "$OPTIONAL_JSON") "
fi
for file in "$CATEGORY_DIR"/*.txt; do
  name=$(basename "$file" .txt)
  name=${name%-ipv[46]}
  if [[ "$optional_names" != *" $name "* ]]; then
    rm -f "$file"
  fi
done

mapfile -t asn_rows < <(jq -r '.[] | [.asn, .name, (.category // "uncategorized"), (.description // "")] | @tsv' "$ASN_JSON")

curl_config=$(mktemp)
for row in "${asn_rows[@]}"; do
  IFS=$'\t' read -r asn name category _desc <<< "$row"
  echo "url = \"https://raw.githubusercontent.com/${SOURCE_REPO}/${source_sha}/as/${asn}/aggregated.json\"" >> "$curl_config"
  echo "output = \"$ASN_LIST_DIR/${asn}.json\"" >> "$curl_config"
done

curl --parallel --parallel-immediate --parallel-max 16 --silent --fail --location --retry 3 --connect-timeout 5 --max-time 15 --config "$curl_config" || true
rm -f "$curl_config"

missing=0
declare -A category_files=()
for row in "${asn_rows[@]}"; do
  IFS=$'\t' read -r asn name category _desc <<< "$row"
  target_file="$ASN_LIST_DIR/${asn}.json"

  if [ ! -s "$target_file" ]; then
    echo "Warning: Missing or empty data for AS$asn ($name)" >&2
    missing=$((missing + 1))
    continue
  fi

  indiv_file="$INDIVIDUAL_DIR/$(slug "$name").txt"
  safe_category=$(slug "$category")
  category_file="$CATEGORY_DIR/${safe_category:-uncategorized}.txt"

  # Validation happens in scan-overlaps.py, which uses Python's ipaddress module.
  prefixes=$(jq -r '.prefixes.ipv4[]?, .prefixes.ipv6[]?' "$target_file" 2> /dev/null | awk 'NF && !seen[$0]++' || true)

  if [ -n "$prefixes" ]; then
    echo "$prefixes" >> "$indiv_file"
    echo "$prefixes" >> "$category_file"
    echo "$prefixes" >> "$OUTPUT_FILE"
    category_files["$category_file"]=1
  fi
done

if [ "$missing" -gt "$MAX_MISSING_ASNS" ]; then
  echo "Error: $missing ASNs had no data (limit $MAX_MISSING_ASNS). Refusing to publish." >&2
  exit 1
fi

# Retired providers keep an empty list, so their published URLs do not start to fail.
if [ -f "$RETIRED_JSON" ]; then
  while IFS= read -r name; do
    touch "$INDIVIDUAL_DIR/$(slug "$name").txt"
  done < <(jq -r '.[].name' "$RETIRED_JSON")
fi

"$PYTHON_BIN" "${SCRIPT_DIR}/scan-overlaps.py" --merge --split "$INDIVIDUAL_DIR"/*.txt "${!category_files[@]}" "$OUTPUT_FILE"

new_count=$(grep -c . "$OUTPUT_FILE" || true)
if [ "$previous_count" -gt 0 ] && [ $((new_count * 100)) -lt $((previous_count * (100 - MAX_SHRINK_PERCENT))) ]; then
  echo "Error: blocklist shrank from $previous_count to $new_count prefixes (more than ${MAX_SHRINK_PERCENT}%). Refusing to publish." >&2
  exit 1
fi

echo "Blocklist successfully built into $OUTPUT_FILE"
