"""KNOWN-PROBLEMS #254/#304: the port-conflict message must not blame a container
this script never touches (reclaim_arene_ports leaves foreign containers alone)."""

from pathlib import Path

START = (Path(__file__).resolve().parents[1] / "start.sh").read_text(encoding="utf-8")


def test_the_port_8000_message_names_something_other_than_this_install() -> None:
    assert "after stopping leftover Arene containers" not in START
    assert "something other than this install" in START
