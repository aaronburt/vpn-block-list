"""Write nftables, ipset and nginx versions of the combined, category and optional lists."""

import glob
import os
import shutil

from validate_outputs import FORMATS, is_split_file

COMBINED = "vpn-blocklist"
# Upper limit only, not memory use. It has to stay the same between versions of a file,
# because ipset refuses to replace a set that was created with other options.
IPSET_MAXELEM = 1048576


def read_prefixes(path):
    with open(path) as f:
        return [line.strip() for line in f if line.strip()]


def by_family(prefixes):
    return {
        "ipv4": [p for p in prefixes if ":" not in p],
        "ipv6": [p for p in prefixes if ":" in p],
    }


def nftables(name, prefixes):
    sets = {
        f"{name.replace('-', '_')}_{family}": (family, nets)
        for family, nets in by_family(prefixes).items()
    }
    out = ["table inet vpn_blocklist {"]
    for set_name, (family, _) in sets.items():
        out += [f"\tset {set_name} {{", f"\t\ttype {family}_addr", "\t\tflags interval", "\t}"]
    out.append("}")
    for set_name, (_, nets) in sets.items():
        out.append(f"flush set inet vpn_blocklist {set_name}")
        if nets:
            out.append(f"add element inet vpn_blocklist {set_name} {{")
            out += [f"\t{net}," for net in nets]
            out.append("}")
    return out


def ipset(name, prefixes):
    out = []
    for family, nets in by_family(prefixes).items():
        live, new = f"{name}-{family}", f"{name}-{family}-new"
        options = f"hash:net family {'inet' if family == 'ipv4' else 'inet6'}"
        out += [f"create {s} {options} maxelem {IPSET_MAXELEM} -exist" for s in (live, new)]
        out.append(f"flush {new}")
        out += [f"add {new} {net}" for net in nets]
        out += [f"swap {new} {live}", f"destroy {new}"]
    return out


def nginx(name, prefixes):
    variable = COMBINED if name == COMBINED else f"{COMBINED}_{name}"
    return [
        f"geo ${variable.replace('-', '_')} {{",
        "\tdefault 0;",
        *(f"\t{net} 1;" for net in prefixes),
        "}",
    ]


RENDERERS = {"nftables": nftables, "ipset": ipset, "nginx": nginx}


def main():
    lists = {COMBINED: f"{COMBINED}.txt"}
    for path in sorted(glob.glob("lists/*.txt")):
        if not is_split_file(path):
            lists[os.path.basename(path)[: -len(".txt")]] = path

    shutil.rmtree("formats", ignore_errors=True)
    for format_name, spec in FORMATS.items():
        os.makedirs(f"formats/{format_name}")
        for name, path in lists.items():
            with open(f"formats/{format_name}/{name}{spec['ext']}", "w") as f:
                f.write("# https://github.com/aaronburt/vpn-block-list\n")
                f.writelines(
                    f"{line}\n" for line in RENDERERS[format_name](name, read_prefixes(path))
                )
    print(f"Wrote {len(lists)} lists in {len(FORMATS)} formats to formats/")


if __name__ == "__main__":
    main()
