from __future__ import annotations

from app.seeds.education_category.education_flows import EDUCATION_FLOWS
from app.seeds.hospital_category.hospital_flows import HOSPITAL_FLOWS
from app.seeds.real_estate_category.real_estate_flows import REAL_ESTATE_FLOWS

CHAT_FLOW_TEMPLATE_SEEDS = [
       *REAL_ESTATE_FLOWS,
       # *HOSPITAL_FLOWS,
       # *EDUCATION_FLOWS,
]