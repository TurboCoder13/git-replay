"""Compact per-repo bars SVG widget for README-width embedding.

Renders the top-N repositories by commit count as labeled horizontal bars on a
dark panel, folding every repository beyond ``top_n`` into a single
"everything else" row. The categorical palette order is load-bearing: it is
CVD-validated against the dark ``#10131a`` surface and must not be reordered.

The widget is static (no animation) and sized at roughly 700x260 to sit inside a
GitHub profile README. Input is the ``dict[str, int]`` produced by
:func:`git_replay.aggregate.per_repo`.
"""

from __future__ import annotations

from typing import NamedTuple

from git_replay.render.theme import DARK, Theme

# Categorical palette — CVD-validated order. Do NOT reorder: row i takes
# ``theme.categorical[i]``; the fold row takes ``theme.fold``. Re-exported from
# the dark theme for callers and tests that assert the load-bearing order.
_PALETTE: tuple[str, ...] = DARK.categorical
_FOLD_COLOR = DARK.fold
_FOLD_LABEL = "everything else"

# Canvas and layout geometry (SVG user units).
_WIDTH = 700.0
_HEIGHT = 260.0
_STAMP_BAND = 22.0
_NAME_RIGHT = 168.0
_BAR_X = 180.0
_BAR_MAX_W = 460.0
_COUNT_RIGHT = 676.0
_ROWS_TOP = 56.0
_ROWS_BOTTOM = 244.0
_BAR_MAX_H = 13.0
_MIN_BAR_W = 2.0
_NAME_MAX_CHARS = 20

_MONO = "ui-monospace,SFMono-Regular,Menlo,monospace"


def _esc(text: str) -> str:
    """Escape a string for safe inclusion in SVG text and attributes.

    Args:
        text: Raw text to escape.

    Returns:
        The text with XML-significant characters replaced by entities.
    """
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _truncate(name: str) -> str:
    """Truncate a repo name to the label budget, appending an ellipsis.

    Args:
        name: Full repository name.

    Returns:
        The name unchanged when it fits, otherwise a truncated form ending in a
        single-character ellipsis (``…``).
    """
    if len(name) <= _NAME_MAX_CHARS:
        return name
    return name[: _NAME_MAX_CHARS - 1] + "…"


class _Row(NamedTuple):
    """One rendered row: a repo (or the fold) with its bar colour."""

    position: int
    label: str
    value: int
    color: str
    is_fold: bool


class _Plan(NamedTuple):
    """The rows to draw plus the counts that shape the title and aria text."""

    rows: list[_Row]
    shown: int
    n_pinned: int
    n_folded: int


def _plan_rows(
    per_repo: dict[str, int],
    top_n: int,
    pinned: tuple[str, ...],
    theme: Theme,
) -> _Plan:
    """Decide which repos get their own row and which fold into one.

    Args:
        per_repo: Mapping of repository name to commit count.
        top_n: Number of repositories to show individually before folding.
        pinned: Repository names that are never folded.
        theme: Colour theme supplying the categorical and fold colours.

    Returns:
        The ordered rows (top-N, then pinned extras, then the fold row) and the
        counts of top-N, pinned-extra, and folded repositories.
    """
    ranked = sorted(per_repo.items(), key=lambda kv: (-kv[1], kv[0]))
    head = ranked[:top_n]
    tail = ranked[top_n:]

    pinned_set = set(pinned)
    pinned_rows = [(name, count) for name, count in tail if name in pinned_set]
    fold_tail = [(name, count) for name, count in tail if name not in pinned_set]

    palette = theme.categorical
    rows = [
        _Row(
            position=i,
            label=name,
            value=count,
            color=palette[i] if i < len(palette) else theme.fold,
            is_fold=False,
        )
        for i, (name, count) in enumerate(head + pinned_rows)
    ]
    if fold_tail:
        fold_total = sum(count for _, count in fold_tail)
        rows.append(
            _Row(
                position=len(rows),
                label=_FOLD_LABEL,
                value=fold_total,
                color=theme.fold,
                is_fold=True,
            )
        )
    return _Plan(rows, len(head), len(pinned_rows), len(fold_tail))


def _titles(plan: _Plan) -> tuple[str, str]:
    """Build the header subtitle and the SVG aria-label for a plan.

    Args:
        plan: The row plan produced by :func:`_plan_rows`.

    Returns:
        A ``(subtitle, aria_label)`` pair.
    """
    subtitle = f"top {plan.shown}"
    aria = "Commits per repository"
    if plan.n_pinned:
        subtitle += f" + {plan.n_pinned} pinned"
        aria += f", plus {plan.n_pinned} pinned"
    if plan.n_folded:
        subtitle += f" + {plan.n_folded} more"
        aria += (
            f", top {plan.shown} with the remaining {plan.n_folded} "
            "folded into everything else"
        )
    return subtitle, aria


def _row_svg(
    *,
    row: _Row,
    y_center: float,
    bar_h: float,
    max_value: int,
    theme: Theme,
) -> str:
    """Render one repo (or fold) row as an SVG group.

    Args:
        row: The row to draw: position, raw label (truncation applied here), commit
            count driving the bar width and count text, bar fill colour, and
            whether it is the folded "everything else" row.
        y_center: Vertical center of the row in user units.
        bar_h: Bar height in user units.
        max_value: Largest value across rendered rows, used to scale bars.
        theme: Colour theme supplying name, track, and count fills.

    Returns:
        An SVG ``<g>`` fragment for the row.
    """
    display = _FOLD_LABEL if row.is_fold else _truncate(row.label)
    frac = 0.0 if max_value <= 0 else row.value / max_value
    bar_w = max(_MIN_BAR_W, frac * _BAR_MAX_W) if row.value > 0 else 0.0
    bar_y = y_center - bar_h / 2
    baseline = y_center + 4.0
    classes = "repo-row fold" if row.is_fold else "repo-row"
    tooltip = f"{_esc(row.label)}: {row.value}"
    return (
        f'<g class="{classes}">'
        f"<title>{tooltip}</title>"
        f'<text class="name" x="{_NAME_RIGHT:.1f}" y="{baseline:.1f}" '
        f'text-anchor="end" fill="{theme.repo_name}" font-size="12.5" '
        f'font-family="{_MONO}">{_esc(display)}</text>'
        f'<rect class="track" x="{_BAR_X:.1f}" y="{bar_y:.1f}" '
        f'width="{_BAR_MAX_W:.1f}" height="{bar_h:.1f}" rx="4" '
        f'fill="{theme.track}"/>'
        f'<rect class="bar" data-i="{row.position}" x="{_BAR_X:.1f}" '
        f'y="{bar_y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" rx="4" '
        f'fill="{row.color}"/>'
        f'<text class="count" x="{_COUNT_RIGHT:.1f}" y="{baseline:.1f}" '
        f'text-anchor="end" fill="{theme.value}" font-size="13" '
        f'font-family="{_MONO}">{row.value}</text>'
        f"</g>"
    )


def render(
    per_repo: dict[str, int],
    top_n: int = 8,
    data_as_of: str | None = None,
    theme: Theme = DARK,
    pinned: tuple[str, ...] = (),
) -> str:
    """Render the compact per-repo bars widget as a standalone SVG string.

    Repositories are sorted by descending commit count (ties broken by name).
    The first ``top_n`` are drawn as individually colored bars; any remaining
    repositories are summed into a single ``"everything else"`` fold row drawn in
    the neutral fold color. Bars are scaled to the largest rendered value so no
    bar overflows the track, and counts are right-aligned.

    Any repository named in ``pinned`` that is present in ``per_repo`` but falls
    outside the top ``top_n`` is promoted to its own named row placed directly
    after the top-N rows, in descending-count order. Pinned repos are never
    folded, so the fold row's sum excludes them, and a pinned repo that is
    already within the top-N is not duplicated.

    Args:
        per_repo: Mapping of repository name to commit count, as produced by
            :func:`git_replay.aggregate.per_repo`.
        top_n: Number of repositories to show individually before folding the
            remainder. Must be positive.
        data_as_of: Optional formatted max-commit date label (for example
            ``Jul 17, 2026``). When provided, a muted ``data as of`` footer stamp
            is rendered and the panel grows to fit it; ``None`` omits the stamp.
        theme: Colour theme to render with; defaults to :data:`.theme.DARK`.
        pinned: Repository names that always render as named rows when present
            in ``per_repo``, placed after the top-N in descending-count order and
            excluded from the fold. Names absent from ``per_repo`` are ignored.

    Returns:
        A complete ``<svg>`` document string, ~700x260, static (no animation).

    Raises:
        ValueError: If ``top_n`` is not positive.
    """
    if top_n < 1:
        raise ValueError("top_n must be a positive integer")

    plan = _plan_rows(per_repo=per_repo, top_n=top_n, pinned=pinned, theme=theme)
    max_value = max((row.value for row in plan.rows), default=0)
    n_rows = len(plan.rows)
    row_h = (_ROWS_BOTTOM - _ROWS_TOP) / n_rows if n_rows else 0.0
    bar_h = min(_BAR_MAX_H, row_h * 0.55) if n_rows else 0.0

    row_svgs = [
        _row_svg(
            row=row,
            y_center=_ROWS_TOP + (row.position + 0.5) * row_h,
            bar_h=bar_h,
            max_value=max_value,
            theme=theme,
        )
        for row in plan.rows
    ]
    subtitle, aria = _titles(plan)

    height = _HEIGHT + (_STAMP_BAND if data_as_of is not None else 0.0)
    stamp = ""
    if data_as_of is not None:
        stamp = (
            f'<text x="{_COUNT_RIGHT:.0f}" y="{_HEIGHT + 12:.0f}" text-anchor="end" '
            f'fill="{theme.label}" font-size="11" font-family="{_MONO}">'
            f"data as of {_esc(data_as_of)}</text>"
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {_WIDTH:.0f} {height:.0f}" '
        f'width="{_WIDTH:.0f}" height="{height:.0f}" role="img" '
        f'aria-label="{aria}">'
        f'<rect x="0.5" y="0.5" width="{_WIDTH - 1:.1f}" '
        f'height="{height - 1:.1f}" rx="14" fill="{theme.surface}" '
        f'stroke="{theme.border}"/>'
        f'<text x="24" y="30" fill="{theme.label}" font-size="11.5" '
        f'letter-spacing="0.18em" font-family="{_MONO}">COMMITS PER REPO</text>'
        f'<text x="{_COUNT_RIGHT:.0f}" y="30" text-anchor="end" '
        f'fill="{theme.headline}" font-size="12.5" font-family="{_MONO}">'
        f"{_esc(subtitle)}</text>"
        f"{''.join(row_svgs)}"
        f"{stamp}"
        f"</svg>"
    )
