from dataclasses import dataclass

from realtor.domain.criteria import Finance
from realtor.domain.listing import Listing

PMI_DOWN_THRESHOLD = 0.20


@dataclass(frozen=True)
class PaymentEstimate:
    """Estimated monthly cost in dollars; never an exact figure."""

    total: float
    principal_interest: float
    tax: float
    insurance: float
    pmi: float
    hoa: float


def estimate_payment(listing: Listing, finance: Finance) -> PaymentEstimate | None:
    price = listing.price
    if price is None or price <= 0:
        return None

    if finance.down_payment_amount is not None:
        down = finance.down_payment_amount
    else:
        down = price * (finance.down_payment_percent or 0) / 100
    down = min(max(down, 0), price)
    loan = price - down

    r = finance.interest_rate_percent / 100 / 12
    n = finance.term_years * 12
    if r == 0:
        principal_interest = loan / n
    else:
        principal_interest = loan * r / (1 - (1 + r) ** -n)

    if listing.annual_tax is not None:
        tax = listing.annual_tax / 12
    else:
        tax = price * finance.property_tax_rate_percent / 100 / 12

    insurance = finance.insurance_annual / 12
    pmi = (
        loan * finance.pmi_rate_percent / 100 / 12
        if down / price < PMI_DOWN_THRESHOLD - 1e-9  # tolerate float rounding
        else 0.0
    )
    hoa = listing.hoa_monthly or 0.0

    return PaymentEstimate(
        total=principal_interest + tax + insurance + pmi + hoa,
        principal_interest=principal_interest,
        tax=tax,
        insurance=insurance,
        pmi=pmi,
        hoa=hoa,
    )
