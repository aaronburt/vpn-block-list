"""Build the opt-in lists named in optional-lists.json (Tor, iCloud Private Relay).

They are published in lists/ but are never part of vpn-blocklist.txt. If a source is
down or its data looks wrong, the previously published list stays in place and the
script exits non-zero, so the problem is visible without holding back the main list.
"""

import csv
import io
import ipaddress
import json
import os
import sys
import urllib.request

from validate_outputs import SPECIAL_RANGES, collapse

CONFIG = "optional-lists.json"
LIST_DIR = "lists"
# A sudden drop below this share of the previous list means the source is broken.
MIN_KEEP_PERCENT = 50

TOR_EXITS_URL = "https://check.torproject.org/torbulkexitlist"
# The bulk exit list is IPv4 only. Exits that allow IPv6 traffic come from Onionoo.
TOR_RELAYS_URL = (
    "https://onionoo.torproject.org/details"
    "?flag=Exit&running=true&fields=or_addresses,exit_policy_v6_summary"
)
ICLOUD_URL = "https://mask-api.icloud.com/egress-ip-ranges.csv"


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "vpn-block-list"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read().decode("utf-8")
        except OSError:
            if attempt == 2:
                raise


def tor():
    nets = [ipaddress.ip_network(line) for line in fetch(TOR_EXITS_URL).split()]
    for relay in json.loads(fetch(TOR_RELAYS_URL))["relays"]:
        if "exit_policy_v6_summary" not in relay:
            continue
        for address in relay["or_addresses"]:
            if address.startswith("["):
                nets.append(ipaddress.ip_network(address[1 : address.index("]")]))
    return nets


def icloud_private_relay():
    rows = csv.reader(io.StringIO(fetch(ICLOUD_URL)))
    return [ipaddress.ip_network(row[0]) for row in rows if row]


SOURCES = {"tor": tor, "icloud-private-relay": icloud_private_relay}


def list_path(name, suffix=""):
    return os.path.join(LIST_DIR, f"{name}{suffix}.txt")


def count_lines(path):
    if not os.path.exists(path):
        return 0
    with open(path) as f:
        return sum(1 for line in f if line.strip())


def build(name, min_prefixes):
    nets = collapse(SOURCES[name]())
    if len(nets) < min_prefixes:
        raise ValueError(f"only {len(nets)} prefixes, expected at least {min_prefixes}")
    previous = count_lines(list_path(name))
    if len(nets) * 100 < previous * MIN_KEEP_PERCENT:
        raise ValueError(f"shrank from {previous} to {len(nets)} prefixes")
    for net in nets:
        if any(net.version == s.version and net.overlaps(s) for s in SPECIAL_RANGES):
            raise ValueError(f"{net} overlaps a reserved or private range")
    for suffix, version in (("", None), ("-ipv4", 4), ("-ipv6", 6)):
        with open(list_path(name, suffix), "w") as f:
            f.writelines(f"{n}\n" for n in nets if version in (None, n.version))
    print(f"{list_path(name)}: {len(nets)} prefixes")


def main():
    with open(CONFIG) as f:
        optional = json.load(f)
    os.makedirs(LIST_DIR, exist_ok=True)
    failed = False
    for entry in optional:
        try:
            build(entry["name"], entry["min_prefixes"])
        except (OSError, ValueError, KeyError) as e:
            print(f"Error: {entry['name']} was not updated: {e}", file=sys.stderr)
            failed = True
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
