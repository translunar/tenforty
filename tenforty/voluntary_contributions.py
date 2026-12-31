"""Voluntary contributions on Form 540, side 4 (codes 400 to 449, line 110)."""
from collections import defaultdict
from typing import Iterable

from tenforty.models import VoluntaryContribution
from tenforty.rounding import irs_round

SENIORS_FUND = "400"
_ALL = (2021, 2022, 2023, 2024, 2025)
_FUND = "Voluntary Tax Contribution Fund"

# code -> (the name printed on the form, the years whose form lists it).
_FUNDS: dict[str, tuple[str, tuple[int, ...]]] = {
    SENIORS_FUND: ("California Seniors Special Fund", _ALL),
    "401": (f"Alzheimer's Disease and Related Dementia {_FUND}", _ALL),
    "403": ("Rare and Endangered Species Preservation Voluntary Tax "
            "Contribution Program", _ALL),
    "405": (f"California Breast Cancer Research {_FUND}", _ALL),
    "406": (f"California Firefighters' Memorial {_FUND}", _ALL),
    "407": (f"Emergency Food for Families {_FUND}", _ALL),
    "408": (f"California Peace Officer Memorial Foundation {_FUND}", _ALL),
    "410": (f"California Sea Otter {_FUND}", (2021, 2022, 2023, 2024)),
    "413": (f"California Cancer Research {_FUND}", _ALL),
    "422": (f"School Supplies for Homeless Children {_FUND}", _ALL),
    "423": ("State Parks Protection Fund/Parks Pass Purchase", _ALL),
    "424": (f"Protect Our Coast and Oceans {_FUND}", _ALL),
    "425": (f"Keep Arts in Schools {_FUND}", (2021, 2022, 2023, 2024)),
    "431": (f"Prevention of Animal Homelessness and Cruelty {_FUND}",
            (2021, 2022, 2024, 2025)),
    "438": (f"California Senior Citizen Advocacy {_FUND}", _ALL),
    "439": (f"Native California Wildlife Rehabilitation {_FUND}", _ALL),
    "440": (f"Rape Kit Backlog {_FUND}", (2021, 2022, 2023)),
    "443": (f"Schools Not Prisons {_FUND}", (2021,)),
    "444": (f"Suicide Prevention {_FUND}", (2021, 2022, 2023)),
    "445": (f"Mental Health Crisis Prevention {_FUND}", _ALL),
    "446": (f"California Community and Neighborhood Tree {_FUND}",
            (2021, 2022)),
    "447": (f"California ALS Research Network {_FUND}", (2024, 2025)),
    "448": (f"California Pediatric Cancer Research {_FUND}", (2025,)),
    "449": (f"Parkinson's Disease Research {_FUND}", (2025,)),
}

# Letter codes tenforty once suggested. Only this one matches a single fund:
# "WLD" and "KID" could each mean several.
_OLD_CODES = {"ALZ": "401"}


def for_year(year: int) -> dict[str, str]:
    """The funds on that year's Form 540, code -> name, in the form's order."""
    return {code: name for code, (name, years) in _FUNDS.items()
            if year in years}


def result_key(code: str) -> str:
    return f"f540_contribution_{code}"


def fund_code(given: object, year: int) -> str:
    """The form's own code for what the filer wrote, or a refusal."""
    code = str(given).strip()
    code = _OLD_CODES.get(code, code)
    listed = for_year(year)
    if code not in listed:
        choices = "; ".join(f"{c} ({name})" for c, name in listed.items())
        raise ValueError(
            f"Voluntary contribution `fund_code` {code!r} is not on the "
            f"{year} Form 540. Use one of the codes printed there: {choices}.")
    return code


def printed_lines(
        contributions: Iterable[VoluntaryContribution],
        year: int) -> dict[str, int]:
    """code -> the whole dollars printed on that fund's line.

    The booklet asks for "$1 or more in whole dollar amounts". Gifts to one
    fund share its line."""
    given: dict[str, float] = defaultdict(float)
    for gift in contributions:
        code = fund_code(gift.fund_code, year)
        if not gift.amount >= 1:
            raise ValueError(
                f"Voluntary contribution to fund {code}: the amount must be "
                f"$1 or more, got {gift.amount}.")
        given[code] += gift.amount
    return {code: irs_round(given[code]) for code in sorted(given)}


def changed_lines(
        original: Iterable[VoluntaryContribution],
        amended: Iterable[VoluntaryContribution],
        year: int) -> list[tuple[str, int, int]]:
    """(fund, original dollars, amended dollars) for each line that differs."""
    before, after = printed_lines(original, year), printed_lines(amended, year)
    names = for_year(year)
    return [(f"{code} ({names[code]})", before.get(code, 0), after.get(code, 0))
            for code in sorted(before | after)
            if before.get(code) != after.get(code)]


def fund_lines(
        contributions: Iterable[VoluntaryContribution], year: int,
        num_seniors: int, senior_limit: int | None) -> dict[str, int]:
    """``printed_lines``, with the seniors fund's limit checked: at most
    ``senior_limit`` from each spouse who is 65 or older and claims the senior
    exemption credit. The booklet's limit is that credit's amount in every
    year."""
    lines = printed_lines(contributions, year)
    most = num_seniors * (senior_limit or 0)
    if lines.get(SENIORS_FUND, 0) > most:
        raise ValueError(
            f"Voluntary contribution to fund {SENIORS_FUND}, the California "
            f"Seniors Special Fund: ${lines[SENIORS_FUND]:,} is more than the "
            f"${most:,} this return may give. Only a filer or spouse who is "
            f"65 or older and claims the senior exemption credit may "
            f"contribute, up to ${senior_limit or 0:,} each.")
    return lines
