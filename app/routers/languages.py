from fastapi import (
    APIRouter,
    Depends,
)

from app.core.dependencies import get_current_user

from app.db.models import User

from app.schemas.languages  import (
    LanguageOption,
    LanguageListResponse,
)

router = APIRouter(
    prefix="/config",
    tags=["Configuration"],
)



SUPPORTED_LANGUAGES = [
    {
        "code": "en",
        "name": "English",
    },
    {
        "code": "te",
        "name": "Telugu",
    },
    {
        "code": "hi",
        "name": "Hindi",
    },
    {
        "code": "ta",
        "name": "Tamil",
    },
    {
        "code": "kn",
        "name": "Kannada",
    },
    {
        "code": "ml",
        "name": "Malayalam",
    },
    {
        "code": "bn",
        "name": "Bengali",
    },
    {
        "code": "mr",
        "name": "Marathi",
    },
    {
        "code": "gu",
        "name": "Gujarati",
    },
    {
        "code": "pa",
        "name": "Punjabi",
    },
]

@router.get(
    "/languages",
    response_model=LanguageListResponse,
)
async def get_languages(
    user: User = Depends(get_current_user),
) -> LanguageListResponse:

    return LanguageListResponse(
        items=[
            LanguageOption(**language)
            for language in SUPPORTED_LANGUAGES
        ]
    )

