"""California Schedule K-1 (100S) — per-shareholder allocation of the S
corporation's CA items.

Mirrors the federal Schedule K-1 (1120-S) allocation machinery
(forms/f1120s._compute_schedule_k1_allocations): each shareholder's CA
ordinary income is their pro-rata share (by ownership percentage) of the
Form 100S net income for tax, and the federal column mirrors the federal
K-1 box 1 share. Same plain pro-rata convention as the federal allocator
(no rounding, no residual-to-largest), so the CA and federal columns foot
by construction.
"""


def compute(scenario, upstream) -> dict:
    federal_allocs = upstream["f1120s"]["f1120s_sch_k1_allocations"]
    f100s_out = upstream["f100s"]
    ca_ordinary = f100s_out.get(
        "f100s_sch_k_line1_ca_total", f100s_out["f100s_net_income_for_tax"])
    has_rental_input = (
        scenario is not None
        and scenario.s_corp_return is not None
        and scenario.s_corp_return.rental_real_estate is not None
    )
    if has_rental_input:
        ca_rental = f100s_out["f100s_sch_k_line2_ca_total"]
    else:
        ca_rental = f100s_out.get("f100s_sch_k_line2_ca_total", 0)
    allocations = []
    for index, alloc in enumerate(federal_allocs):
        fraction = alloc.ownership_percentage / 100.0
        row = {
            "shareholder_index": index,
            "ownership_fraction": fraction,
            "federal_ordinary_income": alloc.box_1_ordinary_business_income,
            "ca_ordinary_income": ca_ordinary * fraction,
        }
        has_rental = has_rental_input or ca_rental != 0
        if has_rental:
            row["federal_net_rental_real_estate"] = alloc.box_2_net_rental_real_estate
            row["ca_net_rental_real_estate"] = ca_rental * fraction
        allocations.append(row)
    return {"f100s_k1_allocations": allocations}
