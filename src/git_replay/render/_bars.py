"""Shared helpers for the timeline bar renderers.

Both the standalone replay SVG and the inline replay panel in the HTML page walk
the same timeline buckets and scale bars by the same square-root churn rule; the
pieces they have in common live here so each renderer only keeps its own
geometry and markup.
"""

from __future__ import annotations

import math
from collections.abc import Iterator

from git_replay.aggregate import Bucket


def peak_churn_root(buckets: list[Bucket]) -> float:
    """Return the largest ``sqrt(churn)`` across the non-empty buckets.

    Args:
        buckets: Chronologically ordered timeline buckets.

    Returns:
        The peak square-root churn, or ``1.0`` when every bucket is empty or has
        zero churn so callers can divide by it safely.
    """
    return (
        max(
            (math.sqrt(bucket.ins + bucket.dels) for bucket in buckets if bucket.count),
            default=0.0,
        )
        or 1.0
    )


def occupied(buckets: list[Bucket]) -> Iterator[tuple[int, Bucket]]:
    """Yield ``(index, bucket)`` for every non-empty bucket, in order.

    Args:
        buckets: Chronologically ordered timeline buckets.

    Yields:
        Each bucket that holds at least one commit, with its original index.
    """
    for index, bucket in enumerate(buckets):
        if bucket.count:
            yield index, bucket
