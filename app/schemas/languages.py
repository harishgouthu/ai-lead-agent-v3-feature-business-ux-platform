from pydantic import BaseModel


class LanguageOption(BaseModel):
    code: str
    name: str


class LanguageListResponse(BaseModel):
    items: list[LanguageOption]