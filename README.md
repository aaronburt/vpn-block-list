# VPN Blocklist

A dynamically generated IP blocklist of the networks (ASNs) behind common consumer VPNs, proxies, and commercial data centers, for self-hosters who want to block that traffic on their own endpoints.

> [!NOTE]
> The list currently includes general-purpose hosting providers (for example OVH, DigitalOcean, Hetzner, Vultr and Linode) alongside VPN providers. Blocking them can also block legitimate traffic such as federation partners, webhooks, uptime monitors, or your own VPS. Use the [category lists](#category-lists) or the individual provider lists if you only want specific networks.

## Usage

**Command builder:** [aaronburt.github.io/vpn-block-list](https://aaronburt.github.io/vpn-block-list/) lets you pick categories and generates a ready-to-paste CrowdSec command or cron entry with checksum verification, plus the matching list URLs. It also shows when the lists last changed.

The blocklist is rebuilt daily via GitHub Actions from public ASN prefix data ([ipverse/as-ip-blocks](https://github.com/ipverse/as-ip-blocks)). If that data is more than 7 days old the build fails instead of publishing it. Each file is plain text with one IPv4 or IPv6 CIDR per line:

- **Combined List**: [https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/vpn-blocklist.txt](https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/vpn-blocklist.txt)
- **Individual Provider Lists**: Browse available files in the [`/individual_blocklists`](https://github.com/aaronburt/vpn-block-list/tree/main/individual_blocklists) directory and use them via `https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/individual_blocklists/<filename>.txt`.

### IPv4 and IPv6 lists

Every list (combined, category and individual provider) also has IPv4-only and IPv6-only versions next to it, named with an `-ipv4` or `-ipv6` suffix. For example `vpn-blocklist-ipv4.txt`, `lists/vpn-ipv6.txt` or `individual_blocklists/ovh-sas-ipv4.txt`. Use these for tools that need one address family per set, such as ipset, nftables sets and pfSense/OPNsense aliases. Both files always exist, even if one is empty.

### Category lists

Every ASN in `asn.json` has a `category`, and each category is published as its own list. The combined `vpn-blocklist.txt` and the CrowdSec defaults still contain every category, so existing setups are unchanged.

| Category | What it contains | List |
|---|---|---|
| `vpn` | Networks operated by VPN providers themselves (Mullvad, Proton, Surfshark, NordVPN, ExpressVPN, IPVanish) | [`lists/vpn.txt`](https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/lists/vpn.txt) |
| `vpn-infrastructure` | Hosting networks that VPN and proxy brands lease heavily (M247, Datacamp, Clouvider, Zenlayer and similar) | [`lists/vpn-infrastructure.txt`](https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/lists/vpn-infrastructure.txt) |
| `hosting` | General-purpose cloud and VPS providers (OVH, DigitalOcean, Hetzner, Vultr, Linode and similar) | [`lists/hosting.txt`](https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/lists/hosting.txt) |

`vpn` plus `vpn-infrastructure` is the lowest-risk starting point for most self-hosters. Add `hosting` only if you don't expect legitimate traffic from cloud servers.

### Optional lists

These are **not** part of `vpn-blocklist.txt`, the CrowdSec defaults or any category. You only get them if you ask for them:

| List | What it contains | URL |
|---|---|---|
| `tor` | Tor exit nodes, from the [Tor Project](https://check.torproject.org/torbulkexitlist) | [`lists/tor.txt`](https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/lists/tor.txt) |
| `icloud-private-relay` | Apple's [iCloud Private Relay](https://support.apple.com/en-us/102602) addresses. Blocks ordinary Safari users who have iCloud+ | [`lists/icloud-private-relay.txt`](https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/lists/icloud-private-relay.txt) |

They have `-ipv4` and `-ipv6` versions too, and their names work in `CATEGORIES` for the [CrowdSec import runner](#crowdsec-integration), for example `CATEGORIES="vpn tor"`. The Tor list changes all day, so a daily copy always misses some exits.

### nftables, ipset and nginx files

The combined list, every category and every optional list are also published ready to load:

| Program | URL | Names inside the file |
|---|---|---|
| nftables | `https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/formats/nftables/<list>.nft` | Sets `<list>_ipv4` and `<list>_ipv6` in table `inet vpn_blocklist`, with `_` for `-` |
| ipset | `https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/formats/ipset/<list>.ipset` | Sets `<list>-ipv4` and `<list>-ipv6` |
| nginx | `https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/formats/nginx/<list>.conf` | Variable `$vpn_blocklist_<list>`, with `_` for `-`. The combined list is `$vpn_blocklist` |

`<list>` is `vpn-blocklist` (combined), `vpn`, `vpn-infrastructure`, `hosting`, `tor` or `icloud-private-relay`. The files only define the addresses. Nothing is blocked until you add a rule, so make sure you can still reach your server another way before you do. The examples use the `vpn` list.

#### nftables

Load the file first, and again whenever you want to update it. Loading replaces the old addresses in one step and leaves your rules alone:

```bash
curl -fsSL "https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/formats/nftables/vpn.nft" -o /etc/nftables-vpn.nft && nft -f /etc/nftables-vpn.nft
```

Then add a chain that uses the sets. `prerouting` also covers ports published by Docker, and `ct state new` leaves connections that your server opens itself alone:

```
table inet vpn_blocklist {
	chain prerouting {
		type filter hook prerouting priority mangle; policy accept;
		ct state new ip saddr @vpn_ipv4 drop
		ct state new ip6 saddr @vpn_ipv6 drop
	}
}
```

#### ipset

The same command loads and updates the sets, while iptables keeps using them:

```bash
curl -fsSL "https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/formats/ipset/vpn.ipset" -o /tmp/vpn.ipset && ipset restore < /tmp/vpn.ipset
iptables -I INPUT -m conntrack --ctstate NEW -m set --match-set vpn-ipv4 src -j DROP
ip6tables -I INPUT -m conntrack --ctstate NEW -m set --match-set vpn-ipv6 src -j DROP
```

For ports published by Docker, add the same rules to the `DOCKER-USER` chain.

#### nginx

Save the file, include it in the `http` block, and check the variable in the servers you want to protect. Run `nginx -s reload` after each update:

```nginx
http {
    include /etc/nginx/vpn-blocklist/vpn.conf;

    server {
        if ($vpn_blocklist_vpn) {
            return 403;
        }
    }
}
```

nginx compares the address that connects to it. Behind another proxy, set up [`real_ip_header`](https://nginx.org/en/docs/http/ngx_http_realip_module.html) first.

### Traefik

Traefik has no built-in IP deny-list middleware, and `IPAllowList` does the opposite (it only lets the listed ranges through), so do not load this list into it. To block these ranges in front of Traefik, use the [CrowdSec integration](#crowdsec-integration) with the CrowdSec Traefik bouncer, or a deny-IP plugin from the [Traefik plugin catalog](https://plugins.traefik.io/).

## Managing ASNs (Once Forked)

To add or remove monitored providers:
1. Edit `asn.json`
2. Add the provider's `asn` (number), `name`, `category` (`vpn`, `vpn-infrastructure` or `hosting`), and optional `description`. Entries without a category go into `lists/uncategorized.txt` and the combined list.
3. Commit and push. The GitHub Action will automatically rebuild the lists.

The file name of a provider's list comes from its `name`, so renaming an entry changes its URL. If a provider no longer has a network of its own, move its name to `retired-lists.json`: its URL then keeps working and returns an empty list.

## CrowdSec Integration

If you use CrowdSec, you can import the pre-formatted decisions CSV directly or run the provided import runner:

- **Direct CSV Import**: Download [`crowdsec/decisions.csv`](https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/crowdsec/decisions.csv) and run `docker exec -i crowdsec cscli decisions import --input - --format csv < decisions.csv`
- **Import Runner**: Run on your Docker host:

```bash
curl -sSL "https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/crowdsec/docker_crowdsec_ban_import.sh" | bash
```

*Note: The script assumes your CrowdSec container is named `crowdsec`. Set `CROWDSEC_CONTAINER` to override it.*

By default the runner imports every category. To import only some, set `CATEGORIES` to a space-separated list:

```bash
curl -sSL "https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/crowdsec/docker_crowdsec_ban_import.sh" | CATEGORIES="vpn vpn-infrastructure" bash
```

To import only one address family, set `FAMILY=ipv4` or `FAMILY=ipv6`. It works on its own or together with `CATEGORIES`.

The script is the same whichever categories or family you choose, so the checksum below still applies. In the cron entry, use `CATEGORIES="vpn vpn-infrastructure" bash /tmp/cs_import.sh` instead of `bash /tmp/cs_import.sh`.

### Automation (Cron)

To keep your CrowdSec blocklist automatically synchronized, you can add a daily cronjob. Open your root crontab (`sudo crontab -e`) and add the following entry to run the sync at 3:00 AM every day:

```bash
0 3 * * * curl -sSL "https://cdn.jsdelivr.net/gh/aaronburt/vpn-block-list@main/crowdsec/docker_crowdsec_ban_import.sh" -o /tmp/cs_import.sh && echo "7c801251a2ca94413ccfa8080abb352ff6975ccdecd2287f14e9777e5bb8b4cc  /tmp/cs_import.sh" | sha256sum -c - >/dev/null 2>&1 && bash /tmp/cs_import.sh >/dev/null 2>&1 && echo "$(date): SUCCESS" >> ~/cs_import.log || echo "$(date): FAILED" >> ~/cs_import.log; rm -f /tmp/cs_import.sh
```

> [!WARNING]
> The above cronjob includes a SHA256 checksum to ensure the script's integrity before running. If `docker_crowdsec_ban_import.sh` changes, its hash will change and the cronjob will abort safely (it logs `FAILED` to `~/cs_import.log`). Check that log, then recalculate the hash (`curl -sSL <url> | sha256sum`) after reviewing the new script, and update your crontab.
