"""Synthetic scenario battery for the penny-parity gate, generated per year.

Each builder takes the tax year and returns a single-filer Scenario whose
income is high enough to clear the EIC scope-gate, so _compute_1040_pipeline
routes to the native spine rather than the workbook. battery_for(year)
yields the same fifteen boundary scenarios for any supported year (plus a
2021-only twelfth, the ARPA unemployment-compensation special rule) —
adding a year adds zero code here.

All identities and amounts are fully synthetic — no real personal data.
"""
import datetime
import functools
from collections.abc import Callable

from tenforty.forms.f1040_spine import standard_deduction_for
from tenforty.forms.f8962 import tax_family_size
from tenforty.models import (
    FilingStatus,
    Form1095A,
    Form1095AMonth,
    Form1098,
    Form1099DIV,
    Form1099INT,
    Form1099B,
    RentalProperty,
    Scenario,
    ScheduleK1,
    TaxReturnConfig,
    W2,
)
from tenforty.params.federal import load as load_params
from tenforty.orchestrator import _SCHEDULE_1A_FIRST_YEAR
from tenforty.params import f8962 as f8962_params
from tests.helpers import hoh_facts, scope_out_attestation_defaults


def _battery_config(year: int, status: FilingStatus = FilingStatus.SINGLE,
                   **overrides) -> TaxReturnConfig:
    """Battery config with all scope-out attestations set. MFJ adds a
    synthetic spouse (younger than the taxpayer, under any age condition).
    Head of household carries the shared valid ``head_of_household`` block
    unless the caller passes one (``head_of_household=None`` builds the
    block-less config the loader and the federal header refuse)."""
    defaults = scope_out_attestation_defaults()
    # prior_year_itemized=False so the state-refund tax-benefit-rule
    # short-circuits cleanly in all battery scenarios.
    defaults["prior_year_itemized"] = False
    # Emit-time source-document gate (Task 3): the battery's W-2s carry no
    # `pdf`, and this shared config feeds both compute-only AND full-emit
    # tests (the latter are oracle-tier and invisible to the fast suite) —
    # setting the attestation here is harmless for compute-only callers
    # (compute never consults the flag) and is what keeps the emit-path
    # battery tests from tripping the gate.
    defaults["acknowledges_no_source_documents"] = True
    # Answered so emit-path battery tests clear the 1040 digital-assets
    # refusal (compute never reads it).
    defaults["digital_assets"] = False
    defaults["has_foreign_trust"] = False
    if status is FilingStatus.MARRIED_FILING_JOINTLY:
        defaults.update(
            spouse_first_name="Example",
            spouse_last_name="Spouse",
            spouse_ssn="000-00-0002",
            spouse_birthdate="1987-06-15",
        )
    # Contract: a head-of-household row gets a valid block unless the caller
    # passes `head_of_household` explicitly; DELIBERATE absence is spelled
    # `head_of_household=None` at the call site.
    if status == FilingStatus.HEAD_OF_HOUSEHOLD:
        defaults["head_of_household"] = hoh_facts(year)
    merged = {**defaults, **overrides}
    return TaxReturnConfig(
        year=year,
        filing_status=status.value,
        birthdate="1985-03-01",
        state="CA",
        first_name="Example",
        last_name="Filer",
        ssn="000-00-0000",
        **merged,
    )


def _w2(year: int, employer: str, wages: float, federal_tax_withheld: float,
        state_tax_withheld: float | None = None,
        owner: str | None = None) -> W2:
    """Year-correct synthetic W-2: SS wages capped at the year's OASDI wage
    base, SS/Medicare withholding derived at the statutory rates so the
    fixture can't drift from the year it claims to model."""
    base = float(load_params(year).ss_wage_base)
    ss_wages = min(wages, base)
    extra = ({"state_tax_withheld": state_tax_withheld}
             if state_tax_withheld is not None else {})
    return W2(
        employer=employer,
        wages=wages,
        federal_tax_withheld=federal_tax_withheld,
        ss_wages=ss_wages,
        ss_tax_withheld=round(ss_wages * 0.062, 2),
        medicare_wages=wages,
        medicare_tax_withheld=round(wages * 0.0145, 2),
        owner=owner,
        **extra,
    )


def build_canonical_wage_investment_rental(year: int) -> Scenario:
    """Canonical shape: wages + interest + qualified dividends + LTCG + rental.

    Income ~$195,000. Exercises:
    - Sch B interest (< threshold, but present)
    - QDCGT with both 0% and 15% bands active
    - Rental property flowing through Sch E → Sch 1 → AGI
    - Standard deduction (no itemizing)
    - No Additional Medicare (wages below $200k)
    """
    return Scenario(
        config=_battery_config(year),
        w2s=[
            _w2(year, employer="Synthetic Employer A", wages=150_000.0,
                federal_tax_withheld=28_000.0),
        ],
        form1099_int=[
            Form1099INT(payer="Synthetic Bank", interest=2_000.0),
        ],
        form1099_div=[
            Form1099DIV(
                payer="Synthetic Brokerage",
                ordinary_dividends=5_000.0,
                qualified_dividends=4_000.0,
            ),
        ],
        form1099_b=[
            Form1099B(
                broker="Synthetic Broker",
                description="Synthetic Stock Fund",
                date_acquired="2022-01-15",
                date_sold=f"{year}-06-01",
                proceeds=20_000.0,
                cost_basis=14_000.0,
                short_term=False,
                basis_reported_to_irs=True,
            ),
        ],
        rental_properties=[
            RentalProperty(
                address="100 Synthetic Ave",
                property_type=1,
                fair_rental_days=365,
                personal_use_days=0,
                rents_received=18_000.0,
                mortgage_interest=7_000.0,
                taxes=2_500.0,
                depreciation=4_500.0,
                acknowledges_depreciation_stated_outside_macrs=True,
                actively_participated=True,
                materially_participated_as_real_estate_professional=False,
            ),
        ],
    )


def build_qdcgt_15_to_20_boundary(year: int) -> Scenario:
    """QDCGT 15% → 20% boundary: taxable income above the year's single-filer
    QDCGT 15%→20% breakpoint.

    Wages $500k + $50k LTCG + $20k qualified dividends pushes preferential
    income into the 20% band. Exercises the 20% QDCGT slice.
    """
    return Scenario(
        config=_battery_config(year),
        w2s=[
            _w2(year, employer="Synthetic Employer B", wages=500_000.0,
                federal_tax_withheld=150_000.0),
        ],
        form1099_div=[
            Form1099DIV(
                payer="Synthetic Brokerage",
                ordinary_dividends=22_000.0,
                qualified_dividends=20_000.0,
            ),
        ],
        form1099_b=[
            Form1099B(
                broker="Synthetic Broker",
                description="Synthetic Index Fund",
                date_acquired="2021-03-10",
                date_sold=f"{year}-09-15",
                proceeds=80_000.0,
                cost_basis=30_000.0,
                short_term=False,
                basis_reported_to_irs=True,
            ),
        ],
    )


def build_net_short_term_gain_with_ltcg_and_qualdiv(year: int) -> Scenario:
    """Net SHORT-term capital gain alongside net LONG-term gain and
    qualified dividends -- the shape that exposed bug #10 (found
    2026-07-18): the QDCGT worksheet's preferential base must be capped at
    Sch D line 15 (net LTCG), NOT line 16 (net ST + LT), so a net ST gain
    stays ORDINARY income rather than getting the 0/15/20% preferential
    rate. No prior battery scenario mixed a net ST gain with LTCG/qualified
    dividends in the same return, so the workbook-vs-native parity gate
    never exercised this branch -- this scenario closes that hole.

    Wages $130k (clears the EIC gate) + a short-term lot (gain $6,000) +
    a long-term lot (gain $15,000) + $5,000 qualified dividends (of $6,000
    ordinary). Both Sch D line 7 (net ST) and line 15 (net LT) are
    individually positive and material at once -- the exact shape the
    QDCGT worksheet must split correctly.
    """
    return Scenario(
        config=_battery_config(year),
        w2s=[
            _w2(year, employer="Synthetic Employer I", wages=130_000.0,
                federal_tax_withheld=22_000.0),
        ],
        form1099_div=[
            Form1099DIV(
                payer="Synthetic Brokerage",
                ordinary_dividends=6_000.0,
                qualified_dividends=5_000.0,
            ),
        ],
        form1099_b=[
            Form1099B(
                broker="Synthetic Broker",
                description="Synthetic Short-Term Lot",
                date_acquired=f"{year}-02-01",
                date_sold=f"{year}-08-01",
                proceeds=21_000.0,
                cost_basis=15_000.0,
                short_term=True,
                basis_reported_to_irs=True,
            ),
            Form1099B(
                broker="Synthetic Broker",
                description="Synthetic Long-Term Lot",
                date_acquired=f"{year - 2}-04-01",
                date_sold=f"{year}-09-01",
                proceeds=55_000.0,
                cost_basis=40_000.0,
                short_term=False,
                basis_reported_to_irs=True,
            ),
        ],
    )


def build_capital_loss_over_cap(year: int) -> Scenario:
    """Net capital LOSS materially LARGER than the IRC §1211(b) limit — the
    BINDING case for `capital_loss_limit`.

    A single long-term lot sold at a $50,000 loss (proceeds $20,000 against
    a $70,000 basis) against wages of $130,000. Sch D line 16 is therefore
    about -$50,000, more than sixteen times the $3,000 single-filer cap, so
    the limitation binds by a wide margin rather than by a rounding hair: a
    cap that silently stopped applying would move taxable income by $47,000,
    not by pennies.

    Wages $130,000 clear every year's EIC ceiling, so the return routes to
    the native spine. Once the cap is honored, taxable income lands near
    $112,000-$114,000 depending on the year's standard deduction — above the
    $100,000 tax-table cutoff, where the rate schedule and the published
    table coincide (see build_zero_tax_refund for why that matters).

    NOTE: nothing consumes `capital_loss_limit` yet — the Sch D line-21 cap
    and its transfer to Form 1040 line 7 land in later commits. Until then
    this scenario carries the shape but the spine still deducts the loss in
    full; that ordering is deliberate.
    """
    return Scenario(
        config=_battery_config(year),
        w2s=[
            _w2(year, employer="Synthetic Employer J", wages=130_000.0,
                federal_tax_withheld=24_000.0),
        ],
        form1099_b=[
            Form1099B(
                broker="Synthetic Broker",
                description="Synthetic Loss Lot",
                date_acquired=f"{year - 3}-04-01",
                date_sold=f"{year}-07-01",
                proceeds=20_000.0,
                cost_basis=70_000.0,
                short_term=False,
                basis_reported_to_irs=True,
            ),
        ],
    )


def build_qbi_threshold_boundary(year: int) -> Scenario:
    """QBI threshold boundary: income near the year's single-filer QBI
    phase-out threshold.

    Wages $180k + rental income of ~$10k brings total near QBI threshold.
    acknowledges_qbi_below_threshold=True because no K-1 QBI is present and
    the scenario has no QBI-generating pass-through — this attestation just
    affirms no 8995-A computation is needed.
    """
    return Scenario(
        config=_battery_config(year, acknowledges_qbi_below_threshold=True),
        w2s=[
            _w2(year, employer="Synthetic Employer C", wages=180_000.0,
                federal_tax_withheld=38_000.0),
        ],
        form1099_int=[
            Form1099INT(payer="Synthetic Bank", interest=3_000.0),
        ],
        rental_properties=[
            RentalProperty(
                address="200 Synthetic Blvd",
                property_type=1,
                fair_rental_days=365,
                personal_use_days=0,
                rents_received=20_000.0,
                mortgage_interest=8_000.0,
                taxes=3_000.0,
                depreciation=5_000.0,
                acknowledges_depreciation_stated_outside_macrs=True,
                actively_participated=True,
                materially_participated_as_real_estate_professional=False,
            ),
        ],
    )


def build_qbi_k1_deduction(year: int) -> Scenario:
    """QBI deduction ACTIVE: single filer whose S-corp K-1 qualified business
    income produces a nonzero Section 199A (Form 8995) deduction.

    Distinct from qbi_threshold_boundary (which has NO K-1 and just attests
    below-threshold): here wages $80k + $20k K-1 QBI put AGI ~$100k — well
    clear of the EIC ceiling so the return stays on the native spine
    (see _scenario_in_spine_scope), yet taxable income (~$86k) is far below
    the lowest single-filer QBI threshold ($164,900, 2021), so the deduction
    is a clean 20% with no phase-in / W-2-wage-limitation complexity in any
    supported year. The parity gate proves the exact figure native-vs-oracle;
    this fixture only guarantees QBI is materially present.
    """
    return Scenario(
        config=_battery_config(
            year,
            acknowledges_qbi_below_threshold=True,
            acknowledges_unlimited_at_risk=True,
            basis_tracked_externally=True,
            acknowledges_no_partnership_se_earnings=True,
            acknowledges_no_section_1231_gain=True,
            acknowledges_no_more_than_four_k1s=True,
            acknowledges_no_k1_credits=True,
            acknowledges_no_section_179=True,
            acknowledges_no_estate_trust_k1=True,
            prior_year_itemized=False,
        ),
        w2s=[
            _w2(year, employer="Synthetic Employer QBI", wages=80_000.0,
                federal_tax_withheld=12_000.0),
        ],
        schedule_k1s=[ScheduleK1(
            entity_name="Synthetic S-Corp QBI Inc", entity_ein="00-0000000",
            entity_type="s_corp", material_participation=True,
            ordinary_business_income=20_000.0, qbi_amount=20_000.0,
        )],
    )


def build_addl_medicare_boundary(year: int) -> Scenario:
    """Additional Medicare Tax boundary: wages $210,000 > $200,000 threshold.

    The $10,000 excess × 0.9% = $90 Additional Medicare Tax on Form 8959.
    Exercises the f8959 line 18 flow.

    Wages-only (no investment income) to keep this scenario a clean isolation
    of the Additional-Medicare branch. NIIT does not enter here because Form
    8960 line 16 is the SMALLER of net investment income and the MAGI excess,
    and this filer's net investment income is zero — NOT because Form 8960 is
    unmodeled on both sides, which is what this docstring used to say and is
    false. The vendor workbook computes NIIT (an `8960` sheet and four named
    ranges in all five years, self-arming off MAGI); the native spine does
    not. That asymmetry is ticket (s). See the `overpaid` comment in
    `tenforty/forms/f1040_spine.py` for why the parity battery is green
    anyway, including for qdcgt_15_to_20_boundary, which DOES carry investment
    income above the threshold.
    """
    return Scenario(
        config=_battery_config(year),
        w2s=[
            _w2(year, employer="Synthetic Employer D", wages=210_000.0,
                federal_tax_withheld=48_000.0),
        ],
    )


def build_zero_tax_refund(year: int) -> Scenario:
    """Over-withheld scenario: large withholding relative to tax → refund.

    Wages $130,000 (clears the EIC gate), modest interest. Taxable income =
    $130,500 − standard deduction is above the IRS $100,000 tax-table
    cutoff. Above $100k the IRS uses the rate schedule directly (no
    $50-bracket rounding), so the native spine's continuous formula agrees
    with the workbook. Below $100k taxable income the IRS publishes a
    discrete tax table (midpoint-of-$50-bracket) that the workbook uses;
    using the continuous rate schedule produces a $6 difference for that
    range. Keeping taxable income above $100k avoids that discrepancy
    without implementing the full tax table here.

    Withholding ($30,000) exceeds expected tax (~$22k) → refund scenario.
    """
    return Scenario(
        config=_battery_config(year),
        w2s=[
            _w2(year, employer="Synthetic Employer E", wages=130_000.0,
                federal_tax_withheld=30_000.0),
        ],
        form1099_int=[
            Form1099INT(payer="Synthetic Bank", interest=500.0),
        ],
    )


def build_owes_tax(year: int) -> Scenario:
    """Under-withheld scenario: withholding well below tax liability → owes.

    Wages $130k + LTCG $25k + qualified divs $8k. Withholding $15,000 is
    deliberately low relative to the expected tax (~$30k+) → amount owed.
    """
    return Scenario(
        config=_battery_config(year),
        w2s=[
            _w2(year, employer="Synthetic Employer F", wages=130_000.0,
                federal_tax_withheld=15_000.0),
        ],
        form1099_div=[
            Form1099DIV(
                payer="Synthetic Brokerage",
                ordinary_dividends=9_000.0,
                qualified_dividends=8_000.0,
            ),
        ],
        form1099_b=[
            Form1099B(
                broker="Synthetic Broker",
                description="Synthetic Growth Fund",
                date_acquired="2020-05-20",
                date_sold=f"{year}-11-10",
                proceeds=45_000.0,
                cost_basis=20_000.0,
                short_term=False,
                basis_reported_to_irs=True,
            ),
        ],
    )


def build_tax_table_band(year: int) -> Scenario:
    """Taxable income inside the Tax Table's range (< $100k).

    Wages $90,000 (clears every EIC ceiling) minus the standard deduction
    lands taxable income around $75k — squarely in table territory. The
    workbook reads the same published table, so parity here proves the
    spine's table lookup end-to-end (the other scenarios deliberately sit
    above $100k, where table and schedule coincide).
    """
    return Scenario(
        config=_battery_config(year),
        w2s=[_w2(year, employer="Synthetic Employer H", wages=90_000.0,
                 federal_tax_withheld=16_000.0)],
        form1099_int=[Form1099INT(payer="Synthetic Bank", interest=1_000.0)],
    )


def build_itemizer_with_w2_state_tax(year: int) -> Scenario:
    """Single itemizer whose Schedule A SALT includes W-2 box 17 state tax.

    Exercises the Sch A line 5a state-income-tax path, which is sourced from
    W-2 box 17 (`state_tax_withheld`), NOT from itemized_deductions. Mortgage
    interest + property tax (carried on Form 1098) push the itemized total
    above the standard deduction in both years, so the divergence binds on
    total_deductions / taxable_income as well as the Sch A keys.

    Inputs reach BOTH paths through channels each reads identically:
      - mortgage_interest + property_tax via form1098s (native bridges these
        into itemized_deductions; the flattener feeds them to the workbook);
      - state income tax via W-2 box 17 (the workbook's Sch A line 5a source).

    2025 SALT (cap $40k, under phaseout): line 5d = 9,000 + 6,000 = 15,000,
    line 5e = 15,000 (under cap); line 17 = 20,000 mortgage + 15,000 = 35,000.
    2024 SALT (flat cap $10k): line 5d = 15,000, line 5e = 10,000 (capped);
    line 17 = 20,000 + 10,000 = 30,000. Both clear the standard deduction.

    EIC gate: wages $150k >> the no-child EIC ceiling → routes native.
    """
    return Scenario(
        config=_battery_config(year),
        w2s=[
            _w2(year, employer="Synthetic Employer G", wages=150_000.0,
                federal_tax_withheld=28_000.0, state_tax_withheld=9_000.0),
        ],
        form1098s=[
            Form1098(
                lender="Synthetic Mortgage Co",
                mortgage_interest=20_000.0,
                property_tax=6_000.0,
            ),
        ],
    )


def build_wage_with_estimated_payments(year: int) -> Scenario:
    """Existing wage shape + a nonzero verbatim estimated tax payment (line
    26). Exercises the estimated-payments channel end-to-end through
    total_payments: native spine reads config.estimated_tax_payments
    directly, the workbook reads the EstimatedTaxPayments named range via
    the flattener's conditional emission.
    """
    return Scenario(
        config=_battery_config(year, estimated_tax_payments=8_000.0),
        w2s=[
            _w2(year, employer="Synthetic Employer A", wages=90_000.0,
                federal_tax_withheld=9_000.0),
        ],
    )


def _ptc_months(
    by_month: dict[int, tuple[float, float, float]],
) -> tuple[Form1095AMonth, ...]:
    """Build the 12-entry Form1095AMonth block. `by_month` maps 1-indexed
    month numbers to (premium, slcsp, aptc); months not given are
    all-zero — the correct workbook input for an uncovered month."""
    return tuple(
        Form1095AMonth(*by_month[n]) if n in by_month else Form1095AMonth()
        for n in range(1, 13)
    )


def _ptc_net_credit_months() -> tuple[Form1095AMonth, ...]:
    """build_ptc_net_credit's coverage block (see its docstring for why
    December's premium differs)."""
    by_month = {n: (600.0, 550.0, 300.0) for n in range(1, 13)}
    by_month[12] = (601.0, 550.0, 300.0)  # annual-ineligible; see docstring
    return _ptc_months(by_month)


def build_ptc_net_credit(year: int) -> Scenario:
    """PTC entitlement exceeds APTC received → net credit (Form 8962 line
    26 > 0). Wages = 2.50x the year's FPL (household size 1), landing
    household income in the 200-300% FPL band. Full-year coverage,
    premium/SLCSP/APTC steady at $600/$550/$300 a month — the $300 APTC
    under-collects relative to the entitled credit at that FPL%, so line
    26 (net PTC) is positive and line 29 (repayment) is 0.

    ONE month's enrollment premium (December) is $601, not $600, ON PURPOSE:
    it makes the scenario annual-INELIGIBLE (column A not identical every
    month), so the native spine and the vendor workbook both compute the
    MONTHLY method. Adjudicated 2026-10-04: i8962 (2024) Line 10 MANDATES the
    annual calculation when all 12 months are identical, the native spine
    follows that, and the vendor workbook computes monthly regardless
    (non-conforming) -- a $4-class rounding divergence. Parity must keep
    testing the monthly arithmetic where the workbook lives; the annual
    path is covered by the hand-coded f8962 oracle battery (re-baselined
    2026-10-03). Do NOT "clean up" to identical months --
    tests/test_spine_battery_parameterization.py pins this.
    """
    fpl = f8962_params.load(year).fpl_48_by_family_size[1]
    wages = round(2.50 * fpl)
    months = _ptc_net_credit_months()
    return Scenario(
        config=_battery_config(year),
        w2s=[
            _w2(year, employer="Synthetic Employer PTC1", wages=float(wages),
                federal_tax_withheld=round(wages * 0.12)),
        ],
        form_1095a=Form1095A(months=months),
        # Net PTC > 0: emitted for review with the Schedule 3 gap.
        acknowledges_schedule_3_not_produced=True,
    )


def build_ptc_capped_repayment(year: int) -> Scenario:
    """Excess APTC repayment hits the 200-300% FPL band's statutory cap
    (Form 8962 line 28/29), rather than repaying the full excess. Same
    wages/FPL-band as ptc_net_credit (2.50x FPL, single filer), but
    APTC is bumped to $550/mo (matching SLCSP) so the taxpayer received
    more subsidy than they were entitled to — the repayment limitation
    caps the amount owed back instead of it being dollar-for-dollar.
    """
    fpl = f8962_params.load(year).fpl_48_by_family_size[1]
    wages = round(2.50 * fpl)
    months = _ptc_months({n: (600.0, 550.0, 550.0) for n in range(1, 13)})
    return Scenario(
        config=_battery_config(year),
        w2s=[
            _w2(year, employer="Synthetic Employer PTC2", wages=float(wages),
                federal_tax_withheld=round(wages * 0.12)),
        ],
        form_1095a=Form1095A(months=months),
    )


def build_ptc_partial_year_401(year: int) -> Scenario:
    """Household income lands over the 400%-FPL boundary (Form 8962 line 5
    == 401 in every supported year) AND coverage is partial-year (Aug-Dec
    only; Jan-Jul carry all-zero premium/SLCSP/APTC — the correct
    workbook input for uncovered months). Wages = 4.50x the year's FPL.
    Exercises both the 400%-boundary line-5 rule and the partial-year
    monthly-row shape in the same scenario.
    """
    fpl = f8962_params.load(year).fpl_48_by_family_size[1]
    wages = round(4.50 * fpl)
    months = _ptc_months({n: (600.0, 550.0, 550.0) for n in range(8, 13)})
    return Scenario(
        config=_battery_config(year),
        w2s=[
            _w2(year, employer="Synthetic Employer PTC3", wages=float(wages),
                federal_tax_withheld=round(wages * 0.15)),
        ],
        form_1095a=Form1095A(months=months),
    )


def build_ptc_2021_ui_flat133(year: int) -> Scenario:
    """2021-only ARPA unemployment-compensation special rule: a filer who
    received unemployment compensation during 2021 has Form 8962 line 5
    set flat to 133, bypassing the normal FPL% computation. Wages = 3.00x
    the year's FPL (which would otherwise land well inside the normal
    200-300% band) with full-year coverage and $0 APTC, so the scenario
    clearly demonstrates the flat-133 override rather than coincidentally
    landing there anyway.
    """
    assert year == 2021, "the 2021 UI flat-133 rule only applies in 2021"
    fpl = f8962_params.load(year).fpl_48_by_family_size[1]
    wages = round(3.00 * fpl)
    months = _ptc_months({n: (600.0, 550.0, 0.0) for n in range(1, 13)})
    return Scenario(
        config=_battery_config(year),
        w2s=[
            _w2(year, employer="Synthetic Employer PTC4", wages=float(wages),
                federal_tax_withheld=round(wages * 0.10)),
        ],
        form_1095a=Form1095A(months=months, received_unemployment_2021=True),
        # Net PTC > 0: emitted for review with the Schedule 3 gap.
        acknowledges_schedule_3_not_produced=True,
    )


def build_charitable_nonitemizer_2021(year: int) -> Scenario:
    """2021-only line 12b: the CARES/CAA above-the-line cash-charitable
    deduction for NON-ITEMIZERS. Single filer, standard deduction (no
    itemized_deductions), a round $250 contribution (under the $300
    single-filer cap) — the only load-survivable combination (single +
    standard-deduction + amount <= cap; non-single, itemizing, and
    over-cap are all refused at load).
    """
    assert year == 2021, "line-12b non-itemizer charitable is 2021-only"
    return Scenario(
        config=_battery_config(year, charitable_cash_nonitemizer=250.0),
        w2s=[
            _w2(year, employer="Synthetic Employer A", wages=60_000.0,
                federal_tax_withheld=6_000.0),
        ],
    )


def _mortgage_insurance(year: int, steps_over: float) -> Scenario:
    """A single itemizer with 2021-only line 8d premiums, whose AGI is that
    many phaseout steps above the start."""
    assert year == 2021, "the line 8d deduction is 2021-only"
    view = _status_view(year, FilingStatus.SINGLE)
    wages = (view.mortgage_insurance_phaseout_start
             + steps_over * view.mortgage_insurance_phaseout_step)
    return Scenario(
        config=_battery_config(year),
        w2s=[_w2(year, employer="Synthetic Employer M", wages=wages,
                 federal_tax_withheld=_withholding(view, wages))],
        form1098s=[Form1098(
            lender="Synthetic Mortgage Co", mortgage_interest=20_000.0,
            mortgage_insurance_premiums=1_500.0)],
        mortgage_insurance_premiums_qualify=True,
    )


def build_mortgage_insurance_full(year: int) -> Scenario:
    return _mortgage_insurance(year, -5)


def build_mortgage_insurance_reduced(year: int) -> Scenario:
    # Two and a half steps over counts as three.
    return _mortgage_insurance(year, 2.5)


# ---------------------------------------------------------------------------
# Non-single (MFJ / HoH) battery rows: the six R-battery-n kinds.
#
# Every dollar amount below is a dimensionless multiple of a field read off
# load_params(year).for_status(status) (or, for PTC, the year's FPL table) —
# no amount is written down, so a params column is the only thing that moves
# a row. A year/status whose column is missing fails closed with
# UnsupportedStatusError when the row is built.
# ---------------------------------------------------------------------------


def _status_view(year: int, status: FilingStatus):
    return load_params(year).for_status(status)


def _withholding(view, wages: float) -> float:
    """Federal withholding at the status's second-bracket rate: plausible,
    and derived rather than written down."""
    return float(round(wages * view.ordinary_brackets[1][1]))


def _status_w2s(year: int, status: FilingStatus, employer: str,
                wages: float, *,
                state_tax_withheld: float | None = None) -> list[W2]:
    """The return's W-2s. MFJ splits wages (and withholding) evenly across a
    taxpayer W-2 and a spouse W-2, `owner` set on each (R-excess-ss), and
    refuses a split that would put either owner over the wage base — the
    per-owner excess-SS guard must not trip on a battery row. Other
    statuses get one W-2 with `owner` left unset."""
    view = _status_view(year, status)
    fed = _withholding(view, wages)
    if status is not FilingStatus.MARRIED_FILING_JOINTLY:
        return [_w2(year, employer=employer, wages=wages,
                    federal_tax_withheld=fed,
                    state_tax_withheld=state_tax_withheld)]
    base = load_params(year).ss_wage_base
    halves = ((float(round(wages / 2)), "taxpayer"),
              (wages - float(round(wages / 2)), "spouse"))
    if any(w > base for w, _ in halves):
        raise ValueError(
            f"MFJ battery W-2 split {[w for w, _ in halves]} puts an owner "
            f"over the {year} wage base; lower the row's wage level")
    fed_tp = float(round(fed / 2))
    st_tp = (float(round(state_tax_withheld / 2))
             if state_tax_withheld is not None else None)
    return [
        _w2(year, employer=f"{employer} ({owner})", wages=w,
            federal_tax_withheld=fed_tp if owner == "taxpayer" else fed - fed_tp,
            state_tax_withheld=(
                None if st_tp is None else
                st_tp if owner == "taxpayer" else state_tax_withheld - st_tp),
            owner=owner)
        for w, owner in halves
    ]


def build_wages_only(year: int, status: FilingStatus) -> Scenario:
    """Wages only, taxable income at the midpoint of the status's 22%
    bracket (between ordinary_brackets[1] and [2] upper bounds): the
    standard deduction and the rate schedule, nothing else."""
    view = _status_view(year, status)
    lo, hi = view.ordinary_brackets[1][0], view.ordinary_brackets[2][0]
    wages = float(view.standard_deduction + round((lo + hi) / 2))
    return Scenario(
        config=_battery_config(year, status),
        w2s=_status_w2s(year, status, "Synthetic Employer W", wages),
    )


def build_investments_qdcgt(year: int, status: FilingStatus) -> Scenario:
    """Wages + interest + qualified dividends + LTCG with BOTH the 0% and
    15% QDCGT bands active: ordinary taxable income is half the status's
    0%-band top, preferential income equals that top, so taxable income
    (1.5x the top) straddles the 0%→15% breakpoint."""
    view = _status_view(year, status)
    zero_top = view.qdcgt_breakpoints[0]
    interest = float(round(zero_top / 20))
    qualified = float(round(zero_top / 4))
    ltcg = float(zero_top) - qualified
    wages = float(view.standard_deduction + round(zero_top / 2)) - interest
    return Scenario(
        config=_battery_config(year, status),
        w2s=_status_w2s(year, status, "Synthetic Employer Q", wages),
        form1099_int=[Form1099INT(payer="Synthetic Bank", interest=interest)],
        form1099_div=[Form1099DIV(
            payer="Synthetic Brokerage",
            ordinary_dividends=qualified,
            qualified_dividends=qualified,
        )],
        form1099_b=[Form1099B(
            broker="Synthetic Broker",
            description="Synthetic Index Fund",
            date_acquired=f"{year - 2}-04-01",
            date_sold=f"{year}-09-01",
            proceeds=2 * ltcg,
            cost_basis=ltcg,
            short_term=False,
            basis_reported_to_irs=True,
        )],
    )


def build_qbi_k1(year: int, status: FilingStatus) -> Scenario:
    """S-corp K-1 QBI producing a nonzero Form 8995 deduction: QBI is a
    quarter of the status's qbi_threshold and taxable income before the
    QBI deduction is three quarters of it — the simple path, near enough
    the threshold that the status's column is what decides it."""
    view = _status_view(year, status)
    threshold = view.qbi_threshold
    qbi = float(round(threshold / 4))
    wages = float(view.standard_deduction + round(threshold * 3 / 4)) - qbi
    return Scenario(
        config=_battery_config(
            year, status,
            acknowledges_qbi_below_threshold=True,
            acknowledges_unlimited_at_risk=True,
            basis_tracked_externally=True,
            acknowledges_no_partnership_se_earnings=True,
            acknowledges_no_section_1231_gain=True,
            acknowledges_no_more_than_four_k1s=True,
            acknowledges_no_k1_credits=True,
            acknowledges_no_section_179=True,
            acknowledges_no_estate_trust_k1=True,
        ),
        w2s=_status_w2s(year, status, "Synthetic Employer K", wages),
        schedule_k1s=[ScheduleK1(
            entity_name="Synthetic S-Corp QBI Inc", entity_ein="00-0000000",
            entity_type="s_corp", material_participation=True,
            ordinary_business_income=qbi, qbi_amount=qbi,
        )],
    )


def build_itemized_salt_at_cap(year: int, status: FilingStatus) -> Scenario:
    """Itemizer whose SALT (W-2 box 17 state tax + Form 1098 property tax)
    is 1.25x the status's salt_cap_starting, so the cap binds; mortgage
    interest equal to the standard deduction makes itemizing win. Wages put
    taxable income at the top of the status's 22% bracket — under every
    year's SALT phaseout threshold (sch_a refuses above it)."""
    view = _status_view(year, status)
    cap = view.salt_cap_starting
    wages = float(view.standard_deduction + view.ordinary_brackets[2][0])
    return Scenario(
        config=_battery_config(year, status),
        w2s=_status_w2s(year, status, "Synthetic Employer S", wages,
                        state_tax_withheld=float(round(cap * 3 / 4))),
        form1098s=[Form1098(
            lender="Synthetic Mortgage Co",
            mortgage_interest=float(view.standard_deduction),
            property_tax=float(round(cap / 2)),
        )],
    )


def build_addl_medicare(year: int, status: FilingStatus) -> Scenario:
    """Medicare wages 5% over the status's addl_medicare_threshold, so Form
    8959 computes a nonzero Additional Medicare Tax. MFJ wages split across
    both spouses (each under the wage base); the threshold is joint."""
    view = _status_view(year, status)
    wages = float(round(view.addl_medicare_threshold * 21 / 20))
    return Scenario(
        config=_battery_config(year, status),
        w2s=_status_w2s(year, status, "Synthetic Employer M", wages),
    )


def build_ptc_reconciliation(year: int, status: FilingStatus) -> Scenario:
    """Form 1095-A reconciliation: the ptc_net_credit coverage block with
    wages at 2.50x the FPL for the return's tax-family size (Form 8962 line
    1, per tax_family_size). Head of household is a REFUSAL row (ruling
    R-hoh-ptc: tax_family_size raises for HoH); its wages use the
    filer-alone FPL only so the row is buildable — the refusal fires before
    any family size is read."""
    config = _battery_config(year, status)
    family_size = (1 if status is FilingStatus.HEAD_OF_HOUSEHOLD
                   else tax_family_size(config))
    fpl = f8962_params.load(year).fpl_48_by_family_size[family_size]
    wages = float(round(2.50 * fpl))
    return Scenario(
        config=config,
        w2s=_status_w2s(year, status, "Synthetic Employer P", wages),
        form_1095a=Form1095A(months=_ptc_net_credit_months()),
        # Net PTC > 0: emitted for review with the Schedule 3 gap.
        acknowledges_schedule_3_not_produced=True,
    )


def aged_rows_refuse(year: int) -> bool:
    """True for a year whose aged rows are REFUSAL rows: ruling R-senior-1a
    (Schedule 1-A, the seniors deduction, is unmodeled)."""
    return year >= _SCHEDULE_1A_FIRST_YEAR


def build_std_deduction_aged(year: int, status: FilingStatus) -> Scenario:
    """Aged filer(s): the taxpayer (and, on MFJ, the spouse) born the day
    before the year's ``aged_born_before`` cutoff, so every eligible Form
    1040 age box is checked. Wages put taxable income at the midpoint of
    the status's 22% bracket AFTER the aged standard deduction (the
    wages_only shape), clearing the EIC gate and every Schedule R limit.
    In a refusal year (``aged_rows_refuse``) the row refuses for Schedule
    1-A before any of that is computed."""
    born = (load_params(year).aged_born_before
            - datetime.timedelta(days=1)).isoformat()
    spouse = ({"spouse_birthdate": born}
              if status is FilingStatus.MARRIED_FILING_JOINTLY else {})
    config = _battery_config(year, status, **spouse)
    config.birthdate = born
    view = _status_view(year, status)
    lo, hi = view.ordinary_brackets[1][0], view.ordinary_brackets[2][0]
    wages = float(standard_deduction_for(config, load_params(year))
                  + round((lo + hi) / 2))
    return Scenario(
        config=config,
        w2s=_status_w2s(year, status, "Synthetic Employer Y", wages),
    )


# Aged-row kind per status (MFJ: both spouses aged).
_AGED_KIND: dict[FilingStatus, str] = {
    FilingStatus.SINGLE: "std_deduction_aged",
    FilingStatus.HEAD_OF_HOUSEHOLD: "std_deduction_aged",
    FilingStatus.MARRIED_FILING_JOINTLY: "std_deduction_both_aged",
}


def _aged_row(year: int, status: FilingStatus, suffix: str
              ) -> tuple[str, Callable[[], Scenario]]:
    kind = _AGED_KIND[status] + ("_refused" if aged_rows_refuse(year) else "")
    return (f"{kind}__{suffix}",
            functools.partial(build_std_deduction_aged, year, status))


_BUILDERS: list[tuple[str, Callable[[int], Scenario]]] = [
    ("canonical_wage_investment_rental", build_canonical_wage_investment_rental),
    ("qdcgt_15_to_20_boundary", build_qdcgt_15_to_20_boundary),
    ("net_short_term_gain_with_ltcg_and_qualdiv",
     build_net_short_term_gain_with_ltcg_and_qualdiv),
    ("capital_loss_over_cap", build_capital_loss_over_cap),
    ("qbi_threshold_boundary", build_qbi_threshold_boundary),
    ("qbi_k1_deduction", build_qbi_k1_deduction),
    ("addl_medicare_boundary", build_addl_medicare_boundary),
    ("zero_tax_refund", build_zero_tax_refund),
    ("owes_tax", build_owes_tax),
    ("tax_table_band", build_tax_table_band),
    ("itemizer_with_w2_state_tax", build_itemizer_with_w2_state_tax),
    ("ptc_net_credit", build_ptc_net_credit),
    ("ptc_capped_repayment", build_ptc_capped_repayment),
    ("ptc_partial_year_401", build_ptc_partial_year_401),
    ("wage_with_estimated_payments", build_wage_with_estimated_payments),
]

# 2021-only: the ARPA unemployment-compensation special rule (Form 8962
# line 5 flat-133 override) is meaningless outside 2021, so it is NOT in
# _BUILDERS — battery_for() splices it in only when year == 2021.
_YEAR_2021_ONLY_BUILDERS: list[tuple[str, Callable[[int], Scenario]]] = [
    ("ptc_2021_ui_flat133", build_ptc_2021_ui_flat133),
    ("charitable_nonitemizer_2021", build_charitable_nonitemizer_2021),
    ("mortgage_insurance_full__single", build_mortgage_insurance_full),
    ("mortgage_insurance_reduced__single", build_mortgage_insurance_reduced),
]


# The six kinds' builders, in REQUIRED_STATUS_SCENARIO_KINDS order.
_STATUS_KIND_BUILDERS: tuple[
        tuple[str, Callable[[int, FilingStatus], Scenario]], ...] = (
    ("wages_only", build_wages_only),
    ("investments_qdcgt", build_investments_qdcgt),
    ("qbi_k1", build_qbi_k1),
    ("itemized_salt_at_cap", build_itemized_salt_at_cap),
    ("addl_medicare", build_addl_medicare),
    ("ptc_reconciliation", build_ptc_reconciliation),
)

_STATUS_ROW_SUFFIX: dict[FilingStatus, str] = {
    FilingStatus.MARRIED_FILING_JOINTLY: "mfj",
    FilingStatus.HEAD_OF_HOUSEHOLD: "hoh",
}

# (status value, kind) -> the refusal-row kind that covers that cell. Ruling
# R-hoh-ptc: HoH + Form 1095-A refuses, so HoH's ptc_reconciliation cell is
# covered by a row that must refuse — for that cell only.
DECLARED_REFUSAL_CELLS: dict[tuple[str, str], str] = {
    (FilingStatus.HEAD_OF_HOUSEHOLD.value, "ptc_reconciliation"):
        "ptc_reconciliation_refused",
}


# Scenario kinds every declared NON-single (year, status) in
# years.NATIVE_SPINE_STATUSES must carry in its battery (ruling R-battery-n:
# the six spec §9 kinds). A battery entry's kind is its name prefix before
# `__`, e.g. `wages_only__mfj`. Enforced by
# tests/test_status_grid_gates.py::BatteryCompletenessGateTests.
REQUIRED_STATUS_SCENARIO_KINDS: tuple[str, ...] = (
    "wages_only",
    "investments_qdcgt",
    "qbi_k1",
    "itemized_salt_at_cap",
    "addl_medicare",
    "ptc_reconciliation",
)


def battery_for(
    year: int, status: FilingStatus = FilingStatus.SINGLE,
) -> list[tuple[str, Callable[[], Scenario]]]:
    """The parity battery for a (year, status): (name, zero-arg builder) pairs.

    SINGLE: every year gets the shared _BUILDERS set; 2021 additionally gets
    the 2021-only ARPA unemployment-compensation scenario; every year gets
    the aged single row (`std_deduction_aged__single`, or
    `std_deduction_aged_refused__single` in a refusal year -- the parity
    harness expects that row to refuse). MFJ / HoH: one
    `<kind>__mfj` / `<kind>__hoh` row per REQUIRED_STATUS_SCENARIO_KINDS
    kind, renamed to its DECLARED_REFUSAL_CELLS kind where that cell is a
    refusal, plus the aged row (`std_deduction_both_aged__mfj` /
    `std_deduction_aged__hoh`, `_refused` in a refusal year). Rows exist whether or not the (year, status) is declared in
    years.NATIVE_SPINE_STATUSES; building one for a year whose params lack
    the status's column raises UnsupportedStatusError. Other statuses: [].
    """
    if status != FilingStatus.SINGLE:
        suffix = _STATUS_ROW_SUFFIX.get(status)
        if suffix is None:
            return []
        return [
            (f"{DECLARED_REFUSAL_CELLS.get((status.value, kind), kind)}"
             f"__{suffix}", functools.partial(build, year, status))
            for kind, build in _STATUS_KIND_BUILDERS] + [
            _aged_row(year, status, suffix)]
    builders = _BUILDERS + (_YEAR_2021_ONLY_BUILDERS if year == 2021 else [])
    rows = [(name, functools.partial(build, year)) for name, build in builders]
    rows.append(_aged_row(year, FilingStatus.SINGLE, "single"))
    return rows
