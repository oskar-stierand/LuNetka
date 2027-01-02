"""The Rockstor Rock-on profile keeps to the registry's format."""
import json
from pathlib import Path

PROFILE = Path(__file__).parent.parent / "deploy" / "rockstor" / "lunetka.json"


def test_rockon_profile():
    data = json.loads(PROFILE.read_text())
    assert list(data) == ["LuNetka"]
    rockon = data["LuNetka"]
    # the registry's norm for the last paragraph of the description
    assert rockon["description"].endswith(
        "official OCI image</a>, available for amd64 and arm64 architecture.</p>")
    (name, c), = rockon["containers"].items()
    assert name == "lunetka"
    assert c["image"] == "ghcr.io/oskar-stierand/lunetka" and "tag" not in c
    assert c["opts"] == [["--net", "host"]]
    assert list(c["volumes"]) == ["/data"]
    port = c["ports"]["8467"]
    assert port["host_default"] == 8467 and port["ui"] is True
    # labels of Shares and Ports must end with a bracketed hint
    for item in [*c["volumes"].values(), *c["ports"].values()]:
        assert item["label"].endswith("]") and "[" in item["label"]
    # 2-space indent, as the registry asks
    assert PROFILE.read_text() == json.dumps(data, indent=2, ensure_ascii=False) + "\n"
