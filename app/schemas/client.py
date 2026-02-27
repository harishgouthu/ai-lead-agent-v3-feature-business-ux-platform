from pydantic import BaseModel


class ClientCreate(BaseModel):
    name: str
    slug: str
    fallback_message: str = 'Our team will contact you soon.'


class ClientOut(BaseModel):
    id: str
    name: str
    slug: str
    fallback_message: str
