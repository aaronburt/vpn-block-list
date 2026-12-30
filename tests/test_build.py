"""Run the real build scripts offline against fixture data and validate every format."""

import json

from conftest import SOURCE_SHA, run_build, run_full_build, set_source_age, write_asns
from validate_outputs import Validator

ENTRIES = [
    {"asn": 1, "name": "Example VPN", "category": "vpn"},
    {"asn": 2, "name": "Example Leased", "category": "vpn-infrastructure"},
    {"asn": 3, "name": "Example Cloud", "category": "hosting", "description": "cloud"},
]
PREFIXES = {
    1: ["1.2.3.0/24", "1.2.2.0/24", "1.2.2.0/24", "2001:db8:1::/48", "2001:db8:2::/109"],
    2: ["5.5.5.0/24", "999.1.1.1/24"],
    3: ["8.8.0.0/16", "8.8.8.0/24", "2001:db8:3::/48"],
}


def lines(path):
    return path.read_text().splitlines()


def test_every_output_format_is_valid(workdir):
    write_asns(workdir, ENTRIES, PREFIXES)
    run_full_build(workdir)
    assert Validator(str(workdir)).run(manifest="public/manifest.json") == []


def test_merge_split_and_categories(workdir):
    write_asns(workdir, ENTRIES, PREFIXES)
    run_full_build(workdir)

    # Adjacent /24s join, duplicates and contained prefixes disappear, invalid lines are dropped.
    assert lines(workdir / "lists" / "vpn.txt") == [
        "1.2.2.0/23",
        "2001:db8:1::/48",
        "2001:db8:2::/109",
    ]
    assert lines(workdir / "lists" / "hosting-ipv4.txt") == ["8.8.0.0/16"]
    assert lines(workdir / "lists" / "vpn-infrastructure-ipv6.txt") == []
    assert lines(workdir / "individual_blocklists" / "example-cloud-ipv6.txt") == [
        "2001:db8:3::/48"
    ]
    assert lines(workdir / "vpn-blocklist-ipv4.txt") == ["1.2.2.0/23", "5.5.5.0/24", "8.8.0.0/16"]

    csv = lines(workdir / "crowdsec" / "decisions.csv")
    assert csv[0] == "duration,type,reason,scope,value"
    assert csv[1:] == [
        f"24h,ban,VPN Blocklist,range,{n}" for n in lines(workdir / "vpn-blocklist.txt")
    ]

    manifest = json.loads((workdir / "public" / "manifest.json").read_text())
    assert [c["name"] for c in manifest["categories"]] == ["vpn", "vpn-infrastructure", "hosting"]


def test_rebuild_does_not_reread_split_files(workdir):
    write_asns(workdir, ENTRIES, PREFIXES)
    run_full_build(workdir)
    first = sorted(p.name for p in (workdir / "lists").iterdir())
    run_full_build(workdir)
    assert sorted(p.name for p in (workdir / "lists").iterdir()) == first


def test_missing_category_defaults_to_uncategorized(workdir):
    write_asns(workdir, [{"asn": 1, "name": "No Category"}], {1: ["1.2.3.0/24"]})
    assert run_build(workdir).returncode == 0
    assert lines(workdir / "lists" / "uncategorized.txt") == ["1.2.3.0/24"]


def test_fails_when_too_many_asns_are_missing(workdir):
    write_asns(workdir, ENTRIES, {1: PREFIXES[1]})
    result = run_build(workdir, env={"MAX_MISSING_ASNS": "1"})
    assert result.returncode != 0
    assert "2 ASNs had no data" in result.stderr


def test_fails_when_list_shrinks_too_much(workdir):
    write_asns(workdir, ENTRIES, PREFIXES)
    (workdir / "vpn-blocklist.txt").write_text("".join(f"9.9.{i}.0/24\n" for i in range(100)))
    result = run_build(workdir)
    assert result.returncode != 0
    assert "shrank" in result.stderr


def test_downloads_from_the_commit_whose_date_was_checked(workdir):
    write_asns(workdir, ENTRIES, PREFIXES)
    assert run_build(workdir).returncode == 0
    downloads = [u for u in lines(workdir.parent / "urls.log") if u.endswith(".json")]
    assert len(downloads) == len(ENTRIES)
    assert all(f"/{SOURCE_SHA}/as/" in url for url in downloads)


def test_fails_when_source_data_is_old(workdir):
    write_asns(workdir, ENTRIES, PREFIXES)
    (workdir / "vpn-blocklist.txt").write_text("9.9.9.0/24\n")
    set_source_age(workdir, days=8)
    result = run_build(workdir)
    assert result.returncode != 0
    assert "source data is 8 days old" in result.stderr
    assert lines(workdir / "vpn-blocklist.txt") == ["9.9.9.0/24"]
    assert run_build(workdir, env={"MAX_SOURCE_AGE_DAYS": "30"}).returncode == 0


def test_fails_when_source_age_is_unknown(workdir):
    write_asns(workdir, ENTRIES, PREFIXES)
    for reply in (None, "[]", "not json"):
        source = workdir.parent / "source.json"
        source.unlink() if reply is None else source.write_text(reply)
        result = run_build(workdir)
        assert result.returncode != 0
        assert "could not find out how old" in result.stderr


def test_failed_download_does_not_reuse_an_earlier_one(workdir):
    write_asns(workdir, ENTRIES, PREFIXES)
    assert run_build(workdir).returncode == 0
    (workdir.parent / "upstream" / "2.json").unlink()
    result = run_build(workdir)
    assert "Missing or empty data for AS2" in result.stderr
    assert "5.5.5.0/24" not in lines(workdir / "vpn-blocklist.txt")


def test_retired_provider_keeps_an_empty_list(workdir):
    write_asns(workdir, ENTRIES, PREFIXES)
    (workdir / "retired-lists.json").write_text('[{"name": "Old Provider LLC"}]')
    run_full_build(workdir)
    for suffix in ("", "-ipv4", "-ipv6"):
        path = workdir / "individual_blocklists" / f"old-provider-llc{suffix}.txt"
        assert path.read_text() == ""
    assert Validator(str(workdir)).run() == []


def test_optional_list_survives_a_build_and_stays_out_of_the_combined_list(workdir):
    write_asns(workdir, ENTRIES, PREFIXES)
    (workdir / "optional-lists.json").write_text(
        '[{"name": "tor", "title": "Tor", "description": "", "min_prefixes": 1}]'
    )
    (workdir / "lists").mkdir()
    for suffix in ("", "-ipv4"):
        (workdir / "lists" / f"tor{suffix}.txt").write_text("7.7.7.7/32\n")
    (workdir / "lists" / "tor-ipv6.txt").write_text("")
    (workdir / "lists" / "old-category.txt").write_text("6.6.6.0/24\n")
    run_full_build(workdir)

    assert Validator(str(workdir)).run(manifest="public/manifest.json") == []
    assert lines(workdir / "lists" / "tor.txt") == ["7.7.7.7/32"]
    assert not (workdir / "lists" / "old-category.txt").exists()
    assert "7.7.7.7/32" not in lines(workdir / "vpn-blocklist.txt")
    assert "\t7.7.7.7/32," in lines(workdir / "formats" / "nftables" / "tor.nft")
    manifest = json.loads((workdir / "public" / "manifest.json").read_text())
    assert [o["name"] for o in manifest["optional"]] == ["tor"]
