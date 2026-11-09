"""Prompts and rule-based Italian text for the commentator and the engineer (public names of the package)."""

from commentator.prompts.context import commentary_prompt, engineer_context, offline_answer
from commentator.prompts.events import (
    PRIORITY,
    ahead_of,
    describe,
    digest,
    end_line,
    lap_time,
    pit_lane,
    recap_event,
    start_line,
    template,
    too_similar,
)
from commentator.prompts.race_control import RC_IT, race_control_it
from commentator.prompts.system import COMMENTARY, ENGINEER

__all__ = [
    "COMMENTARY",
    "ENGINEER",
    "PRIORITY",
    "RC_IT",
    "ahead_of",
    "commentary_prompt",
    "describe",
    "digest",
    "end_line",
    "engineer_context",
    "lap_time",
    "offline_answer",
    "pit_lane",
    "race_control_it",
    "recap_event",
    "start_line",
    "template",
    "too_similar",
]
