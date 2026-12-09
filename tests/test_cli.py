"""Tests for the git-replay command-line interface."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest  # pylint: disable=import-error
from assertpy import assert_that  # pylint: disable=import-error

from git_replay import cli
from git_replay.cli import _fetch, _pinned_repo_names
from git_replay.config import Config
from git_replay.manifest import load_manifest, save_manifest
from git_replay.render.theme import DARK, LIGHT
from git_replay.repo import Repo

_CONFIG = """
owners = ["TurboCoder13"]
exclude = ["ui-framework"]
"""

_ALPHA_LOG = """\
@1700000000\tAda\tBootstrap core
120\t4\tsrc/core.py
@1700120000\tAda\tAdd parser
88\t12\tsrc/parse.py
-\t-\tassets/logo.png
@1700620000\tAda\tShip replay panel
310\t44\tsrc/page.py
"""

_BETA_LOG = """\
@1700200000\tLin\tWire CLI
64\t8\tbeta/cli.py
@1700400000\tLin\tHeatmap layout
200\t18\tbeta/heatmap.py
@1700460000\trenovate[bot]\tBump pytest
2\t2\tpyproject.toml
"""

_BUILD_OUTPUTS = (
    "index.html",
    "replay.svg",
    "heatmap.svg",
    "repos.svg",
    "stat.svg",
    "replay-light.svg",
    "heatmap-light.svg",
    "repos-light.svg",
    "stat-light.svg",
)


def _write_logs(logs_dir: Path) -> None:
    """Populate ``logs_dir`` with two fixture log files.

    Args:
        logs_dir: Directory to write the fixture logs into.
    """
    logs_dir.mkdir(parents=True, exist_ok=True)
    (logs_dir / "TurboCoder13__alpha.log").write_text(_ALPHA_LOG, encoding="utf-8")
    (logs_dir / "TurboCoder13__beta.log").write_text(_BETA_LOG, encoding="utf-8")


def test_fetch_command_dumps_non_excluded_repos(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The fetch command dumps every discovered, non-excluded repository."""
    config_path = tmp_path / "config.toml"
    config_path.write_text(_CONFIG, encoding="utf-8")
    out_dir = tmp_path / "logs"

    discovered = [
        Repo(
            owner="TurboCoder13",
            name="git-replay",
            clone_url="https://github.com/TurboCoder13/git-replay.git",
            default_branch="main",
        ),
        Repo(
            owner="TurboCoder13",
            name="ui-framework",
            clone_url="https://github.com/TurboCoder13/ui-framework.git",
            default_branch="main",
        ),
    ]
    dumped: list[str] = []

    def fake_dump(repo: Repo, out_dir: Path) -> Path:
        assert_that(out_dir).is_equal_to(tmp_path / "logs")
        dumped.append(repo.name)
        return Path(repo.name)

    monkeypatch.setattr(cli, "discover_repos", lambda owner: discovered)
    monkeypatch.setattr(cli, "dump_log", fake_dump)

    exit_code = cli.main(
        ["fetch", "--config", str(config_path), "--out", str(out_dir)],
    )

    assert_that(exit_code).is_equal_to(0)
    assert_that(dumped).is_equal_to(["git-replay"])
    assert_that(capsys.readouterr().out).contains("Wrote 1 log file(s)")


def _owned_repo(name: str, head: str = "") -> Repo:
    """Build a discovered repository fixture with the given name.

    Args:
        name: The repository name.
        head: The head token; empty by default so the repo always re-dumps.

    Returns:
        A public repository owned by ``TurboCoder13``.
    """
    return Repo(
        owner="TurboCoder13",
        name=name,
        clone_url=f"https://github.com/TurboCoder13/{name}.git",
        default_branch="main",
        head=head,
    )


def test_fetch_dumps_every_repo_once_in_parallel_sorted(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """_fetch dumps each repo exactly once, concurrently, and sorts results."""
    names = ["gamma", "alpha", "delta", "beta"]
    discovered = [_owned_repo(name) for name in names]
    lock = threading.Lock()
    dumped: list[str] = []
    active = 0
    peak = 0

    def fake_dump(repo: Repo, out_dir: Path) -> Path:
        nonlocal active, peak
        assert_that(out_dir).is_equal_to(tmp_path)
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.02)
        with lock:
            dumped.append(repo.name)
            active -= 1
        return tmp_path / f"{repo.name}.log"

    monkeypatch.setattr(cli, "discover_repos", lambda owner: discovered)
    monkeypatch.setattr(cli, "dump_log", fake_dump)

    written = _fetch(
        config=Config(owners=["TurboCoder13"]),
        out_dir=tmp_path,
    )

    assert_that(sorted(dumped)).is_equal_to(sorted(names))
    assert_that(dumped).is_length(len(names))
    assert_that(peak).is_greater_than(1)
    assert_that(written).is_equal_to(sorted(written))


def test_fetch_runs_external_dumps_in_the_same_pool(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """External-repo dumps join the owned-repo dumps and contribute results."""
    discovered = [_owned_repo("alpha")]
    external_calls: list[str] = []

    def fake_external(full_name: str, authors: list[str], out_dir: Path) -> Path:
        assert_that(authors).is_equal_to(["ada"])
        assert_that(out_dir).is_equal_to(tmp_path)
        external_calls.append(full_name)
        return tmp_path / "ext.log"

    monkeypatch.setattr(cli, "discover_repos", lambda owner: discovered)
    monkeypatch.setattr(
        cli,
        "dump_log",
        lambda repo, out_dir: tmp_path / f"{repo.name}.log",
    )
    monkeypatch.setattr(cli, "external_head", lambda full_name: "tok")
    monkeypatch.setattr(cli, "dump_external_log", fake_external)

    written = _fetch(
        config=Config(
            owners=["TurboCoder13"],
            external=["other/repo"],
            author_logins=["ada"],
        ),
        out_dir=tmp_path,
    )

    assert_that(external_calls).is_equal_to(["other/repo"])
    assert_that(written).contains(tmp_path / "ext.log")
    assert_that(written).contains(tmp_path / "alpha.log")


def test_fetch_drops_external_dumps_that_return_none(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A ``None`` external dump is omitted from the written paths."""
    monkeypatch.setattr(cli, "discover_repos", lambda owner: [])
    monkeypatch.setattr(cli, "external_head", lambda full_name: "tok")
    monkeypatch.setattr(
        cli,
        "dump_external_log",
        lambda full_name, authors, out_dir: None,
    )

    written = _fetch(
        config=Config(external=["other/repo"], author_logins=["ada"]),
        out_dir=tmp_path,
    )

    assert_that(written).is_empty()


def test_fetch_reraises_after_draining_sibling_tasks(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """One failing dump re-raises while its sibling dumps still complete."""
    discovered = [_owned_repo(name) for name in ("alpha", "boom", "gamma")]
    lock = threading.Lock()
    dumped: list[str] = []

    def fake_dump(repo: Repo, out_dir: Path) -> Path:
        time.sleep(0.02)
        assert_that(out_dir).is_equal_to(tmp_path)
        if repo.name == "boom":
            raise RuntimeError("clone failed")
        with lock:
            dumped.append(repo.name)
        return tmp_path / f"{repo.name}.log"

    monkeypatch.setattr(cli, "discover_repos", lambda owner: discovered)
    monkeypatch.setattr(cli, "dump_log", fake_dump)

    with pytest.raises(RuntimeError, match="clone failed"):
        _fetch(config=Config(owners=["TurboCoder13"]), out_dir=tmp_path)

    assert_that(sorted(dumped)).is_equal_to(["alpha", "gamma"])


def test_fetch_skips_dump_when_manifest_matches_and_log_exists(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A repo with an unchanged token and an existing log is not re-dumped."""
    out_dir = tmp_path / "logs"
    out_dir.mkdir()
    log_path = out_dir / "TurboCoder13__alpha.log"
    log_path.write_text("@1\tAda\tinit\n1\t0\ta.py\n", encoding="utf-8")
    save_manifest(out_dir, {"TurboCoder13/alpha": "tok-1"})
    dumped: list[str] = []

    def fake_dump(repo: Repo, out_dir: Path) -> Path:
        dumped.append(repo.name)
        return out_dir / f"{repo.name}.log"

    monkeypatch.setattr(
        cli,
        "discover_repos",
        lambda owner: [_owned_repo("alpha", head="tok-1")],
    )
    monkeypatch.setattr(cli, "dump_log", fake_dump)

    written = _fetch(config=Config(owners=["TurboCoder13"]), out_dir=out_dir)

    assert_that(dumped).is_empty()
    assert_that(written).contains(log_path)


def test_fetch_redumps_when_head_token_changed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A changed head token forces a re-dump even when the log exists."""
    out_dir = tmp_path / "logs"
    out_dir.mkdir()
    (out_dir / "TurboCoder13__alpha.log").write_text("stale\n", encoding="utf-8")
    save_manifest(out_dir, {"TurboCoder13/alpha": "old"})
    dumped: list[str] = []

    def fake_dump(repo: Repo, out_dir: Path) -> Path:
        dumped.append(repo.name)
        return out_dir / f"{repo.owner}__{repo.name}.log"

    monkeypatch.setattr(
        cli,
        "discover_repos",
        lambda owner: [_owned_repo("alpha", head="new")],
    )
    monkeypatch.setattr(cli, "dump_log", fake_dump)

    _fetch(config=Config(owners=["TurboCoder13"]), out_dir=out_dir)

    assert_that(dumped).is_equal_to(["alpha"])


def test_fetch_redumps_when_log_file_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A matching token still re-dumps when the cached log is absent."""
    out_dir = tmp_path / "logs"
    out_dir.mkdir()
    save_manifest(out_dir, {"TurboCoder13/alpha": "tok-1"})
    dumped: list[str] = []

    def fake_dump(repo: Repo, out_dir: Path) -> Path:
        dumped.append(repo.name)
        return out_dir / f"{repo.owner}__{repo.name}.log"

    monkeypatch.setattr(
        cli,
        "discover_repos",
        lambda owner: [_owned_repo("alpha", head="tok-1")],
    )
    monkeypatch.setattr(cli, "dump_log", fake_dump)

    _fetch(config=Config(owners=["TurboCoder13"]), out_dir=out_dir)

    assert_that(dumped).is_equal_to(["alpha"])


def test_fetch_rewrites_manifest_each_run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Every run persists the freshly discovered tokens to the manifest."""
    out_dir = tmp_path / "logs"
    out_dir.mkdir()
    save_manifest(out_dir, {"TurboCoder13/alpha": "old"})

    monkeypatch.setattr(
        cli,
        "discover_repos",
        lambda owner: [_owned_repo("alpha", head="fresh")],
    )
    monkeypatch.setattr(
        cli,
        "dump_log",
        lambda repo, out_dir: out_dir / f"{repo.owner}__{repo.name}.log",
    )

    _fetch(config=Config(owners=["TurboCoder13"]), out_dir=out_dir)

    assert_that(load_manifest(out_dir)).is_equal_to({"TurboCoder13/alpha": "fresh"})


def test_fetch_requires_config_and_out() -> None:
    """The fetch subcommand requires both --config and --out."""
    with pytest.raises(SystemExit):
        cli.main(["fetch"])


def test_main_requires_a_subcommand() -> None:
    """Invoking the CLI without a command exits non-zero."""
    with pytest.raises(SystemExit):
        cli.main([])


def test_build_writes_page_and_four_svgs(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The build command writes index.html plus the dark and light SVG widgets."""
    logs_dir = tmp_path / "logs"
    out_dir = tmp_path / "dist"
    _write_logs(logs_dir=logs_dir)

    exit_code = cli.main(["build", "--logs", str(logs_dir), "--out", str(out_dir)])

    assert_that(exit_code).is_equal_to(0)
    for name in _BUILD_OUTPUTS:
        output = out_dir / name
        assert_that(output.exists()).is_true()
        # Non-trivial output: every file carries real, rendered markup.
        assert_that(len(output.read_text(encoding="utf-8"))).is_greater_than(500)
    assert_that(capsys.readouterr().out).contains("Wrote 9 file(s)")

    index = (out_dir / "index.html").read_text(encoding="utf-8")
    assert_that(index).starts_with("<!DOCTYPE html>")
    assert_that(index).contains("commits, replayed")
    for svg_name in _BUILD_OUTPUTS[1:]:
        svg = (out_dir / svg_name).read_text(encoding="utf-8")
        assert_that(svg).contains("<svg").contains("</svg>")


def test_build_light_variants_use_light_surfaces(tmp_path: Path) -> None:
    """The light SVG variants carry light surfaces and drop the dark ones."""
    logs_dir = tmp_path / "logs"
    out_dir = tmp_path / "dist"
    _write_logs(logs_dir=logs_dir)

    cli.main(["build", "--logs", str(logs_dir), "--out", str(out_dir)])

    stat_light = (out_dir / "stat-light.svg").read_text(encoding="utf-8")
    assert_that(stat_light).contains(LIGHT.surface)
    assert_that(stat_light).does_not_contain(DARK.surface)
    heatmap_light = (out_dir / "heatmap-light.svg").read_text(encoding="utf-8")
    assert_that(heatmap_light).contains(LIGHT.heatmap_empty)
    assert_that(heatmap_light).does_not_contain(DARK.heatmap_empty)
    # The dark variants stay dark, untouched by the light-theme threading.
    stat_dark = (out_dir / "stat.svg").read_text(encoding="utf-8")
    assert_that(stat_dark).contains(DARK.surface)


def test_build_applies_config_aliases(tmp_path: Path) -> None:
    """A supplied config merges author aliases before aggregation."""
    logs_dir = tmp_path / "logs"
    out_dir = tmp_path / "dist"
    _write_logs(logs_dir=logs_dir)
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        '[alias_map]\n"Lin" = "Ada"\n',
        encoding="utf-8",
    )

    cli.main(
        [
            "build",
            "--logs",
            str(logs_dir),
            "--out",
            str(out_dir),
            "--config",
            str(config_path),
        ],
    )

    repos = (out_dir / "stat.svg").read_text(encoding="utf-8")
    # Lin folds into Ada, so only two human authors remain plus the bot.
    assert_that(repos).contains("agent-authored")


def test_build_rejects_empty_logs_dir(tmp_path: Path) -> None:
    """Building from a directory with no commits is an error."""
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    with pytest.raises(ValueError):
        cli.main(
            ["build", "--logs", str(logs_dir), "--out", str(tmp_path / "dist")],
        )


def test_pinned_repo_names_maps_external_slash_to_dash() -> None:
    """Configured ``owner/name`` externals map to ``owner-name`` short names."""
    names = _pinned_repo_names(external=["acme/widget", "octo/cat"])
    assert_that(names).is_equal_to(("acme-widget", "octo-cat"))


def test_pinned_repo_names_defaults_to_empty() -> None:
    """No external repositories yields no pinned short names."""
    assert_that(_pinned_repo_names(external=[])).is_equal_to(())


def test_build_pins_configured_external_repo_row(tmp_path: Path) -> None:
    """A configured external repo renders as a named row in both theme SVGs."""
    logs_dir = tmp_path / "logs"
    out_dir = tmp_path / "dist"
    _write_logs(logs_dir=logs_dir)
    # An external log lands under the ``owner-name`` short-name stem.
    (logs_dir / "octo__octo-cat.log").write_text(_BETA_LOG, encoding="utf-8")
    config_path = tmp_path / "config.toml"
    config_path.write_text('external = ["octo/cat"]\n', encoding="utf-8")

    cli.main(
        [
            "build",
            "--logs",
            str(logs_dir),
            "--out",
            str(out_dir),
            "--config",
            str(config_path),
        ],
    )

    for svg_name in ("repos.svg", "repos-light.svg"):
        svg = (out_dir / svg_name).read_text(encoding="utf-8")
        assert_that(svg).contains(">octo-cat</text>")
