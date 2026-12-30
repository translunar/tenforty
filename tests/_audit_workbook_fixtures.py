"""Synthetic scenarios shared by the depreciation audit tests.

Every name, address and figure here is invented. The hand figures below are
table cell x basis, IRS-rounded:

  building   27.5-year, January 2019, basis 200,000
             2019: 3.485% = 6,970; 2020-2024: 3.636% = 7,272 each
             prior through 2024 = 6,970 + 5 x 7,272 = 43,330; 2025 = 7,272
  appliance  5-year half-year, 2023, basis 10,000
             2023: 20% = 2,000; 2024: 32% = 3,200; prior = 5,200
             2025: 19.2% = 1,920
  furniture  7-year half-year, placed 2025, basis 7,000
             2025: 14.29% = 1,000.3 -> 1,000

Form 4562 line 17 = 7,272 + 1,920 = 9,192; line 19c = 1,000; line 22 = 10,192;
Schedule E line 18 = 10,192.
"""
import dataclasses
from datetime import date

from tenforty.models import (
    DepreciableAsset, DepreciationOverride, RentalProperty, ScheduleCBusiness,
)
from tests.helpers import make_simple_scenario

YEAR = 2025
RENTAL_ADDRESS = "100 Example Street"

BUILDING = DepreciableAsset(
    description="Rental building", date_placed_in_service=date(2019, 1, 15),
    basis=200_000.0, recovery_class="27.5-year", prior_depreciation=43_330.0)
APPLIANCE = DepreciableAsset(
    description="Appliance set", date_placed_in_service=date(2023, 6, 1),
    basis=10_000.0, recovery_class="5-year", prior_depreciation=5_200.0,
    no_bonus_or_section_179_history=True, convention="half-year")
FURNITURE = DepreciableAsset(
    description="Furniture", date_placed_in_service=date(2025, 3, 10),
    basis=7_000.0, recovery_class="7-year",
    no_bonus_or_section_179_history=True)

# A building near the end of its schedule: 27.5-year, March 1998, basis
# 100,000. Table A-6, month 3: year 1 2.879% = 2,879; years 2-9 3.636% =
# 3,636 each (29,088); years 10-27 alternate 3.637% / 3.636% = nine of 3,637
# and nine of 3,636 (65,457); prior through 2024 = 97,424. 2025 is year 28:
# 2.576% = 2,576, which takes the total to exactly 100,000.
OLD_BUILDING = DepreciableAsset(
    description="Old building", date_placed_in_service=date(1998, 3, 2),
    basis=100_000.0, recovery_class="27.5-year", prior_depreciation=97_424.0)
OLD_BUILDING_2025 = 2_576

LINE_17 = 9_192
LINE_19C = 1_000
LINE_22 = 10_192
SCH_E_LINE_18 = 10_192


def scenario(*, rental_assets=(BUILDING, APPLIANCE, FURNITURE),
             business_assets=None, rental_override=None,
             rental_stated=0.0, year: int = YEAR, form_3115=None):
    """A single filer with one rental (and, when ``business_assets`` is
    given, one Schedule C business)."""
    base = make_simple_scenario()
    config = dataclasses.replace(
        base.config, year=year, first_name="Test", last_name="Filer",
        ssn="000-00-0000", acknowledges_no_source_documents=True)
    businesses = []
    if business_assets is not None:
        businesses = [ScheduleCBusiness(
            description="Consulting", business_code="541990",
            gross_receipts=50_000.0,
            depreciable_assets=tuple(business_assets),
            material_participation=True)]
    return dataclasses.replace(
        base, config=config, acknowledges_no_listed_property=True,
        form_3115=form_3115,
        rental_properties=[RentalProperty(
            address=RENTAL_ADDRESS, property_type=1,
            fair_rental_days=365, personal_use_days=0,
            rents_received=24_000.0,
            depreciation=rental_stated,
            acknowledges_depreciation_stated_outside_macrs=bool(rental_stated),
            depreciation_override=rental_override,
            depreciable_assets=list(rental_assets))],
        schedule_c_businesses=businesses)


def equipment(basis: float, month: int,
              description: str = "Equipment") -> DepreciableAsset:
    """5-year personal property placed in ``month`` of the return year."""
    return DepreciableAsset(
        description=description, date_placed_in_service=date(YEAR, month, 15),
        basis=basis, recovery_class="5-year",
        no_bonus_or_section_179_history=True)


def business(*assets, stated: float = 0.0, description: str = "Consulting",
             gross_receipts: float = 50_000.0) -> ScheduleCBusiness:
    """A Schedule C business listing ``assets``, or stating its depreciation
    as one figure (``stated``), or neither."""
    return ScheduleCBusiness(
        description=description, business_code="541990",
        gross_receipts=gross_receipts, depreciation=stated,
        acknowledges_depreciation_stated_outside_macrs=bool(stated),
        depreciable_assets=tuple(assets), material_participation=True)


def multi_scenario(*, rental_assets, businesses,
                   acknowledges_stated: bool | None = None):
    """The one rental of `scenario` beside any number of businesses."""
    return dataclasses.replace(
        scenario(rental_assets=rental_assets),
        schedule_c_businesses=list(businesses),
        acknowledges_no_personal_property_behind_stated_depreciation=(
            acknowledges_stated))


def override(amount: float, restates: float) -> DepreciationOverride:
    return DepreciationOverride(
        amount=amount, restates_engine_amount=restates, acknowledgment=True)
