"""GitHub repository discovery and commit-log extraction."""

from __future__ import annotations

import json
import os
import subprocess  # nosec B404 - git is invoked with fixed argv lists, no shell
import tempfile
import urllib.request
from datetime import datetime
from pathlib import Path

from git_replay.repo import Repo

_API_ROOT = "https://api.github.com"
_PER_PAGE = 100
_LOG_FORMAT = "@%at%x09%an%x09%s"


def discover_repos(owner: str) -> list[Repo]:
    """Discover the public, non-fork repositories owned by ``owner``.

    Results from the GitHub REST API are hard-filtered: any repository that is
    private or a fork is dropped unconditionally, regardless of configuration.

    Args:
        owner: The GitHub login whose repositories are listed.

    Returns:
        The public, non-fork repositories owned by ``owner``.
    """
    repos: list[Repo] = []
    page = 1
    while True:
        payload = _get_json(
            url=(
                f"{_API_ROOT}/users/{owner}/repos"
                f"?per_page={_PER_PAGE}&page={page}&type=owner"
            ),
        )
        if not payload:
            break
        repos.extend(_select(owner=owner, payload=payload))
        if len(payload) < _PER_PAGE:
            break
        page += 1
    return repos


def _select(owner: str, payload: list[dict[str, object]]) -> list[Repo]:
    """Convert a REST page into repositories, dropping private and fork repos.

    Args:
        owner: The GitHub login whose repositories are being processed.
        payload: The decoded JSON array for a single results page.

    Returns:
        The retained repositories from the page.
    """
    selected: list[Repo] = []
    for item in payload:
        # HARD, unconditional filter: never include private or fork repos.
        if item.get("private") or item.get("fork"):
            continue
        selected.append(
            Repo(
                owner=owner,
                name=str(item["name"]),
                clone_url=str(item["clone_url"]),
                default_branch=str(item.get("default_branch", "main")),
                head=str(item.get("pushed_at", "")),
            ),
        )
    return selected


def _get_json(url: str) -> list[dict[str, object]]:
    """Fetch and decode a JSON array from the GitHub REST API.

    A ``GH_TOKEN`` environment variable, when set, is sent as a bearer token.

    Args:
        url: The fully qualified request URL.

    Returns:
        The decoded JSON array.

    Raises:
        ValueError: If ``url`` is not an ``https`` URL.
    """
    if not url.startswith("https://"):
        raise ValueError("only https URLs are permitted")
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "git-replay",
    }
    token = os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(  # nosec B310 - https-only, guarded above
        url=url,
        headers=headers,
    )
    with urllib.request.urlopen(request) as response:  # nosec B310 nosemgrep
        payload: list[dict[str, object]] = json.loads(
            response.read().decode("utf-8"),
        )
        return payload


def _get_json_obj(url: str) -> dict[str, object]:
    """Fetch and decode a single JSON object from the GitHub REST API.

    A ``GH_TOKEN`` environment variable, when set, is sent as a bearer token.

    Args:
        url: The fully qualified request URL.

    Returns:
        The decoded JSON object.

    Raises:
        ValueError: If ``url`` is not an ``https`` URL.
    """
    if not url.startswith("https://"):
        raise ValueError("only https URLs are permitted")
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "git-replay",
    }
    token = os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(  # nosec B310 - https-only, guarded above
        url=url,
        headers=headers,
    )
    with urllib.request.urlopen(request) as response:  # nosec B310 nosemgrep
        payload: dict[str, object] = json.loads(response.read().decode("utf-8"))
        return payload


def external_head(full_name: str) -> str | None:
    """Return the change token for an external repository, or ``None``.

    The repository metadata is fetched once via the same endpoint that enforces
    the privacy gate. A private or inaccessible repository yields ``None`` so
    the caller skips it entirely; otherwise the ``pushed_at`` marker is returned
    as an opaque head token for manifest comparison.

    Args:
        full_name: The ``owner/name`` identifier of the external repository.

    Returns:
        The repository's ``pushed_at`` token, or ``None`` when it is private or
        inaccessible.
    """
    meta = _get_json_obj(url=f"{_API_ROOT}/repos/{full_name}")
    # HARD, unconditional filter: never include private repositories.
    if not meta or meta.get("private"):
        return None
    return str(meta.get("pushed_at", ""))


def dump_external_log(
    full_name: str,
    authors: list[str],
    out_dir: str | Path,
) -> Path | None:
    """Dump commits authored by ``authors`` in an external repository.

    External repositories are never cloned (they can be arbitrarily large).
    Instead the commit list is read from the REST API filtered by author login,
    and per-commit stats provide synthetic ``--numstat`` totals in the same log
    format :func:`git_replay.model.parse_log` already understands.

    The same hard privacy gate applies: a private (or inaccessible) repository
    is dropped unconditionally.

    Args:
        full_name: The ``owner/name`` identifier of the external repository.
        authors: GitHub logins whose commits are included.
        out_dir: Directory into which the log file is written.

    Returns:
        The path of the written log file, or ``None`` when the repository is
        private, inaccessible, or holds no matching commits.
    """
    owner, _, name = full_name.partition("/")
    meta = _get_json_obj(url=f"{_API_ROOT}/repos/{full_name}")
    # HARD, unconditional filter: never include private repositories.
    if not meta or meta.get("private"):
        return None
    lines: list[str] = []
    seen: set[str] = set()
    for author in authors:
        page = 1
        while True:
            payload = _get_json(
                url=(
                    f"{_API_ROOT}/repos/{full_name}/commits"
                    f"?author={author}&per_page={_PER_PAGE}&page={page}"
                ),
            )
            if not payload:
                break
            for item in payload:
                lines.extend(_external_entry(full_name=full_name, item=item, seen=seen))
            if len(payload) < _PER_PAGE:
                break
            page += 1
    if not lines:
        return None
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    log_file = out_path / f"{owner}__{owner}-{name}.log"
    log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return log_file


def _external_entry(
    full_name: str,
    item: dict[str, object],
    seen: set[str],
) -> list[str]:
    """Convert one REST commit item into log lines with synthetic numstat.

    Merge commits and already-seen SHAs yield no lines.

    Args:
        full_name: The ``owner/name`` identifier of the external repository.
        item: One decoded element of the commit-list REST payload.
        seen: SHAs already emitted; updated in place.

    Returns:
        The log lines for the commit, or an empty list when skipped.
    """
    sha = str(item.get("sha", ""))
    parents = item.get("parents")
    if not sha or sha in seen or (isinstance(parents, list) and len(parents) > 1):
        return []
    seen.add(sha)
    commit = item.get("commit")
    if not isinstance(commit, dict):
        return []
    author = commit.get("author")
    if not isinstance(author, dict):
        return []
    when = datetime.fromisoformat(str(author.get("date", "")))
    subject = str(commit.get("message", "")).split("\n", 1)[0]
    detail = _get_json_obj(url=f"{_API_ROOT}/repos/{full_name}/commits/{sha}")
    stats = detail.get("stats")
    additions = deletions = 0
    if isinstance(stats, dict):
        additions = int(str(stats.get("additions", 0)))
        deletions = int(str(stats.get("deletions", 0)))
    return [
        f"@{int(when.timestamp())}\t{author.get('name', '')}\t{subject}",
        f"{additions}\t{deletions}\tvia-api",
        "",
    ]


def dump_log(repo: Repo, out_dir: str | Path) -> Path:
    """Clone ``repo`` shallowly and write its commit log to ``out_dir``.

    The repository is cloned as a blobless bare mirror, then a merge-free log is
    written in the ``@<unix-time>\\t<author>\\t<subject>`` format followed by
    per-commit ``--numstat`` lines. A repository without commits gets an empty log.

    Args:
        repo: The repository to extract.
        out_dir: Directory into which the log file is written.

    Returns:
        The path of the written log file.
    """
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    log_file = out_path / f"{repo.owner}__{repo.name}.log"
    with tempfile.TemporaryDirectory() as tmp:
        clone_dir = Path(tmp) / f"{repo.name}.git"
        _run(
            args=[
                "git",
                "clone",
                "--filter=blob:none",
                "--bare",
                repo.clone_url,
                str(clone_dir),
            ],
        )
        # A repository without commits has no refs, and ``git log`` exits 128 on
        # it. It has nothing to replay, so its log is empty.
        refs = _run(
            args=["git", f"--git-dir={clone_dir}", "for-each-ref", "--count=1"],
        )
        log = ""
        if refs.strip():
            log = _run(
                args=[
                    "git",
                    f"--git-dir={clone_dir}",
                    "log",
                    "--no-merges",
                    "--date=unix",
                    f"--format={_LOG_FORMAT}",
                    "--numstat",
                ],
            )
    log_file.write_text(log, encoding="utf-8")
    return log_file


def _run(args: list[str]) -> str:
    """Run a git command and return its captured stdout.

    Args:
        args: The full argument vector to execute.

    Returns:
        The command's standard output.

    Raises:
        subprocess.CalledProcessError: If the command exits non-zero.
    """
    result = subprocess.run(  # nosec B603 B607 - fixed git argv, no shell
        args,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout
