"""GET /prices/refresh-status: its own router, included before `prices`.

The prices router's GET /prices/{instrument_id} would otherwise match
"refresh-status" as an instrument id.
"""

from fastapi import APIRouter

from ledger.api.schemas import FetchReportOut, RefreshStatusOut
from ledger.services.price_refresh import REFRESH_STATE

router = APIRouter(prefix="/prices", tags=["prices"])


@router.get("/refresh-status", response_model=RefreshStatusOut)
def refresh_status():
    """Whether a price refresh is running here, and the last one's report.

    The Refresh prices button and the desktop app's launch fetch both count.
    `last_report` is null until a refresh has finished since the server started.
    """
    running, report = REFRESH_STATE.snapshot()
    return RefreshStatusOut(
        running=running,
        last_report=None if report is None
        else FetchReportOut.model_validate(report, from_attributes=True),
    )
