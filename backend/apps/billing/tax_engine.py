"""GST tax engine — pure maths, no DB. Contract: docs/v2/types/billing.md § Tax maths.

1. Each line: ``line_subtotal = qty × unit_price`` (2 dp, ROUND_HALF_UP); its item
   adjustment (line-discounts.md: percent / fixed / complimentary) gives
   ``net = line_subtotal − line discount``.
2. Bill discount (capped at Σ nets) is allocated to lines in proportion to their
   ``net``; the service charge (taxable at the line's own rate) in proportion to the
   post-discount value. Allocations are exact to the paisa (remainder paise go to
   the largest lines first, ties by position).
3. ``taxable_value = net − discount share + service share + packing``. With no item
   adjustments ``net == line_subtotal`` and the maths is exactly the pre-slice one.
   ``packing`` (packing-charge.md) is the line's parcel packing charge: added after the
   discounts and service charge, so neither discount reduces it and the service charge is
   not computed on it; it is taxed at the line's own rate. 0 → the pre-slice maths.
4. Intra-state: CGST = SGST = round(taxable × rate/2 %). Inter-state: IGST =
   round(taxable × rate %). Non-GST currency: a single tax = round(taxable × rate %).
   Composition: no tax at all.
5. Invoice totals are sums of the lines, so the per-rate summary reconciles exactly.
6. ``round_off`` = grand total rounded to the nearest rupee − exact total.

``prices_include_tax`` (tax-profile.md § Tax-inclusive prices): every input is tax-inclusive,
so step 3 gives the line's gross and step 4 backs the tax out of it instead of adding it:
CGST = SGST = round(gross × rate/2 ÷ (100 + rate)) (IGST / other: round(gross × rate ÷
(100 + rate))), taxable = gross − tax. ``taxable + tax == gross`` exactly on every line.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0.00")
TWOPLACES = Decimal("0.01")
HUNDRED = Decimal("100")


def money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def allocate(amount: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Split ``amount`` (2 dp) across ``weights`` proportionally; shares sum exactly."""
    amount = money(amount)
    n = len(weights)
    if n == 0:
        return []
    total_w = sum(weights, Decimal("0"))
    if amount == 0 or total_w <= 0:
        return [ZERO for _ in weights]
    # Work in paise; floor each share then hand out the remainder.
    paise_total = int((amount * 100).to_integral_value())
    raw = [Decimal(paise_total) * w / total_w for w in weights]
    floors = [int(r) for r in raw]  # weights ≥ 0 so int() floors
    remainder = paise_total - sum(floors)
    order = sorted(range(n), key=lambda i: (-(raw[i] - floors[i]), -weights[i], i))
    for i in order[:remainder]:
        floors[i] += 1
    return [(Decimal(p) / 100).quantize(TWOPLACES) for p in floors]


@dataclass
class LineInput:
    subtotal: Decimal  # qty × unit_price, 2 dp
    rate: Decimal  # combined GST %, e.g. 5.00
    discount: Decimal = ZERO  # item adjustment money (line-discounts.md), ≤ subtotal
    packing: Decimal = ZERO  # parcel packing charge money (packing-charge.md), ≥ 0


@dataclass
class LineTax:
    subtotal: Decimal
    rate: Decimal
    discount_share: Decimal
    service_share: Decimal
    taxable_value: Decimal
    cgst_rate: Decimal = ZERO
    sgst_rate: Decimal = ZERO
    igst_rate: Decimal = ZERO
    cgst_amount: Decimal = ZERO
    sgst_amount: Decimal = ZERO
    igst_amount: Decimal = ZERO
    other_tax: Decimal = ZERO  # non-GST (VAT) countries
    line_discount: Decimal = ZERO  # item adjustment (line-discounts.md)
    packing: Decimal = ZERO  # packing charge inside taxable_value (packing-charge.md)

    @property
    def net(self) -> Decimal:
        return self.subtotal - self.line_discount

    @property
    def tax(self) -> Decimal:
        return self.cgst_amount + self.sgst_amount + self.igst_amount + self.other_tax

    @property
    def total(self) -> Decimal:
        return self.taxable_value + self.tax


@dataclass
class BillTax:
    lines: list[LineTax] = field(default_factory=list)
    subtotal: Decimal = ZERO  # gross Σ line_subtotal
    line_discount_amount: Decimal = ZERO  # Σ item adjustments (all kinds)
    discount_amount: Decimal = ZERO  # bill discount, on Σ nets
    service_charge_amount: Decimal = ZERO
    packing_charge_amount: Decimal = ZERO  # Σ line packing (packing-charge.md)
    taxable_value: Decimal = ZERO
    cgst_amount: Decimal = ZERO
    sgst_amount: Decimal = ZERO
    igst_amount: Decimal = ZERO
    tax_amount: Decimal = ZERO
    exact_total: Decimal = ZERO
    round_off: Decimal = ZERO
    total: Decimal = ZERO


def round_to_rupee(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP).quantize(TWOPLACES)


def compute_bill(
    *,
    lines: list[LineInput],
    discount_amount: Decimal,
    service_charge_amount: Decimal,
    inter_state: bool = False,
    collect_tax: bool = True,
    gst: bool = True,
    round_total: bool = True,
    prices_include_tax: bool = False,
) -> BillTax:
    subtotals = [money(ln.subtotal) for ln in lines]
    subtotal = money(sum(subtotals, Decimal("0")))
    # Item adjustments come off each line first (clamped to 0..line); the bill discount and
    # service charge then work on the nets. No adjustments → nets == subtotals (unchanged).
    line_discounts = [
        min(max(money(getattr(ln, "discount", ZERO) or ZERO), ZERO), max(sub, ZERO))
        for ln, sub in zip(lines, subtotals)
    ]
    nets = [sub - ld for sub, ld in zip(subtotals, line_discounts)]
    net_total = money(sum(nets, Decimal("0")))
    discount_amount = min(money(discount_amount), net_total) if net_total > 0 else ZERO
    service_charge_amount = money(service_charge_amount) if net_total > 0 else ZERO

    disc_shares = allocate(discount_amount, nets)
    after_disc = [n - d for n, d in zip(nets, disc_shares)]
    svc_shares = allocate(service_charge_amount, after_disc)
    # Nothing left after discount (100 % off) → no base to carry a service charge;
    # keep the header equal to Σ line shares so totals reconcile.
    service_charge_amount = money(sum(svc_shares, Decimal("0")))
    # Packing (packing-charge.md) sits outside both bases: added per line after the shares.
    packings = [max(money(getattr(ln, "packing", ZERO) or ZERO), ZERO) for ln in lines]

    out: list[LineTax] = []
    for ln, sub, ld, net, d, s, pk in zip(
        lines, subtotals, line_discounts, nets, disc_shares, svc_shares, packings
    ):
        # Exclusive: the taxable value. Inclusive: the gross the tax is backed out of.
        base = money(net - d + s + pk)
        rate = Decimal(ln.rate or 0)
        # Tax on ``base``: added on top (÷ 100) or the share already inside it (÷ 100 + rate).
        divisor = HUNDRED + rate if prices_include_tax else HUNDRED
        lt = LineTax(
            subtotal=sub,
            rate=rate,
            discount_share=d,
            service_share=s,
            taxable_value=base,
            line_discount=ld,
            packing=pk,
        )
        if collect_tax and rate > 0:
            if not gst:
                lt.other_tax = money(base * rate / divisor)
            elif inter_state:
                lt.igst_rate = rate
                lt.igst_amount = money(base * rate / divisor)
            else:
                half = rate / 2
                lt.cgst_rate = half
                lt.sgst_rate = half
                lt.cgst_amount = money(base * half / divisor)
                lt.sgst_amount = lt.cgst_amount
            if prices_include_tax:
                lt.taxable_value = base - lt.tax
        out.append(lt)

    bill = BillTax(lines=out)
    bill.subtotal = subtotal
    bill.line_discount_amount = money(sum(line_discounts, Decimal("0")))
    bill.discount_amount = discount_amount
    bill.service_charge_amount = service_charge_amount
    bill.packing_charge_amount = money(sum(packings, Decimal("0")))
    bill.taxable_value = money(sum((x.taxable_value for x in out), Decimal("0")))
    bill.cgst_amount = money(sum((x.cgst_amount for x in out), Decimal("0")))
    bill.sgst_amount = money(sum((x.sgst_amount for x in out), Decimal("0")))
    bill.igst_amount = money(sum((x.igst_amount for x in out), Decimal("0")))
    bill.tax_amount = money(sum((x.tax for x in out), Decimal("0")))
    bill.exact_total = money(bill.taxable_value + bill.tax_amount)
    bill.total = round_to_rupee(bill.exact_total) if round_total else bill.exact_total
    bill.round_off = money(bill.total - bill.exact_total)
    return bill


def rate_summary(lines) -> list[dict]:
    """Per-rate table from stored lines (objects with taxable_value, tax_rate, cgst_* …).

    Each row: rate, taxable_value, cgst_rate, cgst_amount, sgst_rate, sgst_amount,
    igst_rate, igst_amount, tax_amount — sums of the lines, so it reconciles exactly.
    """
    rows: dict[Decimal, dict] = {}
    for ln in lines:
        rate = Decimal(ln.tax_rate or 0).quantize(TWOPLACES)
        row = rows.setdefault(
            rate,
            {
                "rate": rate,
                "taxable_value": ZERO,
                "cgst_rate": ZERO,
                "cgst_amount": ZERO,
                "sgst_rate": ZERO,
                "sgst_amount": ZERO,
                "igst_rate": ZERO,
                "igst_amount": ZERO,
                "tax_amount": ZERO,
            },
        )
        row["taxable_value"] += ln.taxable_value
        row["cgst_amount"] += ln.cgst_amount
        row["sgst_amount"] += ln.sgst_amount
        row["igst_amount"] += ln.igst_amount
        row["tax_amount"] += ln.line_tax
        if ln.cgst_rate:
            row["cgst_rate"] = Decimal(ln.cgst_rate)
        if ln.sgst_rate:
            row["sgst_rate"] = Decimal(ln.sgst_rate)
        if ln.igst_rate:
            row["igst_rate"] = Decimal(ln.igst_rate)
    return [rows[k] for k in sorted(rows)]
