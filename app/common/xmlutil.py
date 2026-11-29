"""XML data exchange: EPTC daily settlement file (Unit 4 - XML, XSD, namespaces).

EPTC sends ERS one XML document per business day listing every payment
taken at the counters. ERS validates the document against settlement.xsd
before trusting it, then reconciles each line.
"""
from __future__ import annotations

from pathlib import Path

from lxml import etree

NS = "urn:eswatini:eptc:settlement:1.0"
SCHEMA_DIR = Path(__file__).resolve().parents[2] / "schemas"
_xsd = None


def schema() -> etree.XMLSchema:
    global _xsd
    if _xsd is None:
        _xsd = etree.XMLSchema(etree.parse(str(SCHEMA_DIR / "settlement.xsd")))
    return _xsd


def build_settlement(business_date: str, generated_at: str, txns: list[dict]) -> bytes:
    E = lambda tag, **attrs: etree.Element(f"{{{NS}}}{tag}", **attrs)  # noqa: E731
    root = E("Settlement", version="1.0")
    root.set("businessDate", business_date)
    root.set("generatedAt", generated_at)
    hdr = etree.SubElement(root, f"{{{NS}}}Header")
    etree.SubElement(hdr, f"{{{NS}}}Collector").text = "EPTC"
    etree.SubElement(hdr, f"{{{NS}}}Beneficiary").text = "ERS"
    etree.SubElement(hdr, f"{{{NS}}}TransactionCount").text = str(len(txns))
    etree.SubElement(hdr, f"{{{NS}}}TotalAmount", currency="SZL").text = f"{sum(t['amount'] for t in txns):.2f}"
    body = etree.SubElement(root, f"{{{NS}}}Transactions")
    for t in txns:
        el = etree.SubElement(body, f"{{{NS}}}Transaction", id=t["txn_id"])
        etree.SubElement(el, f"{{{NS}}}Reference").text = t["reference"]
        etree.SubElement(el, f"{{{NS}}}ReceiptNo").text = t["receipt_no"]
        etree.SubElement(el, f"{{{NS}}}Branch").text = t["branch"]
        etree.SubElement(el, f"{{{NS}}}Method").text = t["method"]
        etree.SubElement(el, f"{{{NS}}}Amount", currency="SZL").text = f"{t['amount']:.2f}"
        etree.SubElement(el, f"{{{NS}}}PaidAt").text = t["paid_at"]
    doc = etree.ElementTree(root)
    return etree.tostring(doc, xml_declaration=True, encoding="UTF-8", pretty_print=True)


class SettlementError(ValueError):
    pass


def parse_settlement(xml_bytes: bytes) -> dict:
    """Parse + validate. Raises SettlementError with a readable message."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)  # XXE-safe
    try:
        doc = etree.fromstring(xml_bytes, parser)
    except etree.XMLSyntaxError as exc:
        raise SettlementError(f"Not well-formed XML: {exc}")
    xsd = schema()
    if not xsd.validate(doc):
        err = xsd.error_log.last_error
        raise SettlementError(f"Does not match settlement.xsd (line {err.line}): {err.message}")
    ns = {"s": NS}
    txns = []
    for t in doc.findall("s:Transactions/s:Transaction", ns):
        txns.append({
            "txn_id": t.get("id"),
            "reference": t.findtext("s:Reference", namespaces=ns),
            "receipt_no": t.findtext("s:ReceiptNo", namespaces=ns),
            "branch": t.findtext("s:Branch", namespaces=ns),
            "method": t.findtext("s:Method", namespaces=ns),
            "amount": float(t.findtext("s:Amount", namespaces=ns)),
            "paid_at": t.findtext("s:PaidAt", namespaces=ns),
        })
    return {
        "business_date": doc.get("businessDate"),
        "count": int(doc.findtext("s:Header/s:TransactionCount", namespaces=ns)),
        "total": float(doc.findtext("s:Header/s:TotalAmount", namespaces=ns)),
        "transactions": txns,
    }
