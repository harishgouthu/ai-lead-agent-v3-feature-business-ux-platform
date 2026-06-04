from pydantic import BaseModel, ConfigDict


class BusinessCategoryOption(BaseModel):
    value: str
    label: str


class BusinessCategoryListResponse(BaseModel):
    items: list[BusinessCategoryOption]


class BusinessTemplatePreview(BaseModel):
    category: str
    display_name: str

    conversation_mode: str

    quick_actions: list[str]

    supported_languages: list[str]

    required_lead_fields: list[str]

    bot_tone: str

    greeting_message: str

    fallback_message: str

    model_config = ConfigDict(
        from_attributes=True
    )