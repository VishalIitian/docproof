"""Getting the data out: Excel, CSV and Tally.

    invoicelens export --format xlsx --out invoices.xlsx
    invoicelens export --format tally-ledgers --out suppliers.xml     # import this into Tally first
    invoicelens export --format tally --out purchases.xml

What gets exported:
- Rejected invoices: never.
- Excel and CSV: everything else, with a review_status column, so unchecked invoices are visible as such.
- Tally: only invoices that passed their checks or that a person approved (include_pending=True to override), and
  only if they balance. These go into the books, where a wrong number costs far more to fix than in a spreadsheet.

Two guardrails:
- Spreadsheet formula injection. Seller names and item descriptions come from documents anyone can write. To Excel, a
  cell starting with = + - @ is a formula ("=HYPERLINK(...)" can leak data when clicked), so such text is always
  written as plain text: forced to a text cell in .xlsx, prefixed with ' in CSV.
- XML is built with ElementTree, which escapes every value: a seller called "A & B <Traders>" can't break the file
  or add elements to it.

The Tally XML follows Tally Prime's XML import format (Gateway of Tally > Import > Masters / Transactions). It has
not been imported into a real Tally here: try it in a test company first.
"""

from __future__ import annotations

import csv
import io
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .models import ExtractionResult
from .store import Store

FORMATS = ("xlsx", "csv", "csv-items", "tally", "tally-ledgers")
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
ROUND_OFF_LIMIT = 1.0  # a difference bigger than this between total and subtotal + tax isn't a round-off

INVOICE_COLUMNS = [
    ("Document ID", "document_id"), ("File", "filename"), ("Review status", "review_status"),
    ("Invoice number", "invoice_number"), ("Invoice date", "invoice_date"), ("Seller", "seller_name"),
    ("Seller GSTIN", "seller_gstin"), ("Buyer", "buyer_name"), ("Buyer GSTIN", "buyer_gstin"),
    ("Currency", "currency"), ("Subtotal", "subtotal"), ("CGST", "cgst"), ("SGST", "sgst"), ("IGST", "igst"),
    ("Total", "total"), ("Review reasons", "review_reasons"),
]
ITEM_COLUMNS = [
    ("Document ID", "document_id"), ("Invoice number", "invoice_number"), ("Seller", "seller_name"),
    ("Line", "line"), ("Description", "description"), ("HSN/SAC", "hsn_sac"), ("Quantity", "quantity"),
    ("Unit price", "unit_price"), ("Amount", "amount"),
]
MONEY = {"subtotal", "cgst", "sgst", "igst", "total", "unit_price", "amount"}


@dataclass
class TallyLedgers:
    """Ledger names in your Tally company. The supplier ledger is the seller's name."""
    purchase: str = "Purchase"
    cgst: str = "Input CGST"
    sgst: str = "Input SGST"
    igst: str = "Input IGST"
    round_off: str = "Round Off"
    supplier_group: str = "Sundry Creditors"

    @classmethod
    def from_pairs(cls, pairs: list[str]) -> TallyLedgers:
        """["purchase=Purchase @ 18%", "igst=IGST Input"] -> TallyLedgers(...)"""
        ledgers = cls()
        for pair in pairs:
            role, sep, name = pair.partition("=")
            if not sep or role.strip() not in cls.__dataclass_fields__ or not name.strip():
                raise ValueError(f"--ledger takes ROLE=NAME with ROLE one of {', '.join(cls.__dataclass_fields__)}")
            setattr(ledgers, role.strip(), name.strip())
        return ledgers


@dataclass
class Export:
    data: bytes
    filename: str
    media_type: str
    count: int
    skipped: list[str] = field(default_factory=list)


@dataclass
class _Row:
    doc: dict[str, Any]
    result: ExtractionResult


def export(store: Store, fmt: str, date_from: str | None = None, date_to: str | None = None,
           include_pending: bool | None = None, ledgers: TallyLedgers | None = None,
           company: str | None = None) -> Export:
    if fmt not in FORMATS:
        raise ValueError(f"format must be one of {', '.join(FORMATS)}")
    tally = fmt.startswith("tally")
    if include_pending is None:
        include_pending = not tally
    rows = _select(store, date_from, date_to, include_pending)
    ledgers = ledgers or TallyLedgers()
    if fmt == "xlsx":
        return Export(_xlsx(rows), "invoices.xlsx",
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", len(rows))
    if fmt == "csv":
        return Export(_csv(INVOICE_COLUMNS, _invoice_records(rows)), "invoices.csv", "text/csv", len(rows))
    if fmt == "csv-items":
        return Export(_csv(ITEM_COLUMNS, _item_records(rows)), "line-items.csv", "text/csv", len(rows))
    if fmt == "tally-ledgers":
        data, count = _tally_ledgers(rows, ledgers)
        return Export(data, "tally-suppliers.xml", "application/xml", count)
    data, count, skipped = _tally_vouchers(rows, ledgers, company)
    return Export(data, "tally-purchases.xml", "application/xml", count, skipped)


def _select(store: Store, date_from: str | None, date_to: str | None, include_pending: bool) -> list[_Row]:
    allowed = {"not_needed", "approved"} | ({"pending"} if include_pending else set())
    rows = []
    for doc in store.list_documents():
        day = doc["invoice_date"] or ""
        if doc["review_status"] not in allowed or (date_from and day < date_from) or (date_to and day > date_to):
            continue
        result = store.get(doc["id"])
        if result is not None:
            rows.append(_Row(doc, result))
    return sorted(rows, key=lambda r: (r.doc["invoice_date"] or "", r.doc["seller_name"] or ""))


def _invoice_records(rows: list[_Row]) -> list[dict[str, Any]]:
    return [{**r.result.invoice.model_dump(exclude={"line_items"}), "document_id": r.doc["id"],
             "filename": r.doc["filename"], "review_status": r.doc["review_status"],
             "review_reasons": "; ".join(r.result.review_reasons)} for r in rows]


def _item_records(rows: list[_Row]) -> list[dict[str, Any]]:
    return [{**item.model_dump(), "document_id": r.doc["id"], "invoice_number": r.result.invoice.invoice_number,
             "seller_name": r.result.invoice.seller_name, "line": i + 1}
            for r in rows for i, item in enumerate(r.result.invoice.line_items)]


# ---------------------------------------------------------------- spreadsheets


def safe_text(value: str) -> str:
    """For CSV: text that a spreadsheet would run as a formula gets a leading ' (shown as text, not run)."""
    return "'" + value if value.startswith(FORMULA_START) else value


def _csv(columns: list[tuple[str, str]], records: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([title for title, _ in columns])
    for rec in records:
        writer.writerow(["" if rec.get(k) is None else safe_text(rec[k]) if isinstance(rec[k], str) else rec[k]
                         for _, k in columns])
    return buf.getvalue().encode("utf-8-sig")  # the BOM tells Excel the file is UTF-8


def _xlsx(rows: list[_Row]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    sheets = [(wb.active, "Invoices", INVOICE_COLUMNS, _invoice_records(rows)),
              (wb.create_sheet(), "Line items", ITEM_COLUMNS, _item_records(rows))]
    for ws, title, columns, records in sheets:
        ws.title = title
        ws.append([t for t, _ in columns])
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for r, rec in enumerate(records, start=2):
            for c, (_, key) in enumerate(columns, start=1):
                _put(ws.cell(row=r, column=c), key, rec.get(key))
        ws.freeze_panes = "A2"
        for c, (t, key) in enumerate(columns, start=1):
            longest = max([len(t)] + [len(str(rec.get(key) or "")) for rec in records])
            ws.column_dimensions[ws.cell(row=1, column=c).column_letter].width = min(max(10, longest + 2), 60)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _put(cell: Any, key: str, value: Any) -> None:
    if value is None:
        return
    if key == "invoice_date":
        try:
            cell.value, cell.number_format = date.fromisoformat(value), "dd-mm-yyyy"
            return
        except ValueError:
            pass  # not an ISO date: keep the text as printed
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"  # openpyxl would write "=..." as a live formula; this keeps it text
    elif key in MONEY:
        cell.number_format = "#,##0.00"


# ---------------------------------------------------------------- Tally


def _envelope(report: str, company: str | None) -> tuple[ET.Element, ET.Element]:
    envelope = ET.Element("ENVELOPE")
    ET.SubElement(ET.SubElement(envelope, "HEADER"), "TALLYREQUEST").text = "Import Data"
    imp = ET.SubElement(ET.SubElement(envelope, "BODY"), "IMPORTDATA")
    desc = ET.SubElement(imp, "REQUESTDESC")
    ET.SubElement(desc, "REPORTNAME").text = report
    if company:
        ET.SubElement(ET.SubElement(desc, "STATICVARIABLES"), "SVCURRENTCOMPANY").text = company
    return envelope, ET.SubElement(imp, "REQUESTDATA")


def _text(parent: ET.Element, tag: str, value: Any) -> ET.Element:
    el = ET.SubElement(parent, tag)
    el.text = str(value)
    return el


def _xml(envelope: ET.Element) -> bytes:
    ET.indent(envelope)
    return ET.tostring(envelope, encoding="utf-8", xml_declaration=True)


def tally_problem(result: ExtractionResult) -> str | None:
    """Why this invoice can't become a balanced Tally purchase voucher, or None."""
    inv = result.invoice
    missing = [f for f in ("invoice_number", "invoice_date", "seller_name", "subtotal", "total") if not getattr(inv, f)]
    if missing:
        return f"missing {', '.join(missing)}"
    try:
        date.fromisoformat(inv.invoice_date)
    except ValueError:
        return f"date {inv.invoice_date!r} is not YYYY-MM-DD"
    if inv.currency not in (None, "INR"):
        return f"currency is {inv.currency}, not INR"
    tax = (inv.cgst or 0) + (inv.sgst or 0) + (inv.igst or 0)
    if abs(inv.total - inv.subtotal - tax) > ROUND_OFF_LIMIT:
        return f"doesn't add up: subtotal + tax = {inv.subtotal + tax:.2f}, total = {inv.total:.2f}"
    return None


def _entry(voucher: ET.Element, ledger: str, amount: float) -> ET.Element:
    """One ledger line. Tally's XML writes debits as negative amounts with ISDEEMEDPOSITIVE=Yes, credits positive."""
    el = ET.SubElement(voucher, "ALLLEDGERENTRIES.LIST")
    _text(el, "LEDGERNAME", ledger)
    _text(el, "ISDEEMEDPOSITIVE", "Yes" if amount < 0 else "No")
    _text(el, "AMOUNT", f"{amount:.2f}")
    return el


def voucher_entries(result: ExtractionResult, ledgers: TallyLedgers) -> list[tuple[str, float]]:
    """(ledger, amount) for a purchase: the supplier is credited the total; purchase, input taxes and any round-off
    are debited. The amounts always sum to zero."""
    inv = result.invoice
    debits = [(ledgers.purchase, inv.subtotal)] + [
        (getattr(ledgers, t), getattr(inv, t)) for t in ("cgst", "sgst", "igst") if getattr(inv, t)]
    round_off = round(inv.total - sum(a for _, a in debits), 2)
    if round_off:
        debits.append((ledgers.round_off, round_off))
    return [(inv.seller_name, round(inv.total, 2))] + [(name, -round(a, 2)) for name, a in debits]


def _tally_vouchers(rows: list[_Row], ledgers: TallyLedgers, company: str | None) -> tuple[bytes, int, list[str]]:
    envelope, data = _envelope("Vouchers", company)
    count, skipped = 0, []
    for r in rows:
        inv = r.result.invoice
        problem = tally_problem(r.result)
        if problem:
            skipped.append(f"{inv.seller_name or '?'} {inv.invoice_number or r.doc['id']}: {problem}")
            continue
        day = inv.invoice_date.replace("-", "")
        voucher = ET.SubElement(ET.SubElement(data, "TALLYMESSAGE", {"xmlns:UDF": "TallyUDF"}), "VOUCHER",
                                {"VCHTYPE": "Purchase", "ACTION": "Create"})
        _text(voucher, "DATE", day)
        _text(voucher, "VOUCHERTYPENAME", "Purchase")
        _text(voucher, "REFERENCE", inv.invoice_number)  # the supplier's invoice number
        _text(voucher, "REFERENCEDATE", day)
        _text(voucher, "PARTYLEDGERNAME", inv.seller_name)
        if inv.seller_gstin:
            _text(voucher, "PARTYGSTIN", inv.seller_gstin)
        _text(voucher, "NARRATION", f"From invoicelens, document {r.doc['id']} ({r.doc['filename']})")
        _text(voucher, "PERSISTEDVIEW", "Accounting Voucher View")
        for i, (ledger, amount) in enumerate(voucher_entries(r.result, ledgers)):
            el = _entry(voucher, ledger, amount)
            if i == 0:  # the supplier's line: record it against this bill, so payments can be matched to it
                bill = ET.SubElement(el, "BILLALLOCATIONS.LIST")
                _text(bill, "NAME", inv.invoice_number)
                _text(bill, "BILLTYPE", "New Ref")
                _text(bill, "AMOUNT", f"{amount:.2f}")
        count += 1
    return _xml(envelope), count, skipped


def _tally_ledgers(rows: list[_Row], ledgers: TallyLedgers) -> tuple[bytes, int]:
    envelope, data = _envelope("All Masters", None)
    suppliers: dict[str, str | None] = {}
    for r in rows:
        inv = r.result.invoice
        if inv.seller_name and tally_problem(r.result) is None:
            suppliers.setdefault(inv.seller_name, inv.seller_gstin)
    for name, gstin in sorted(suppliers.items()):
        ledger = ET.SubElement(ET.SubElement(data, "TALLYMESSAGE", {"xmlns:UDF": "TallyUDF"}), "LEDGER",
                               {"NAME": name, "ACTION": "Create"})
        _text(ET.SubElement(ledger, "NAME.LIST"), "NAME", name)
        _text(ledger, "PARENT", ledgers.supplier_group)
        _text(ledger, "ISBILLWISEON", "Yes")
        if gstin:
            _text(ledger, "GSTREGISTRATIONTYPE", "Regular")
            _text(ledger, "PARTYGSTIN", gstin)
    return _xml(envelope), len(suppliers)
