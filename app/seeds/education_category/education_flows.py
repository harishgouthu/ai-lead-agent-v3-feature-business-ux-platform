from __future__ import annotations

from app.seeds.education_category.admission_enquiry_flow import ADMISSION_ENQUIRY_FLOW
from app.seeds.education_category.bus_facility_flow import BUS_FACILITY_FLOW
from app.seeds.education_category.counselor_connect_flow import COUNSELOR_CONNECT_FLOW
from app.seeds.education_category.course_selection_flow import COURSE_SELECTION_FLOW
from app.seeds.education_category.fee_enquiry_flow import FEE_ENQUIRY_FLOW
from app.seeds.education_category.hostel_enquiry_flow import HOSTEL_ENQUIRY_FLOW
from app.seeds.education_category.placement_enquiry_flow import PLACEMENT_ENQUIRY_FLOW
from app.seeds.education_category.scholorship_enquiry_flow import SCHOLORSHIP_ENQUIRY_FLOW

EDUCATION_FLOWS = [ADMISSION_ENQUIRY_FLOW,
                   COURSE_SELECTION_FLOW,
                   FEE_ENQUIRY_FLOW,
                   SCHOLORSHIP_ENQUIRY_FLOW,
                   PLACEMENT_ENQUIRY_FLOW,
                   HOSTEL_ENQUIRY_FLOW,
                   BUS_FACILITY_FLOW,
                   COUNSELOR_CONNECT_FLOW,
                   ]