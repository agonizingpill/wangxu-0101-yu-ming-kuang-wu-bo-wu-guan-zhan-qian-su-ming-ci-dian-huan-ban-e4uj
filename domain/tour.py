"""Compatibility entry point for study-tour planning.

The implementation lives in :mod:`domain.study_tour`; this module re-exports
its public command handlers and planning helpers for callers that import the
feature under the shorter ``domain.tour`` name.
"""
from domain.study_tour import (  # noqa: F401
    build_route,
    check_in,
    confirm_term,
    demo,
    list_tours,
    optimize_route,
    plan,
    placement_index,
    read_tour,
    replan,
    tour_view,
)
