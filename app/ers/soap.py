"""SOAP 1.1 web service for ERS (Unit 2 - SOAP, WSDL; Unit 4 - XML).

Some government back-office systems (e.g. the Treasury) integrate through
SOAP rather than REST. ERS therefore exposes the same data through a SOAP
endpoint described by a WSDL:

  GET  /ers/soap?wsdl                 -> WSDL document
  POST /ers/soap   (text/xml)         -> SOAP envelope

Operations
  GetPaymentStatus(Reference)              -> Status, Amount, ReceiptNo, ReconciledAt
  GetRevenueSummary(FromDate, ToDate)      -> TotalCollected, TotalReconciled, Transactions

The SOAP Header must carry <rcs:ApiKey> belonging to GOV or ERS; otherwise a
SOAP Fault (soap:Client) is returned.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import Request
from fastapi.responses import Response
from lxml import etree

from ..common.config import get_settings

SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
RCS_NS = "urn:eswatini:ers:revenue:1.0"
WSDL_PATH = Path(__file__).resolve().parents[2] / "schemas" / "ers-revenue.wsdl"


def _envelope(body_el: etree._Element) -> bytes:
    env = etree.Element(f"{{{SOAP_NS}}}Envelope", nsmap={"soap": SOAP_NS, "rcs": RCS_NS})
    body = etree.SubElement(env, f"{{{SOAP_NS}}}Body")
    body.append(body_el)
    return etree.tostring(env, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def _fault(code: str, message: str, status: int = 500) -> Response:
    f = etree.Element(f"{{{SOAP_NS}}}Fault")
    etree.SubElement(f, "faultcode").text = f"soap:{code}"
    etree.SubElement(f, "faultstring").text = message
    return Response(_envelope(f), status_code=status, media_type="text/xml; charset=utf-8")


def _el(parent, tag: str, text) -> None:
    etree.SubElement(parent, f"{{{RCS_NS}}}{tag}").text = "" if text is None else str(text)


def mount(app, ctx, revenue_summary) -> None:
    @app.get("/soap", tags=["soap"], summary="WSDL (use ?wsdl)")
    def wsdl(request: Request):
        endpoint = str(request.url).split("?")[0]
        proto = request.headers.get("x-forwarded-proto")
        if proto and endpoint.startswith("http:"):
            endpoint = proto + endpoint[4:]
        text = WSDL_PATH.read_text().replace("{{ENDPOINT}}", endpoint)
        return Response(text, media_type="text/xml; charset=utf-8")

    @app.post("/soap", tags=["soap"], summary="SOAP 1.1 endpoint")
    async def soap_endpoint(request: Request):
        raw = await request.body()
        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
        try:
            env = etree.fromstring(raw, parser)
        except etree.XMLSyntaxError as e:
            return _fault("Client", f"Malformed XML: {e}", 400)
        ns = {"soap": SOAP_NS, "rcs": RCS_NS}
        if env.tag != f"{{{SOAP_NS}}}Envelope":
            return _fault("VersionMismatch", "Expected a SOAP 1.1 Envelope", 400)
        key = env.findtext("soap:Header/rcs:ApiKey", namespaces=ns)
        allowed = {o.api_key for oid, o in get_settings().orgs.items() if oid in ("GOV", "ERS")}
        if key not in allowed:
            return _fault("Client", "Missing or invalid rcs:ApiKey in SOAP Header", 401)
        body = env.find("soap:Body", ns)
        op = body[0] if body is not None and len(body) else None
        if op is None:
            return _fault("Client", "Empty SOAP Body", 400)

        if op.tag == f"{{{RCS_NS}}}GetPaymentStatus":
            ref = (op.findtext("rcs:Reference", namespaces=ns) or "").strip().upper()
            c = ctx.db.one("SELECT * FROM collections WHERE reference=?", (ref,))
            resp = etree.Element(f"{{{RCS_NS}}}GetPaymentStatusResponse")
            _el(resp, "Reference", ref)
            _el(resp, "Status", c["status"] if c else "NOT_RECEIVED")
            _el(resp, "Amount", f"{c['amount']:.2f}" if c else "0.00")
            _el(resp, "ReceiptNo", c["receipt_no"] if c else "")
            _el(resp, "ReconciledAt", c["reconciled_at"] if c else "")
            ctx.audit.record("SOAP", "SOAP_GetPaymentStatus", ref, {})
            return Response(_envelope(resp), media_type="text/xml; charset=utf-8")

        if op.tag == f"{{{RCS_NS}}}GetRevenueSummary":
            f = op.findtext("rcs:FromDate", namespaces=ns)
            t = op.findtext("rcs:ToDate", namespaces=ns)
            if not f or not t:
                return _fault("Client", "FromDate and ToDate are required (YYYY-MM-DD)", 400)
            s = revenue_summary(f, t)
            resp = etree.Element(f"{{{RCS_NS}}}GetRevenueSummaryResponse")
            _el(resp, "FromDate", f)
            _el(resp, "ToDate", t)
            _el(resp, "Transactions", s["transactions"])
            _el(resp, "TotalCollected", f"{s['total_collected']:.2f}")
            _el(resp, "TotalReconciled", f"{s['total_reconciled']:.2f}")
            heads = etree.SubElement(resp, f"{{{RCS_NS}}}RevenueHeads")
            for h in s["by_revenue_head"]:
                he = etree.SubElement(heads, f"{{{RCS_NS}}}Head", name=h["revenue_head"] or "Unclassified")
                he.text = f"{h['total']:.2f}"
            ctx.audit.record("SOAP", "SOAP_GetRevenueSummary", f"{f}..{t}", {})
            return Response(_envelope(resp), media_type="text/xml; charset=utf-8")

        return _fault("Client", f"Unknown operation {etree.QName(op).localname}", 400)
