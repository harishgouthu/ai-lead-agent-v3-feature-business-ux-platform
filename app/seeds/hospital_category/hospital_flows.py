from __future__ import annotations

from app.seeds.hospital_category.appoinment_booking_flow import APPOINTMENT_BOOKING_FLOW
from app.seeds.hospital_category.doctor_search_flow import DOCTOR_SEARCH_FLOW
from app.seeds.hospital_category.health_packages_flow import HEALTH_PACKAGES_FLOW
from app.seeds.hospital_category.insurance_assistance_flow import INSURANCE_ASSISTANCE_FLOW
from app.seeds.hospital_category.lab_test_booking_flow import LAB_TEST_BOOKING_FLOW

HOSPITAL_FLOWS = [
    APPOINTMENT_BOOKING_FLOW,
    DOCTOR_SEARCH_FLOW,
    LAB_TEST_BOOKING_FLOW,
    HEALTH_PACKAGES_FLOW,
    INSURANCE_ASSISTANCE_FLOW,
]