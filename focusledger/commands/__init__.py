"""Per-domain CLI command groups, registered by ``focusledger.cli``."""

from focusledger.commands import (
    analyst_cmd,
    brief_cmd,
    classify_cmd,
    deliverable_cmd,
    events_cmd,
    mail_cmd,
    observations_cmd,
    mcp_cmd,
    profile_bench_cmd,
    review_cmd,
    system_cmd,
    workday_cmd,
)

REGISTRARS = (
    workday_cmd.register,
    classify_cmd.register,
    deliverable_cmd.register,
    events_cmd.register,
    review_cmd.register,
    system_cmd.register,
    analyst_cmd.register,
    brief_cmd.register,
    mail_cmd.register,
    observations_cmd.register,
    mcp_cmd.register,
    profile_bench_cmd.register,
)

__all__ = ["REGISTRARS"]
