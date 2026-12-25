"""Lifecycle bridge; never import the Windows desktop stack into idle or non-Windows Core."""
import asyncio
import sys


def owned_desktop(session_id):
    module = sys.modules.get("lamtools_core.computer_use.session")
    lease = module.current() if session_id and module is not None else None
    return lease if lease is not None and lease.owner_scope == session_id else None


async def stop_desktop(lease, reason):
    if lease is not None:
        # Capture the actual object, never look up a possibly newer task after awaiting.
        await asyncio.to_thread(lease.stop, reason, by_user=True)
