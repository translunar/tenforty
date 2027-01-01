# tenforty

An open-source US federal + California individual income tax preparation tool. Compute returns, cross-check against independent oracles, fill IRS / FTB PDFs.

## Mission

Tax compliance is functionally mandatory in the US, but the tools to do it correctly are gatekept: paywalled commercial software, deliberately complex IRS forms, expensive professional preparers. The cost of compliance falls disproportionately on people without resources to navigate the system. The status quo is designed to extract from the lower and middle classes while favoring the wealthy.

tenforty is open-source, transparent, and verifiable. Anyone can audit the math. Anyone can run it. The same compute path that handles a complex multi-state return with K-1 pass-throughs handles a simple W-2 + standard-deduction return.

## How it works

Three orchestrator entry points, one per return type:

- **Federal 1040** (`compute_federal` / `run_full_return`) — a native Python spine computes single, married-filing-jointly and head-of-household returns for tax years 2021–2025, including the childless Earned Income Credit for 2022–2025 (single/MFJ). A 2021 return that may qualify for the EIC refuses (`eic_2021_not_modeled`); returns with dependents refuse at the dependents gate. Married-filing-separately and qualifying-surviving-spouse returns are refused before anything is calculated. The tests cross-check the native spine against a third-party Excel workbook ([incometaxspreadsheet.com](https://sites.google.com/view/incometaxspreadsheet/home)) driven through LibreOffice; no return is prepared with it.
- **Corporate 1120-S** (`compute_corporate` / `run_full_return`) — native Python compute (no third-party XLS exists for 1120-S); waterfalls synthesized K-1s into the federal 1040 pipeline.
- **California 540** (`run_full_california_return`) — native Python compute (no third-party XLS exists for CA); reads federal results downstream and applies state-specific divergences via Schedule CA (540).

Each form is cross-checked against an independent reference: either the third-party XLS (federal) or a hand-coded reference oracle on a separate git branch (1120-S, California). No single implementation is trusted in isolation.

Amended returns (Form 1040-X, CA Schedule X) are assembled by `run_amendment_packet` (Python API; there is no CLI subcommand for it).

For the structural picture (modules, oracle isolation, PDF mapping pattern), see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Quick start

### Prerequisites

- Python 3.12+
- LibreOffice (`brew install --cask libreoffice` on macOS) — only needed for the oracle tests
- The federal XLS workbooks from [incometaxspreadsheet.com](https://sites.google.com/view/incometaxspreadsheet/home) (already at `spreadsheets/federal/<year>/1040.xlsx`, 2021–2025)

### Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### Run tests

```bash
source .venv/bin/activate
PYTHONDONTWRITEBYTECODE=1 python -m pytest tests/ -m "not oracle" -q -n 4 --dist load
```

These are the quick tests. They don't need LibreOffice, but they do need poppler (`brew install poppler` on macOS, `apt install poppler-utils` on Ubuntu). In a fresh clone, also put `TENFORTY_PII_PUBLIC_CHECKS_ONLY=1` before the command, because the maintainers' private list of personal data to scan for isn't in the repo.

For the slow tests, see [Before you open a pull request](#before-you-open-a-pull-request).

### Prepare and file a return

The CLI has subcommands per return type:

```bash
# Federal 1040 only
python -m tenforty federal ~/Documents/Taxes/2025/scenario.yaml --output-dir ~/Documents/Taxes/2025/

# California 540 (downstream of federal)
python -m tenforty ca ~/Documents/Taxes/2025/scenario.yaml --output-dir ~/Documents/Taxes/2025/

# S-corporation: federal 1120-S + K-1s, plus CA 100S + K-1s when the scenario has a CA block
python -m tenforty scorp ~/Documents/Taxes/2025/scorp.yaml --output-dir ~/Documents/Taxes/2025/
```

The CA subcommand reads a separate `scenario.ca.yaml` file alongside the federal YAML by default (`<basename>.ca.yaml` convention) — see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the federal-first downstream flow. Outputs are filled IRS / FTB PDFs in `--output-dir`.

A federal scenario file looks like this (abridged — the loader also requires an explicit answer to every scope-out attestation, e.g. `has_foreign_accounts`, `acknowledges_no_federal_amt`, `prior_year_itemized`; a missing one is refused with a message naming the field. [`tests/fixtures/simple_w2.yaml`](tests/fixtures/simple_w2.yaml) is the complete, loadable version of this scenario):

```yaml
config:
  year: 2025
  filing_status: single
  birthdate: "1990-06-15"
  state: CA
  has_foreign_accounts: false
  # ... one answer per scope-out attestation

w2s:
  - employer: "Employer Name"
    wages: 100000.00
    federal_tax_withheld: 15000.00
    ss_wages: 100000.00
    ss_tax_withheld: 6200.00
    medicare_wages: 100000.00
    medicare_tax_withheld: 1450.00

form1099_int:
  - payer: "Bank Name"
    interest: 250.00
```

## For agents

If you're an AI agent working on this codebase: read [CLAUDE.md](CLAUDE.md) for team norms, agent-protocol standards, and the feedback / partnership culture. Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the structural picture.

## Contribution

### Before you open a pull request

There are two sets of tests. Please run both if you can, and put the evidence in your pull request description.

**Quick tests** take about 10 to 40 minutes, depending on your computer. The command is under [Run tests](#run-tests). GitHub also runs them on every pull request, and they must pass before it can be merged.

**Slow tests** recalculate returns in LibreOffice and compare them with tenforty's answers. They take 2 to 4 hours, and GitHub does not run them on pull requests, so this is the set we most need you to run. You can skip them if you only changed documentation. There are two ways to run them:

- **On your fork, with nothing to install.** Enable Actions on your fork, open the `oracle-nightly-cold` workflow in the Actions tab, choose "Run workflow", and pick your branch.
- **On your computer, with LibreOffice installed:**

  ```bash
  TENFORTY_ORACLE_OK=1 PYTHONDONTWRITEBYTECODE=1 python -m pytest tests/ -m oracle -q
  ```

  Never add `-n`: only one copy of LibreOffice can run at a time. Without `TENFORTY_ORACLE_OK=1` these tests refuse to run, so you can't start them by accident.

**The description** starts with a template that has a place for each result: a link to the passing run, or the last line of the output. If you couldn't run the slow tests, say so. You can still open the pull request, and a maintainer can run them before it is merged. Don't paste anything from a real tax return, including in test output or screenshots.

The slow tests also run on `main` every night, and after each merge that changes code, tests or spreadsheets.

### Code standards

These apply to anyone touching the code, human or agent.

- **No PII in fixtures.** Synthetic test data only — invented from scratch, not rounded real numbers. Allowlisted employer / payer names. Real personal tax data lives outside the repo (e.g. `~/Documents/Taxes/`); the repo never sees it. A pre-commit hook (`scripts/verify_no_personal_data.py`) enforces this.
- **No corner-cutting.** No tautology assertions (`assertEqual(0, 0)`, etc.). If a test can't be satisfied as written, fix the test or the code; don't reshape the assertion to pass.
- **All imports at file top.** No function-local imports.
- **Comments explain WHY, not WHAT.** Well-named code documents what; comments document the non-obvious why — a constraint, an invariant, a workaround for a specific bug, a reference to an external instruction.
- **No task-number references in production code or commit messages.** Internal task identifiers belong in plan documents only. Production code and commit messages describe the change in form-specific or behavior-specific terms.
- **Compute keys are semantic, not line-numbered.** `f1120s_total_tax`, not `f1120s_line_22_total_tax`. Line numbers belong in the PDF mapping module (form-revision-specific).
- **TDD with `unittest.TestCase`.** All tests subclass `unittest.TestCase`; pytest is the runner; never bare-function pytest tests.

### Verification approach

The core idea: **use independently-maintained systems as verification oracles.** Federal forms cross-check Python compute against the third-party XLS. 1120-S and California forms cross-check Python compute against hand-coded reference oracles on separate git branches (see Oracle isolation in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).

Structural invariants (AGI ≤ income, tax ≥ 0, refund + owed = payments - tax, etc.) catch logical errors without knowing the "right" answer.

Round-trip PDF verification confirms the chain end-to-end: scenario → compute → fill PDF → read back → values match.

## Forms availability

Two columns matter and they are not the same thing. **Compute** means a forms-layer module (`tenforty/forms/`) produces the form's lines in the results. **Emit** means a registered PDF mapping (`tenforty/mappings/pdf_*.py`) plus a blank template actually prints the form. Gates ("when ...") decide whether a computed form attaches to a given return.

Every form listed below is Compute-and-Emit for **tax years 2021–2025**; **Form 1120-S and Schedule K-1 (1120-S)** additionally support **tax year 2026** (federal S-corp only; 2026 Form 1040 and 2026 California returns remain refused). No form has a year floor above 2021. (Policy: new features floor at TY2022 unless a later decision says otherwise; the only registered exception is the Schedule C family — Schedule C, Schedule SE, Schedule 2 — floored at TY2021. The sources of truth are `tenforty/years.py` and the mapping catalog; the completeness gate fails if a declared year lacks a template or mapping.) Unsupported years are refused.

### Federal individual

| Form | Compute | Emit | Prints when |
|------|---------|------|-------------|
| Form 1040 | yes (single, joint and head of household) | yes | always |
| Schedule 1 | yes | yes | any line nonzero, even if the totals cancel out |
| Schedule 2 | yes | yes | excess-APTC repayment, SE tax, or Additional Medicare Tax nonzero |
| Schedule A | yes | yes | itemized total beats the standard deduction |
| Schedule B (Parts I–II, and "No" on Part III lines 7a and 8) | yes | yes | interest or dividends ≥ $1,500 |
| Schedule C | yes, native path only (one per business); a married-filing-jointly return refuses | yes (one PDF per business) | any Schedule C business |
| Schedule D | yes | yes | any 1099-B transactions, or a capital gain or loss on a K-1 |
| Schedule E Part I (rentals) and Part II (K-1s) | yes | yes | any rental property or K-1; Part II holds up to 4 K-1 rows |
| Schedule SE | yes, native path only; a married-filing-jointly return refuses | yes | self-employment tax nonzero |
| Form 4562 | yes (Part III lines 17, 19 and 22 only) | yes | some property was placed in service in the return year; in an ongoing year depreciation prints on Schedule E line 18 / Schedule C line 13 with no Form 4562 |
| Form 4868 | yes; the boxes on lines 8 to 10 (out of the country, Form 1040-NR and, from 2026, a declared disaster) are left blank | yes | always |
| Form 8582 | yes (Parts I–VI; a return whose passive losses are not allowed in full is refused) | yes | any passive activity has a loss, now or carried forward |
| Form 8949 | yes | yes | at least one lot off the Box A/D aggregate path |
| Form 8959 | yes (Parts I–II; Part III RRTA is zero) | yes | Medicare wages over $200,000 on one W-2, or wages plus self-employment income over the Additional Medicare Tax threshold |
| Form 8962 | yes | yes | a 1095-A block with nonzero premium, SLCSP or APTC, unless income is below the poverty line without the exception and there was no advance |
| Form 8995 | yes (simple path only) | yes | QBI deduction or QBI loss carryforward nonzero |
| Form 1040-X | yes | yes (Rev. December 2025, any amendable year 2021–2025) | `run_amendment_packet` |
| Form 3115 | presentation only | yes (Rev. December 2022) | a `form_3115:` block; automatic change no. 7 only; the §481(a) amount is stated, not computed |

### Federal corporate

| Form | Compute | Emit | Prints when |
|------|---------|------|-------------|
| Form 1120-S | yes (2021–2026) | yes (2021–2026) | scenario has an `s_corp_return` |
| Schedule K-1 (1120-S) | yes (2021–2026, per-shareholder fan-out) | yes (2021–2026) | one per shareholder |

### California

| Form | Compute | Emit | Prints when |
|------|---------|------|-------------|
| Form 540 | yes | yes | always (`ca` subcommand) |
| Schedule CA (540) | yes | yes | always |
| Schedule D (540) | yes | yes, summary lines only | CA capital gains differ from federal; the transaction detail rows and their column totals are not printed |
| Schedule X (540) | yes | yes (per-year templates, 2021–2025) | `run_amendment_packet` |
| Form 100S | yes | yes | S-corp scenario with a CA block |
| Schedule K-1 (100S) | yes | yes | one per shareholder |

### Other artifacts

- `depreciation_audit_<year>.xlsx` — a formula-driven audit workbook, written beside the forms whenever a return computes depreciation from `depreciable_assets`.

### Computed but not (fully) printed

These are the places where a computed figure does not reach a printed line. Each is deliberate and registered in the mapping's suppressed set or guarded by a refusal.

| Item | What happens |
|------|--------------|
| Form 540 total credits (exemption-credit-inclusive), PTET credit, final liability | Computed internally; line totals are printed through the form's own derivations, not as separate cells |
| Form 1120-S: built-in gains tax (2025); energy-efficient-buildings deduction, refundable credits and the Schedule B digital-asset question (2021–2022); Schedule K other-deductions mirror (2021–2023) | Computed or stated, but that year's template has no cell for it, so it is suppressed from the fill |
| Schedule D (540) transaction detail rows | Totals print; the per-row detail does not |
| Form 4562 Parts I, II, V and VI (§179, bonus, listed property, amortization) | Not computed (refused or attested out) |

### Not supported

tenforty does not model the forms below. A scenario that would need one is refused or must carry an explicit attestation; none is silently approximated. Where a number comes from a filer's own records (e.g. an S corporation's Form 4797 net gain) it is a stated input, not a computed one.

- **Federal credits and taxes:** Form 6251 (AMT; a scenario that could owe it needs `acknowledges_no_federal_amt`), Schedule 3 (not emitted), Form 8812 / child tax credit (not modeled; returns with dependents refuse), EIC beyond the native childless 2022–2025 single/MFJ support (2021 EIC-possible returns refuse), Form 8863 (education credits), Form 2441, Form 8880, Form 5695, Form 1116, Form 8960 (NIIT), Form 5329, Form 2210, Schedule H.
- **Income and basis forms:** Form 1099-R / retirement distributions, Form 8606, Form 8889 (HSA), SSA-1099, W-2G, Form 4797, Schedule F, Form 6252, Form 8615, Form 8283, Form 8839.
- **Gains taxed at special rates:** the Schedule D Tax Worksheet. A return with a net long-term gain on collectibles (28% rate) or on section 1250 property, from a sale, a fund or a Schedule K-1, is refused when the form sends it there. So is a fund's section 1202 gain.
- **Business forms:** Form 8995-A (over-threshold QBI; refused), Form 8829 (home office; refused), Form 6198 (at-risk; attestation), Form 7203 (S-corp basis; attestation, hand-attach), Form 461 (excess business loss; refused over threshold), 1120-S Schedules L, M-1, M-2, M-3 and Form 1125-A/E (attested out), Schedule E Part II continuation sheets (more than 4 K-1s; refused), Schedule B Part III / FBAR (a true `has_foreign_accounts` or `has_foreign_trust` is refused; `has_foreign_trust` must be answered for a return that prints Schedule B, and for every return from 2026).
- **California:** Schedule CA (540) Part II adjustments that go with the adoption, claim of right or College Access Tax credits (refused; the others are calculated, also for a filer who itemizes for California only, and the state income tax, SALT cap, 2021 mortgage insurance and 50% gift limit adjustments are made automatically; a California gift carryover is reported but not carried forward for you), Schedule P (540) (tenforty works out whether the alternative minimum tax is owed and refuses if it is; it does not file the schedule, and says when you must attach one), the 1% Health Services Tax on taxable income over $1,000,000 (Form 540 line 62; refused), FTB 3853 (health-care coverage penalty; a stated coverage gap is refused), Form 540NR, Form 100X (CA S-corp amendment; the amended 100S and K-1 are emitted with a READ-FIRST note), and the other CA scope-outs enforced as attestations (NOL carryover, depreciation and IRA-basis divergences, RDP status, excess business loss carryover, §1031 personal property, worker reclassification, other-state tax credit, RRB, paid family leave; see `_CA_ATTESTATIONS` in `tenforty/attestations.py`).
- **Other states:** none.

## Project status

### Also working

- **Source-document attachments** — W-2 PDFs declared in the scenario are spliced into the filing packet behind the main form, with an emit-time gate.
- **Direct deposit** of a refund on Form 1040 and Form 540 (routing-number checksum enforced).
- **Estimated-payment, CA withholding and non-itemizer charitable channels.**
- **Per-business Schedule C** with asset-mode depreciation (Pub 946 MACRS tables, mid-quarter test) shared with Schedule E rentals.
- **Year-extension harness** — manifest-driven completeness gate, published-tax-table oracles, dual-transcription param attestation, add-tax-year runbook (`docs/runbooks/add-tax-year.md`).
- **Pre-commit personal-data scanner** and round-trip PDF verification.
- **5-registry mapping pattern** (mapping / aggregations / derivations / suppressed / checkbox-states) for every PDF form.

### Not yet implemented

- **Married-filing-separately and qualifying-surviving-spouse returns.** Refused in every year, before anything is calculated.
- **Additional state returns** (every state besides California).
- **FreeFileFillableForms automation** (Playwright-driven submission pipeline).
- Everything in "Not supported" above.

### Limitations

- **Tax-exempt interest.** Enter it on the 1099 that reported it: `tax_exempt_interest` on a `form1099_int` entry, or `exempt_interest_dividends` on a `form1099_div` entry. The total prints on Form 1040 line 2a and Schedule CA line 2a, and counts toward the EIC investment income limit and the premium tax credit's modified AGI. Tax-exempt interest from a Schedule K-1 has no input yet, so it is not on line 2a or in either of those tests. A California return refuses until each kind is addressed: other states' bonds for 1099-INT interest, the fund 50% rule for 1099-DIV dividends. A nonzero `form_1095a.tax_exempt_interest` is refused, and so is any tax-exempt interest on a workbook-path return (MFS or qualifying widow(er)).
- **Capital gain from a fund or a Schedule K-1.** Part of it can be taxed at a higher rate, so tenforty asks. A `form1099_div` entry with `capital_gain_distributions` needs `unrecaptured_section_1250_gain` (box 2b), `section_1202_gain` (box 2c) and `collectibles_gain` (box 2d); a `schedule_k1s` entry with a long-term gain needs `collectibles_gain` and `unrecaptured_section_1250_gain`, and one with a long-term loss needs `collectibles_gain`, since a gain can sit inside the loss. A long-term amount of exactly zero is not asked about, so if that K-1 reports either kind of gain, enter it yourself. Enter 0 for a blank box. An amount that could change the tax is refused. Nothing is asked when it could not, for example after a net capital loss (box 2c is always asked).
- **Schedule C features refused (not modeled).** A scenario that uses cost of goods sold / inventory, returns and allowances, home office, vehicle expenses, depletion, statutory-employee status, or a multi-business §162(l) self-employed health-insurance allocation is refused rather than computed or printed wrong. A Schedule C net loss computes only when `acknowledges_sch_c_all_investment_at_risk: true` (box 32a; Form 6198 is not modeled); an S corporation K-1 whose Schedule E Part II row nets to a loss gets line 28 column (e) checked and needs `acknowledges_form_7203_attached_separately: true` (Form 7203 is not produced — attach it by hand; the gate is enforced on the native compute path and at PDF emit, but a compute-only run on the workbook path, i.e. an MFS or qualifying-widow(er) filer, does not enforce it); and any return whose un-netted business losses exceed the §461(l) threshold is refused (Form 461 is not modeled). Schedule C, Schedule SE and Schedule 2 emit for tax years 2021–2025.
- **Large charitable gifts.** When `charitable_contributions` is over 20% of AGI and could change the return, it asks `charitable_gifts_all_cash_to_public_charities`. Answered `true`, tenforty applies the 60% of AGI limit and reports the amount that carries forward to later years. For 2021 it may also ask `elects_2021_qualified_charitable_contributions`, which raises the limit to 100%. Any other kind of gift that large is refused, and so is a California return with gifts over 50% of federal AGI.
- **Premium tax credit below the poverty line.** The credit then needs an exception, so the return asks `form_1095a.ptc_below_poverty_line_exception_met`. Answered `false`, there is no credit and the advance is repaid up to the form's limit.
- **Repaid advance credit with the self-employed health insurance deduction.** The repayment limit then comes from Publication 974, which tenforty does not calculate, so the return refuses. It still computes when there is nothing to repay, or when income is over 400% of the poverty line and no limit applies.
- **Schedule C material participation.** Schedule C line G asks whether you materially participated, so each entry in `schedule_c_businesses` needs `material_participation: true` before its form will print, or before a loss is deducted. A business you did not materially participate in is refused.
- **Qualified opportunity fund question (Schedule D).** Set `disposed_of_qualified_opportunity_fund: false` in the scenario `config` to print "No". Left out, the boxes print blank and tenforty warns you to answer by hand. `true` is refused.
- **Digital-assets question (Form 1040).** Set `digital_assets: true` or `false` in the scenario `config` to answer the 1040's digital-assets question (2021: the virtual-currency question). It is optional for compute-only runs, but emitting a 1040 PDF for tax year 2022 or later with the field unset is refused — tenforty will not print a signed return with that box blank. The 1040 header (name, SSN, spouse, address) and the filing-status and line-7 "Schedule D not required" boxes are filled from the config and the return.
- **Rentals and K-1s with a passive loss.** tenforty asks for more when the answer could change the tax, and again before Form 8582 prints:
  - `actively_participated` on each `rental_properties` entry, and on each passive `schedule_k1s` entry with `net_rental_real_estate`. Only those rentals can use the special allowance of up to $25,000.
  - `materially_participated_as_real_estate_professional` on each `rental_properties` entry. `true` is refused, because tenforty does not model that rule.
- **Rentals and K-1s refused.**
  - A K-1 with `material_participation: true` and an amount in `net_rental_real_estate` or `other_net_rental`.
  - A profit on land (`property_type: 5`) or a self-rental (`property_type: 7`) on a return with a passive loss. That profit may not count as passive, and then it can't absorb the loss.
  - A Form 8582 with more than five activities in one of its lists.
- **Medicare tax withheld without Form 8959.** Additional Medicare Tax withheld counts as a payment only when the form is filed. When it isn't, and more than 1.45% of Medicare wages was withheld, tenforty warns you with the amount.
- **Net investment income tax (Form 8960) not computed on the native path.** A return that may owe it still computes: the results (`niit_not_computed_ceiling`), the CLI and the cover sheet state the most that may be missing. Emitting its federal forms, or an amendment packet with such a return on either side, is refused. A California return still emits, since no Form 540 line depends on that tax. Business income counts as active, and so outside the tax, when a K-1 says `material_participation: true` or comes from the scenario's own S corporation, unless the shareholder answers `material_participation: false`, which makes it passive and counts it; a business of trading in securities or commodities would owe the tax anyway, and tenforty cannot tell.

## License

MIT
