from fastapi import APIRouter, Response, status

router = APIRouter(prefix="/owner", tags=["owner"])


@router.get("/session", status_code=status.HTTP_204_NO_CONTENT)
async def verify_owner_access() -> Response:
    """Confirm the device's credential without returning private data or issuing a session."""
    return Response(status_code=status.HTTP_204_NO_CONTENT)
