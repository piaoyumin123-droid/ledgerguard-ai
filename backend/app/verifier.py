"""Deterministic Decimal financial arithmetic verification & 3-way matching engine.

LLMs must never be trusted with unverified financial arithmetic. Every extracted
document is checked with exact Decimal math; mismatches trigger a targeted VL
self-healing re-read before final 3-way reconciliation runs.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from .schemas import ArithmeticIssue, DiscrepancyItem, ExtractedDocument

TWO_PLACES = Decimal("0.01")


def d(value: str | int | float | None) -> Decimal:
    """Safely parse a numeric string (stripping currency symbols/commas) to Decimal."""
    if value is None:
        return Decimal("0.00")
    cleaned = str(value).replace("$", "").replace(",", "").replace("%", "").replace("*", "").strip()
    if not cleaned:
        return Decimal("0.00")
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return Decimal("0.00")


def fmt(val: Decimal) -> str:
    return str(val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP))


def verify_document_arithmetic(doc: ExtractedDocument) -> list[ArithmeticIssue]:
    """Verify line-item multiplication, subtotal summation, and grand total equality."""
    issues: list[ArithmeticIssue] = []
    if doc.doc_type == "packing_list":
        return issues

    computed_subtotal = Decimal("0.00")
    for item in doc.line_items:
        qty = Decimal(item.quantity)
        unit_p = d(item.unit_price)
        expected_line = (qty * unit_p).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        found_line = d(item.line_total).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        computed_subtotal += found_line
        if abs(expected_line - found_line) > Decimal("0.02"):
            issues.append(
                ArithmeticIssue(
                    field=f"line_item[{item.sku}].line_total",
                    expected=fmt(expected_line),
                    found=fmt(found_line),
                    message=f"{item.sku}: {qty} x ${fmt(unit_p)} = ${fmt(expected_line)}, but extracted line_total is ${fmt(found_line)}.",
                )
            )

    found_subtotal = d(doc.subtotal).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    if doc.line_items and abs(computed_subtotal - found_subtotal) > Decimal("0.02"):
        issues.append(
            ArithmeticIssue(
                field="subtotal",
                expected=fmt(computed_subtotal),
                found=fmt(found_subtotal),
                message=f"Sum of line items (${fmt(computed_subtotal)}) does not match extracted subtotal (${fmt(found_subtotal)}). Check for handwritten price amendments or rebates.",
            )
        )

    shipping = d(doc.shipping)
    tax = d(doc.tax_amount)
    expected_total = (found_subtotal + shipping + tax).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    found_total = d(doc.total_amount).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    if abs(expected_total - found_total) > Decimal("0.05"):
        issues.append(
            ArithmeticIssue(
                field="total_amount",
                expected=fmt(expected_total),
                found=fmt(found_total),
                message=f"Subtotal (${fmt(found_subtotal)}) + Shipping (${fmt(shipping)}) + Tax (${fmt(tax)}) = ${fmt(expected_total)}, but extracted total is ${fmt(found_total)}.",
            )
        )

    return issues


def run_three_way_match(
    po: ExtractedDocument,
    invoice: ExtractedDocument,
    packing_list: ExtractedDocument,
    *,
    market_fx_krw: Decimal = Decimal("1430.00"),
    statutory_vat_pct: Decimal = Decimal("10.0"),
) -> tuple[list[DiscrepancyItem], str, str, str, str]:
    """Compare PO, Invoice, and Packing List deterministically.

    Returns: (discrepancies, risk_level, decision_recommendation, recommended_payable_usd, total_at_risk_usd)
    """
    discrepancies: list[DiscrepancyItem] = []

    po_by_sku = {item.sku: item for item in po.line_items}
    pl_by_sku = {item.sku: item for item in packing_list.line_items}

    payable_subtotal = Decimal("0.00")

    for inv_item in invoice.line_items:
        po_item = po_by_sku.get(inv_item.sku)
        pl_item = pl_by_sku.get(inv_item.sku)

        inv_price = d(inv_item.unit_price)
        po_price = d(po_item.unit_price) if po_item else inv_price
        billed_qty = inv_item.quantity
        received_qty = pl_item.quantity if pl_item else billed_qty

        # 1. Unit price overbilling check
        if po_item and inv_price > po_price + Decimal("0.01"):
            diff_per_unit = inv_price - po_price
            impact = (diff_per_unit * Decimal(billed_qty)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
            pct = ((diff_per_unit / po_price) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            discrepancies.append(
                DiscrepancyItem(
                    code="PRICE_OVERBILL",
                    severity="CRITICAL",
                    category="PRICE",
                    title=f"Unit Price Overbilling on {inv_item.sku} (+{pct}%)",
                    detail=(
                        f"Invoice bills ${fmt(inv_price)}/unit vs. PO authorized ${fmt(po_price)}/unit "
                        f"across {billed_qty} units (excess ${fmt(impact)})."
                    ),
                    financial_impact_usd=fmt(impact),
                )
            )

        # 2. Receiving shortage check
        if pl_item and billed_qty > received_qty:
            short_qty = billed_qty - received_qty
            impact = (po_price * Decimal(short_qty)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
            discrepancies.append(
                DiscrepancyItem(
                    code="QTY_SHORTAGE",
                    severity="CRITICAL",
                    category="QUANTITY",
                    title=f"Delivery Shortage on {inv_item.sku} (-{short_qty} units)",
                    detail=(
                        f"Invoice bills {billed_qty} units, but Incheon warehouse Packing List confirms "
                        f"only {received_qty} sellable units received ({short_qty} short/damaged)."
                    ),
                    financial_impact_usd=fmt(impact),
                )
            )

        approved_qty = min(billed_qty, received_qty)
        approved_price = min(inv_price, po_price)
        payable_subtotal += approved_price * Decimal(approved_qty)

    # 3. Statutory VAT / Tax Rate check (grounded by Tavily)
    inv_tax_rate = d(invoice.tax_rate_pct)
    shipping = min(d(invoice.shipping), d(po.shipping)) if d(po.shipping) > 0 else d(invoice.shipping)
    expected_tax_on_payable = ((payable_subtotal + shipping) * statutory_vat_pct / Decimal("100")).quantize(
        TWO_PLACES, rounding=ROUND_HALF_UP
    )
    inv_tax_amt = d(invoice.tax_amount)

    if inv_tax_rate > statutory_vat_pct + Decimal("0.5"):
        tax_excess = max(Decimal("0.00"), inv_tax_amt - expected_tax_on_payable)
        discrepancies.append(
            DiscrepancyItem(
                code="TAX_RATE_ERROR",
                severity="HIGH",
                category="TAX",
                title=f"Excess Tax Rate Applied ({inv_tax_rate}% vs {statutory_vat_pct}% Statutory KR VAT)",
                detail=(
                    f"Invoice charges {inv_tax_rate}% (${fmt(inv_tax_amt)}), exceeding verified South Korea "
                    f"standard import VAT of {statutory_vat_pct}% (${fmt(expected_tax_on_payable)} on verified goods)."
                ),
                financial_impact_usd=fmt(tax_excess),
            )
        )

    # 4. Cross-border FX markup check (grounded by Tavily)
    if invoice.vendor_fx_rate_krw:
        vendor_fx = d(invoice.vendor_fx_rate_krw)
        if vendor_fx > 0 and market_fx_krw > 0:
            fx_spread_pct = ((vendor_fx - market_fx_krw) / market_fx_krw * Decimal("100")).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
            if fx_spread_pct > Decimal("1.5"):
                inv_total = d(invoice.total_amount)
                fx_hidden_usd = (inv_total * (vendor_fx - market_fx_krw) / market_fx_krw).quantize(
                    TWO_PLACES, rounding=ROUND_HALF_UP
                )
                discrepancies.append(
                    DiscrepancyItem(
                        code="FX_MARKUP",
                        severity="HIGH",
                        category="FX_RATE",
                        title=f"Hidden FX Conversion Markup (+{fx_spread_pct}% above spot)",
                        detail=(
                            f"Vendor quotes 1 USD = {vendor_fx:,.0f} KRW vs. Tavily-verified market spot "
                            f"~{market_fx_krw:,.0f} KRW (hidden KRW settlement surcharge ~${fmt(fx_hidden_usd)})."
                        ),
                        financial_impact_usd=fmt(fx_hidden_usd),
                    )
                )

    recommended_payable = (payable_subtotal + shipping + expected_tax_on_payable).quantize(
        TWO_PLACES, rounding=ROUND_HALF_UP
    )
    invoice_billed = d(invoice.total_amount).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    total_at_risk = max(Decimal("0.00"), invoice_billed - recommended_payable)

    has_critical = any(x.severity == "CRITICAL" for x in discrepancies)
    has_high = any(x.severity == "HIGH" for x in discrepancies)

    if has_critical or total_at_risk >= Decimal("500.00"):
        risk_level = "HIGH_RISK"
        decision = "HOLD_AND_DISPUTE"
    elif has_high or discrepancies:
        risk_level = "MEDIUM_RISK"
        decision = "MANUAL_REVIEW"
    else:
        risk_level = "CLEAN"
        decision = "APPROVE_PAYMENT"

    return discrepancies, risk_level, decision, fmt(recommended_payable), fmt(total_at_risk)
