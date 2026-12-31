"""Made-up returns with passive activities, tax years 2021 to 2025.

Every rental and K-1 answers the questions a return with a passive loss asks;
a test that is about an answer passes its own.
"""
import tempfile
import unittest
from pathlib import Path

from tenforty.models import (
    EntityType, RentalProperty, Scenario, ScheduleK1, TaxReturnConfig, W2,
)
from tenforty.orchestrator import ReturnOrchestrator
from tests.helpers import (
    NO_SPECIAL_RATE_K1_GAIN, SPREADSHEETS_DIR, scope_out_attestation_defaults,
)

YEARS = (2021, 2022, 2023, 2024, 2025)
LIMITED = "limitation is computed but not applied"

_K1_ANSWERS = (
    "acknowledges_qbi_below_threshold", "acknowledges_unlimited_at_risk",
    "basis_tracked_externally", "acknowledges_no_partnership_se_earnings",
    "acknowledges_no_section_1231_gain", "acknowledges_no_more_than_four_k1s",
    "acknowledges_no_k1_credits", "acknowledges_no_section_179",
    "acknowledges_no_estate_trust_k1",
)


def rental(name="Rental One", net=0, **fields) -> RentalProperty:
    return RentalProperty(**{
        "address": name, "property_type": 1, "fair_rental_days": 365,
        "personal_use_days": 0, "rents_received": 40_000.0,
        "taxes": 40_000.0 - net, "actively_participated": True,
        "materially_participated_as_real_estate_professional": False,
        **fields})


def k1(name="Trading LP", *, materially=False, **amounts) -> ScheduleK1:
    if "net_rental_real_estate" in amounts and not materially:
        amounts.setdefault("actively_participated", True)
    return ScheduleK1(
        entity_name=name, entity_ein="00-0000000",
        entity_type=EntityType.PARTNERSHIP, material_participation=materially,
        **NO_SPECIAL_RATE_K1_GAIN, **amounts)


def passive(*rentals, k1s=(), wages=62_000.0, year=2025,
            **config) -> Scenario:
    return Scenario(
        config=TaxReturnConfig(**{
            "year": year, "filing_status": "single",
            "birthdate": "1990-06-15", "state": "TX",
            "digital_assets": False, "first_name": "Ada",
            "last_name": "Sample", "ssn": "000-00-0000",
            "acknowledges_no_source_documents": True,
            **scope_out_attestation_defaults(),
            **dict.fromkeys(_K1_ANSWERS, True), **config}),
        w2s=[W2(employer="Acme Corp", wages=wages,
                federal_tax_withheld=9_000, ss_wages=wages,
                ss_tax_withheld=min(wages, 100_000.0) * 0.062, medicare_wages=wages,
                medicare_tax_withheld=wages * 0.0145)],
        rental_properties=list(rentals), schedule_k1s=list(k1s))


class PassiveCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(SPREADSHEETS_DIR, self.tmp / "work")

    def refusal(self, scenario, kind=NotImplementedError) -> str:
        with self.assertRaises(kind) as caught:
            self.orch.compute_federal(scenario)
        return str(caught.exception)

    def agi(self, scenario) -> int:
        return self.orch.compute_federal(scenario)["agi"]
