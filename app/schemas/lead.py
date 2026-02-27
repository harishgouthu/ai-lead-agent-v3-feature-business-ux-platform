from pydantic import BaseModel


class LeadOut(BaseModel):
    id: int
    name: str
    phone: str
    requirement: str
    status: str
