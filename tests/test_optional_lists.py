import json

import pytest
from conftest import load_script

optional = load_script("build_optional_lists", "build-optional-lists.py")

RELAYS = {
    "relays": [
        {"or_addresses": ["1.1.1.1:9001", "[2606:4700::1]:9001"], "exit_policy_v6_summary": {}},
        {"or_addresses": ["2.2.2.2:9001", "[2606:4700::2]:9001"]},
    ]
}
REPLIES = {
    optional.TOR_EXITS_URL: "1.1.1.0\n1.1.1.1\n9.9.9.9\n",
    optional.TOR_RELAYS_URL: json.dumps(RELAYS),
    optional.ICLOUD_URL: "172.224.226.0/27,GB,GB-EN,London,\n2606:54c0::/64,US,,,\n",
}


@pytest.fixture
def sources(tmp_path, monkeypatch):
    replies = dict(REPLIES)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(optional, "fetch", lambda url: replies[url])
    (tmp_path / "lists").mkdir()
    return replies


def test_tor_adds_only_ipv6_exits(sources, tmp_path):
    optional.build("tor", 1)
    lists = tmp_path / "lists"
    assert (lists / "tor-ipv4.txt").read_text() == "1.1.1.0/31\n9.9.9.9/32\n"
    assert (lists / "tor-ipv6.txt").read_text() == "2606:4700::1/128\n"
    assert (lists / "tor.txt").read_text() == "1.1.1.0/31\n9.9.9.9/32\n2606:4700::1/128\n"


def test_icloud_reads_the_prefix_column(sources, tmp_path):
    optional.build("icloud-private-relay", 1)
    text = (tmp_path / "lists" / "icloud-private-relay.txt").read_text()
    assert text == "172.224.226.0/27\n2606:54c0::/64\n"


@pytest.mark.parametrize(
    "reply, previous",
    [
        ("", "8.8.8.0/24\n"),  # too small
        ("<html>error</html>", "8.8.8.0/24\n"),
        ("192.168.0.0/24,US,,,\n", "8.8.8.0/24\n"),  # private range
        ("172.224.226.0/27,GB,,,\n", "8.8.8.0/24\n8.8.4.0/24\n9.9.9.0/24\n"),  # shrank
    ],
)
def test_bad_data_keeps_the_previous_list_and_fails(sources, tmp_path, reply, previous):
    sources[optional.ICLOUD_URL] = reply
    path = tmp_path / "lists" / "icloud-private-relay.txt"
    path.write_text(previous)
    entries = [
        {"name": "icloud-private-relay", "min_prefixes": 1},
        {"name": "tor", "min_prefixes": 1},
    ]
    (tmp_path / "optional-lists.json").write_text(json.dumps(entries))
    with pytest.raises(SystemExit) as exit_info:
        optional.main()
    assert exit_info.value.code == 1
    assert path.read_text() == previous
    # One broken source does not hold back the others.
    assert (tmp_path / "lists" / "tor.txt").exists()
