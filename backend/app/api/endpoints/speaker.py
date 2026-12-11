"""Preserve disabled legacy paths without exposing biometric operations."""
from fastapi import APIRouter, HTTPException

router = APIRouter(prefix='/speaker', tags=['speaker'])


@router.post('/enroll')
@router.post('/recognize')
@router.get('/profiles')
@router.delete('/profiles/{profile_id}')
def speaker_identity_disabled() -> None:
    # An app API token is not consent or authority to manage biometric profiles.
    raise HTTPException(status_code=503, detail='Speaker identity is disabled')
