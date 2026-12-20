"""Draw 14 fictional documents that aren't invoices, with the answers known: the general-document test set.

    uv run python evals/generate_docs.py        # free, offline

Rent and leave-and-licence agreements, offer letters, insurance schedules, a loan agreement, meeting minutes and
bank statements (one tampered: a balance doesn't follow from the row before it). Some come out as scans or phone
photos, with no text layer. Each document's label (evals/labels/general/<name>.json) holds:

- doc_type: what docproof should detect;
- fields: the right values for a field template (rent_agreement, offer_letter, insurance_policy, loan_agreement),
  null where the document doesn't say;
- questions: what to ask, what a right answer must contain, and the sentence that proves it; and questions the
  document can't answer.

Every name, company, address and number is made up.
"""

from __future__ import annotations

import json
import random
from datetime import date
from pathlib import Path

from generate import H, Page, W, to_image
from reportlab.lib.utils import simpleSplit

HERE = Path(__file__).parent
DOCS, LABELS = HERE / "docs" / "general", HERE / "labels" / "general"
MARGIN, WIDTH = 50, W - 100


def date_forms(iso: str) -> list[str]:
    """The ways a right answer might write a date."""
    d = date.fromisoformat(iso)
    month, short = d.strftime("%B"), d.strftime("%b")
    return [f"{d.day} {month} {d.year}", f"{month} {d.day}, {d.year}", f"{month} {d.day} {d.year}",
            f"{d.day} {short} {d.year}", f"{d.day}th {month}", iso, d.strftime("%d/%m/%Y"), d.strftime("%d-%m-%Y")]


def q(question: str, *expect: str | list[str], source: str = "", page: int = 1) -> dict:
    """A question whose right answer contains every item of `expect` (an item may be a list of alternatives)."""
    return {"q": question, "expect": [e if isinstance(e, list) else [e] for e in expect], "source": source,
            "page": page}


def none(question: str) -> dict:
    return {"q": question, "not_found": True}


# Each document: (text blocks, label). A block is a string (a paragraph), ("h", text) for a heading,
# ("kv", label, value) for a label-value row, ("row", cells) for a table row, or "PAGE" to start a new page.

def rent_pune() -> tuple[list, dict]:
    deposit = ("4. Security deposit. The Tenant has paid an interest-free security deposit of Rs. 1,00,000, which "
               "the Landlord shall refund within 15 days of the Tenant vacating the Premises, after deducting any "
               "unpaid dues.")
    rent = ("3. Rent. The Tenant shall pay a monthly rent of Rs. 28,500 (Rupees Twenty Eight Thousand Five Hundred "
            "only), payable in advance on or before the 7th day of each month.")
    upkeep = ("5. Maintenance. Society maintenance charges shall be paid by the Landlord. Electricity and piped gas "
              "bills shall be paid by the Tenant as per actual use.")
    notice = "7. Notice. Either party may end this agreement by giving one month's notice in writing."
    blocks = [
        ("h", "RENT AGREEMENT"),
        "This Rent Agreement is made at Pune on 12 April 2026 between Mr. Suresh Deshpande, residing at 14 Prabhat "
        "Road, Pune (the Landlord), and Ms. Kavya Iyer (the Tenant).",
        "1. Property. The Landlord lets to the Tenant the residential Flat No. 504, Ashoka Heights, Baner Road, "
        "Pune 411045 (the Premises).",
        "2. Term. This agreement is for a term of eleven months starting on 1 May 2026.",
        rent, deposit, upkeep,
        "6. Use. The Premises shall be used only as a residence by the Tenant and her family. The Tenant shall not "
        "sublet the Premises.",
        "PAGE",
        notice,
        "8. Repairs. Minor repairs costing up to Rs. 2,000 each shall be borne by the Tenant; major repairs shall be "
        "the responsibility of the Landlord.",
        "9. Pets. The Tenant may keep one small pet with the Landlord's prior written consent.",
        "Signed by the Landlord: Suresh Deshpande. Signed by the Tenant: Kavya Iyer.",
        "Witnesses: 1. Rahul Joshi 2. Meena Pillai",
    ]
    label = {
        "doc_type": "other", "template": "rent_agreement",
        "fields": {"landlord": "Suresh Deshpande", "tenant": "Kavya Iyer",
                   "property_address": "Flat No. 504, Ashoka Heights, Baner Road, Pune 411045",
                   "start_date": "2026-05-01", "term": ["eleven months", "11 months"], "monthly_rent": 28500,
                   "security_deposit": 100000, "rent_due_day": "7th", "rent_increase": None,
                   "lock_in_period": None, "notice_period": ["one month", "1 month"]},
        "questions": [
            q("Who pays the society maintenance charges?", "Landlord", source=upkeep),
            q("Within how many days must the security deposit be refunded?", "15", source=deposit),
            q("What is the monthly rent and by when is it due?", "28,500", "7th", source=rent),
            q("How much notice is needed to end the agreement?", ["one month", "1 month"], source=notice, page=2),
            q("Who signed as witnesses?", "Rahul Joshi", "Meena Pillai", source="Witnesses: 1. Rahul Joshi 2. Meena "
              "Pillai", page=2),
            none("Is a parking space included with the flat?"),
        ],
    }
    return blocks, label


def licence_mumbai() -> tuple[list, dict]:
    fee = ("3. The licence fee is Rs. 65,000 per month for the first 12 months and Rs. 69,000 per month for the "
           "remaining 12 months, payable by the 5th of each month.")
    lock = ("5. Neither party may end the licence during the first 12 months (the lock-in period). After that, either "
            "party may end it with two months' notice.")
    stamp = ("7. This agreement shall be registered, and the stamp duty and registration charges shall be shared "
             "equally by the Licensor and the Licensee.")
    blocks = [
        ("h", "LEAVE AND LICENCE AGREEMENT"),
        "This agreement is made at Mumbai on 20 February 2026 between Mrs. Farida Shaikh (the Licensor) and "
        "Mr. Arjun Malhotra (the Licensee).",
        "1. The Licensor grants the Licensee leave and licence to use Flat No. 12, Sea Breeze CHS, Carter Road, "
        "Bandra West, Mumbai 400050.",
        "2. The licence is for a period of 24 months from 1 March 2026.",
        fee,
        "4. The Licensee has paid a refundable deposit of Rs. 3,00,000.",
        lock,
        "6. The Licensee shall not make any structural changes to the flat.",
        stamp,
    ]
    label = {
        "doc_type": "other", "template": "rent_agreement",
        "fields": {"landlord": "Farida Shaikh", "tenant": "Arjun Malhotra",
                   "property_address": "Flat No. 12, Sea Breeze CHS, Carter Road, Bandra West, Mumbai 400050",
                   "start_date": "2026-03-01", "term": "24 months", "monthly_rent": 65000,
                   "security_deposit": 300000, "rent_due_day": "5th", "rent_increase": "69,000",
                   "lock_in_period": "12 months", "notice_period": ["two months", "2 months"]},
        "questions": [
            q("What will the licence fee be in the second year?", "69,000", source=fee),
            q("How long is the lock-in period?", "12 months", source=lock),
            q("Who pays the stamp duty and registration charges?", ["equally", "shared", "both"], source=stamp),
            none("What is the penalty for paying the licence fee late?"),
        ],
    }
    return blocks, label


def rent_bengaluru() -> tuple[list, dict]:
    term = "Term: 11 months from 15 June 2026. The rent will increase by 5% on renewal."
    deposit = "Deposit: Rs. 1,60,000 (five months' rent), refundable on vacating."
    blocks = [
        ("h", "RENT AGREEMENT"),
        ("kv", "Date:", "3 June 2026"),
        ("kv", "Landlord:", "Mr. Prakash Rao, owner of House No. 7, 2nd Cross, Indiranagar, Bengaluru 560038"),
        ("kv", "Tenant:", "Mr. Nikhil Verma"),
        "Rent: Rs. 32,000 per month, due on the 1st of every month.",
        deposit, term,
        "Notice: either party may end the agreement with 2 months' notice.",
    ]
    label = {
        "doc_type": "other", "template": "rent_agreement",
        "fields": {"landlord": "Prakash Rao", "tenant": "Nikhil Verma",
                   "property_address": "House No. 7, 2nd Cross, Indiranagar, Bengaluru 560038",
                   "start_date": "2026-06-15", "term": "11 months", "monthly_rent": 32000,
                   "security_deposit": 160000, "rent_due_day": "1st", "rent_increase": "5%",
                   "lock_in_period": None, "notice_period": "2 months"},
        "questions": [
            q("By how much will the rent increase on renewal?", "5%", source=term),
            q("How much is the deposit?", "1,60,000", source=deposit),
            none("Is the house furnished?"),
        ],
    }
    return blocks, label


def offer_northwind() -> tuple[list, dict]:
    pay = ("Your annual cost to company (CTC) will be Rs. 24,00,000, made up of fixed pay of Rs. 21,00,000 and a "
           "performance bonus of up to Rs. 3,00,000 a year.")
    notice = ("During probation either side may end the employment with 15 days' notice; after confirmation the "
              "notice period is 60 days.")
    perks = ("You will be eligible for 24 days of paid leave a year and health insurance cover of Rs. 5,00,000 for "
             "you and your family.")
    join = ("You are expected to join on 6 April 2026. You will be on probation for six months from your date of "
            "joining.")
    blocks = [
        ("h", "Northwind Analytics Private Limited"),
        "Plot 21, Hitech City, Hyderabad 500081",
        ("kv", "Date:", "2 March 2026"),
        ("kv", "To:", "Ms. Ananya Rao"),
        ("kv", "Subject:", "Offer of employment"),
        "Dear Ananya,",
        "We are pleased to offer you the position of Senior Data Engineer at Northwind Analytics Private Limited. "
        "Your place of work will be our Hyderabad office.",
        pay, join, notice, perks,
        "Please confirm your acceptance by signing and returning a copy of this letter by 16 March 2026, after which "
        "this offer lapses.",
        "Yours sincerely, Deepa Krishnan, Head of People",
    ]
    label = {
        "doc_type": "other", "template": "offer_letter",
        "fields": {"company": "Northwind Analytics", "candidate": "Ananya Rao", "designation": "Senior Data Engineer",
                   "joining_date": "2026-04-06", "annual_ctc": 2400000, "fixed_pay": 2100000,
                   "variable_pay": 300000, "probation_period": ["six months", "6 months"],
                   "notice_period": ["60 days", "15 days"], "location": "Hyderabad",
                   "offer_valid_until": "2026-03-16"},
        "questions": [
            q("How many days of paid leave does the offer include?", "24", source=perks),
            q("What is the notice period after confirmation?", "60 days", source=notice),
            q("How much is the health insurance cover?", "5,00,000", source=perks),
            q("What is Ananya Rao's joining date?", date_forms("2026-04-06"), source=join),
            none("Does the job allow working from home?"),
        ],
    }
    return blocks, label


def offer_hotel() -> tuple[list, dict]:
    report = ("Please report to the General Manager, Mr. Vikram Singh, at 9:30 am on your joining date.")
    stay = "Accommodation will be provided on the hotel premises, and meals while on duty are free."
    blocks = [
        ("h", "BLUE LOTUS HOTELS LIMITED"),
        ("h", "Appointment Letter"),
        ("kv", "Date:", "10 January 2026"),
        ("kv", "To:", "Mr. Rohan Gupta"),
        "We are glad to appoint you as Front Office Manager at our property in Jaipur, with effect from "
        "1 February 2026.",
        "Your annual CTC will be Rs. 7,80,000, all of it fixed.",
        stay,
        "You will be on probation for three months. Either party may end the appointment by giving one month's "
        "notice.",
        report,
        "This offer is valid until 20 January 2026.",
    ]
    label = {
        "doc_type": "other", "template": "offer_letter",
        "fields": {"company": "Blue Lotus Hotels", "candidate": "Rohan Gupta", "designation": "Front Office Manager",
                   "joining_date": "2026-02-01", "annual_ctc": 780000, "fixed_pay": 780000, "variable_pay": [None, 0],
                   "probation_period": ["three months", "3 months"], "notice_period": ["one month", "1 month"],
                   "location": "Jaipur", "offer_valid_until": "2026-01-20"},
        "questions": [
            q("Who should Rohan report to on his first day, and at what time?", "Vikram Singh", "9:30", source=report),
            q("Is accommodation provided?", ["hotel premises", "on the premises"], source=stay),
            none("How many days of leave does Rohan get?"),
        ],
    }
    return blocks, label


def policy_health() -> tuple[list, dict]:
    waiting = ("Waiting period: 30 days for illnesses (except accidents) and 2 years for named ailments such as "
               "cataract and hernia.")
    room = "Room rent: up to 1% of the sum insured per day."
    premium = "Premium before GST: Rs. 24,000"
    blocks = [
        ("h", "SURAKSHA GENERAL INSURANCE COMPANY LIMITED"),
        ("h", "Health Insurance Policy Schedule"),
        ("kv", "Policy number:", "SGI/HL/2026/0045821"),
        ("kv", "Policyholder:", "Mr. Anil Menon, 22 Lake View Road, Kochi 682020"),
        ("kv", "Insured persons:", "Anil Menon (46) and Aditya Menon (15)"),
        ("kv", "Nominee:", "Mrs. Sunita Menon (spouse)"),
        ("kv", "Period of insurance:", "1 April 2026 to 31 March 2027"),
        ("kv", "Sum insured:", "Rs. 10,00,000 (family floater)"),
        ("kv", "Deductible:", "Rs. 25,000 per policy year"),
        premium,
        "Total premium (including GST at 18%): Rs. 28,320",
        waiting, room,
        "Cashless treatment is available at network hospitals; at other hospitals, claims are reimbursed within 30 "
        "days of receiving all documents.",
    ]
    label = {
        "doc_type": "other", "template": "insurance_policy",
        "fields": {"insurer": "Suraksha General Insurance", "policy_number": "SGI/HL/2026/0045821",
                   "insured": "Anil Menon", "start_date": "2026-04-01", "end_date": "2027-03-31",
                   "sum_insured": 1000000, "premium": 28320, "deductible": 25000, "nominee": "Sunita Menon"},
        "questions": [
            q("How long is the waiting period for cataract surgery?", ["2 years", "two years"], source=waiting),
            q("What is the room rent limit?", "1%", source=room),
            q("What is the premium before GST?", "24,000", source=premium),
            none("Does the policy cover dental treatment?"),
        ],
    }
    return blocks, label


def policy_motor() -> tuple[list, dict]:
    vehicle = "Vehicle: Kestrel Aria 1.5 petrol, registration MH-31-FK-4402, manufactured 2024"
    ncb = "No claim bonus: 25%"
    addons = "Add-on covers: zero depreciation, roadside assistance"
    nominee = "Nominee: Mr. Kunal Bhatt"
    blocks = [
        ("h", "NAVYUG MOTOR INSURANCE LIMITED"),
        ("h", "Private Car Package Policy: Certificate of Insurance and Schedule"),
        ("kv", "Policy number:", "NMI-PC-7781203"),
        ("kv", "Insured:", "Ms. Pooja Bhatt, 9 Civil Lines, Nagpur 440001"),
        vehicle,
        ("kv", "Period of insurance:", "15 August 2026 to 14 August 2027"),
        ("kv", "Insured declared value (IDV):", "Rs. 11,40,000"),
        ("kv", "Total premium payable:", "Rs. 21,946 (including GST)"),
        ("kv", "Compulsory deductible:", "Rs. 1,000 per claim"),
        ncb, addons, nominee,
    ]
    label = {
        "doc_type": "other", "template": "insurance_policy",
        "fields": {"insurer": "Navyug Motor Insurance", "policy_number": "NMI-PC-7781203", "insured": "Pooja Bhatt",
                   "start_date": "2026-08-15", "end_date": "2027-08-14", "sum_insured": 1140000, "premium": 21946,
                   "deductible": 1000, "nominee": "Kunal Bhatt"},
        "questions": [
            q("What is the registration number of the car?", "MH-31-FK-4402", source=vehicle),
            q("What is the no claim bonus?", "25%", source=ncb),
            q("Which add-on covers are included?", "zero depreciation", "roadside assistance", source=addons),
            none("Who is the car's financier?"),
        ],
    }
    return blocks, label


def loan_tractor() -> tuple[list, dict]:
    guarantor = "7. Guarantor. Mr. Sanjay Patil has agreed to guarantee the repayment of the loan."
    default = ("6. Default. If any instalment remains unpaid for more than 30 days, penal interest of 2% per annum "
               "shall be charged on the overdue amount.")
    purpose = ("1. Loan. The Lender agrees to lend the Borrower Rs. 8,00,000 (Rupees Eight Lakh only) for the "
               "purchase of a tractor.")
    blocks = [
        ("h", "LOAN AGREEMENT"),
        "This agreement is made on 5 May 2026 between Sahyadri Co-operative Bank Ltd., Kolhapur (the Lender) and "
        "Mr. Mahesh Patil (the Borrower).",
        purpose,
        "2. Interest. Interest shall be charged at 10.5% per annum on a reducing balance basis.",
        "3. Repayment. The loan shall be repaid in 60 equal monthly instalments of Rs. 17,195 each, the first "
        "falling due on 10 June 2026.",
        "4. Security. The loan is secured by hypothecation of the tractor and a mortgage of the Borrower's "
        "agricultural land, survey No. 112, Village Kagal.",
        "5. Prepayment. The Borrower may prepay the loan in full at any time; a prepayment charge of 2% of the "
        "outstanding principal applies if it is prepaid within the first 12 months, and nil after that.",
        default, guarantor,
    ]
    label = {
        "doc_type": "other", "template": "loan_agreement",
        "fields": {"lender": "Sahyadri Co-operative Bank", "borrower": "Mahesh Patil", "loan_amount": 800000,
                   "interest_rate": "10.5%",
                   "tenure": ["60 months", "60 monthly", "60 equal", "60 instalments", "5 years"],
                   "emi": 17195, "first_emi_date": "2026-06-10", "prepayment_charges": "2%", "collateral": "tractor"},
        "questions": [
            q("Who is the guarantor?", "Sanjay Patil", source=guarantor),
            q("What happens if an instalment is unpaid for more than 30 days?", "2%", source=default),
            q("What is the loan for?", "tractor", source=purpose),
            none("What is the processing fee?"),
        ],
    }
    return blocks, label


def minutes_board() -> tuple[list, dict]:
    lease = ("4. Mr. Imran Qureshi was authorised to sign the lease for the Jaipur office, at a rent not exceeding "
             "Rs. 1,20,000 per month.")
    laminator = ("2. The Board approved the purchase of a solar panel laminator from Suncraft Machines for "
                 "Rs. 48,00,000, to be funded from internal accruals.")
    price = "5. The proposal to raise prices by 4% was deferred to the next meeting."
    nxt = "6. The next meeting will be held on 20 June 2026."
    blocks = [
        ("h", "MINUTES OF THE BOARD MEETING OF ORBIT SOLAR SYSTEMS PRIVATE LIMITED"),
        "Held on 18 March 2026 at 11:00 am at the registered office, Ahmedabad.",
        "Present: Mr. Hitesh Shah (Chairman), Ms. Radhika Nair (Director), Mr. Imran Qureshi (Director). In "
        "attendance: Ms. Leela Joshi (Company Secretary).",
        "1. The minutes of the previous meeting, held on 15 December 2025, were read and approved.",
        laminator,
        "3. The Board approved opening a branch office in Jaipur from 1 May 2026.",
        lease, price, nxt,
        "The meeting ended at 12:45 pm with a vote of thanks to the Chair.",
    ]
    label = {
        "doc_type": "other", "template": None, "fields": {},
        "questions": [
            q("Who was authorised to sign the Jaipur office lease?", "Imran Qureshi", source=lease),
            q("How much was approved for the laminator?", "48,00,000", source=laminator),
            q("What was decided about raising prices?", "deferred", source=price),
            q("When is the next board meeting?", date_forms("2026-06-20"), source=nxt),
            none("Who proposed opening the Jaipur branch?"),
        ],
    }
    return blocks, label


def minutes_society() -> tuple[list, dict]:
    share = ("2. Each flat will pay a one-time contribution of Rs. 29,000 towards the painting, in two instalments "
             "due on 1 September and 1 November 2026.")
    upkeep = "3. The monthly maintenance charge will rise from Rs. 3,200 to Rs. 3,500 from October 2026."
    treasurer = "5. Mrs. Shalini Kulkarni was elected treasurer in place of Mr. Ravi Menon, who resigned."
    blocks = [
        ("h", "GREENFIELD CO-OPERATIVE HOUSING SOCIETY LTD."),
        "Minutes of the Special General Body Meeting held on 9 August 2026",
        "Members present: 46 out of 64.",
        "1. The members resolved to repaint the exterior of all three buildings. The contract was awarded to Shree "
        "Ganesh Painters for Rs. 18,60,000.",
        share, upkeep,
        "4. Visitors' vehicles may not be parked inside the compound after 10 pm.",
        treasurer,
    ]
    label = {
        "doc_type": "other", "template": None, "fields": {},
        "questions": [
            q("How much will each flat contribute to the painting?", "29,000", source=share),
            q("What will the new maintenance charge be, and from when?", "3,500", "October", source=upkeep),
            q("Who is the new treasurer?", "Shalini Kulkarni", source=treasurer),
            none("When will the painting work be finished?"),
        ],
    }
    return blocks, label


def statement(bank: str, holder: str, account: str, month: str, period: tuple[str, str], opening: float,
              rows: list[tuple], tamper_row: int | None = None) -> tuple[list, dict]:
    """rows: (date, description, debit, credit). Balances are computed; tamper_row prints a wrong one from there."""
    balance, printed, table = opening, opening, []
    for i, (d, desc, debit, credit) in enumerate(rows):
        balance = round(balance + (credit or 0) - (debit or 0), 2)
        printed = round(printed + (credit or 0) - (debit or 0) + (10000 if i == tamper_row else 0), 2)
        table.append((d, desc, debit, credit, printed))
    money = lambda v: f"{v:,.2f}" if v else ""  # noqa: E731
    blocks = [("h", bank), "Statement of Account", ("kv", "Account holder:", holder), ("kv", "Account No:", account),
              ("kv", "Period:", f"{period[0]} to {period[1]}"),
              ("row", ["Opening Balance", "", "", "", money(opening)]),
              ("row", ["Date", "Description", "Debit", "Credit", "Balance"])]
    blocks += [("row", [d, desc, money(dr), money(cr), money(bal)]) for d, desc, dr, cr, bal in table]
    blocks.append(("row", ["Closing Balance", "", "", "", money(printed)]))
    debits = [r[2] for r in rows if r[2]]
    credits = [r[3] for r in rows if r[3]]
    largest = max(rows, key=lambda r: r[2] or 0)
    label = {
        "doc_type": "bank_statement", "template": None, "fields": {},
        "statement": {"opening_balance": opening, "closing_balance": printed, "transactions": len(rows),
                      "sum_debits": round(sum(debits), 2), "sum_credits": round(sum(credits), 2),
                      "tampered": tamper_row is not None},
        "questions": [
            q(f"How much was spent in total in {month}?", f"{sum(debits):,.2f}"),
            q("What was the closing balance?", f"{printed:,.2f}", source=f"Closing Balance {money(printed)}"),
            q("What was the largest payment?", f"{largest[2]:,.2f}"),
            none("What is the account's overdraft limit?"),
        ],
    }
    return blocks, label


FILLER = [
    "The Lessee shall keep the Premises in good and tenantable condition, fair wear and tear excepted.",
    "Nothing in this clause shall prejudice any other right or remedy of either party under this Deed.",
    "The parties shall act reasonably and in good faith in giving any consent or approval required by this clause.",
    "Any notice under this clause shall be in writing and delivered by hand, by registered post or by email.",
    "The Lessee shall comply with all applicable laws, rules and the bye-laws of the building in this regard.",
    "The Lessor shall not unreasonably withhold or delay any consent sought by the Lessee under this clause.",
    "The obligations in this clause shall bind the successors and permitted assigns of the parties.",
    "Where the Lessee fails to perform this obligation, the Lessor may perform it and recover the reasonable cost.",
    "The Lessee shall indemnify the Lessor against any loss arising from a breach of this clause by the Lessee.",
    "This clause shall survive the expiry or earlier termination of the lease to the extent stated in it.",
    "The Lessor or its agents may inspect the Premises at reasonable times after giving prior notice.",
    "The Lessee shall promptly inform the Lessor of any defect or damage that comes to its notice.",
    "Headings are for convenience only and do not affect the meaning of this clause.",
    "Any approval given under this clause applies only to the matter for which it is given.",
    "The Lessee shall not do anything that may invalidate the insurance of the building.",
    "The parties shall keep the terms of this Deed confidential, except as required by law.",
]
TOPICS = ["Definitions", "Grant of lease", "Term", "Lock-in", "Handover", "Fit-out period", "Rent", "Payment",
          "Taxes", "Security deposit", "Common area maintenance", "Utilities", "Use of premises", "Signage",
          "Alterations", "Repairs by the Lessor", "Repairs by the Lessee", "Access", "Assignment", "Sub-letting",
          "Compliance", "Fire safety", "Insurance", "Indemnity", "Damage to the building", "Quiet enjoyment",
          "Lessor's covenants", "Lessee's covenants", "Default", "Interest on late payment", "Termination",
          "Surrender", "Holding over", "Removal of fittings", "Registration", "Stamp duty", "Car parking",
          "Visitors", "Hours of operation", "Waste disposal", "Pest control", "Housekeeping", "Security",
          "Lifts", "Air conditioning", "Power back-up", "Water supply", "Force majeure", "Notices",
          "Arbitration", "Governing law", "Jurisdiction", "Severability", "Waiver", "Entire agreement",
          "Amendments", "Delayed possession", "Costs", "Counterparts", "Execution"]


def lease_long() -> tuple[list, dict]:
    """A 60-clause commercial lease, 10 pages and over 40,000 characters: too long to read whole, so a
    question about it searches it. The answers sit in five clauses spread through it."""
    rng = random.Random(5)
    facts = {
        7: "The monthly rent for the first year is Rs. 4,85,000, and it shall escalate by 6% at the start of each "
           "subsequent year of the term.",
        23: "The Lessee shall maintain public liability insurance of not less than Rs. 2,00,00,000 at all times.",
        37: "The Lessee may use up to 14 car parking spaces in the basement at no extra charge.",
        50: "Any dispute shall be referred to arbitration by a sole arbitrator, and the seat of arbitration shall be "
            "Mumbai.",
        57: "If possession is delayed beyond 1 July 2026, the Lessor shall pay the Lessee compensation of Rs. 15,000 "
            "for each day of delay.",
    }
    blocks: list = [("h", "COMMERCIAL LEASE DEED"),
                    "This Lease Deed is made at Pune on 2 March 2026 between Raghav Estates LLP (the Lessor) and "
                    "Pinecrest Foods Private Limited (the Lessee) for Unit 4B, Trade Tower, Senapati Bapat Road, "
                    "Pune 411016 (the Premises)."]
    for n, topic in enumerate(TOPICS, start=1):
        body = rng.sample(FILLER, 8)
        if n in facts:
            body.insert(rng.randint(1, 6), facts[n])
        blocks.append(f"{n}. {topic}. " + " ".join(body))
    label = {
        "doc_type": "other", "template": None, "fields": {},
        "questions": [
            q("By how much does the rent escalate each year?", "6%", source=facts[7]),
            q("How much public liability insurance must the Lessee keep?", "2,00,00,000", source=facts[23]),
            q("How many car parking spaces can the Lessee use?", "14", source=facts[37]),
            q("Where is the seat of arbitration?", "Mumbai", source=facts[50]),
            q("What compensation is due if possession is delayed?", "15,000", source=facts[57]),
            none("Is the Lessee allowed to sell alcohol on the Premises?"),
        ],
    }
    return blocks, label


DOCUMENTS = {
    "lease-long": (lease_long, "digital"),
    "rent-pune": (rent_pune, "digital"),
    "licence-mumbai": (licence_mumbai, "scan"),
    "rent-bengaluru": (rent_bengaluru, "photo"),
    "offer-northwind": (offer_northwind, "digital"),
    "offer-hotel": (offer_hotel, "scan"),
    "policy-health": (policy_health, "digital"),
    "policy-motor": (policy_motor, "digital"),
    "loan-tractor": (loan_tractor, "digital"),
    "minutes-board": (minutes_board, "digital"),
    "minutes-society": (minutes_society, "scan"),
    "statement-april": (lambda: statement(
        "DECCAN URBAN CO-OPERATIVE BANK", "Neha Kulkarni", "XXXXXX7781", "April", ("01/04/2026", "30/04/2026"),
        42350.00, [("02/04/2026", "Salary April", None, 85000.00), ("04/04/2026", "Rent transfer", 28500.00, None),
                   ("09/04/2026", "Electricity bill", 2140.00, None), ("15/04/2026", "SIP mutual fund", 10000.00, None),
                   ("21/04/2026", "UPI grocery", 4365.50, None), ("28/04/2026", "Interest", None, 312.00)]), "digital"),
    "statement-may": (lambda: statement(
        "KONKAN MERCANTILE BANK", "Rakesh Yadav", "XXXXXX2290", "May", ("01/05/2026", "31/05/2026"), 15200.00,
        [("03/05/2026", "NEFT from Arora Traders", None, 40000.00), ("06/05/2026", "ATM withdrawal", 5000.00, None),
         ("11/05/2026", "School fees", 18750.00, None), ("19/05/2026", "Insurance premium", 6420.00, None),
         ("26/05/2026", "UPI pharmacy", 1185.00, None)]), "scan"),
    "statement-tampered": (lambda: statement(
        "DECCAN URBAN CO-OPERATIVE BANK", "Sunil Chavan", "XXXXXX5134", "June", ("01/06/2026", "30/06/2026"),
        10000.00, [("05/06/2026", "Salary June", None, 60000.00), ("08/06/2026", "Rent transfer", 22000.00, None),
                   ("14/06/2026", "Card payment", 7500.00, None), ("22/06/2026", "Transfer to Ravi", 5000.00, None),
                   ("29/06/2026", "Phone bill", 999.00, None)], tamper_row=3), "digital"),
}

# Questions over all the documents at once, not one chosen document: the search has to find the right one.
ACROSS = [
    {**q("What is Ananya Rao's joining date?", date_forms("2026-04-06")), "docs": ["offer-northwind"]},
    {**q("Who is the nominee on Pooja Bhatt's car insurance?", "Kunal Bhatt"), "docs": ["policy-motor"]},
    {**q("What will the monthly maintenance charge at Greenfield society be?", "3,500"), "docs": ["minutes-society"]},
    {**q("Who is the guarantor for Mahesh Patil's loan?", "Sanjay Patil"), "docs": ["loan-tractor"]},
    {**none("What is the interest rate on Neha Kulkarni's home loan?"), "docs": []},
]


def draw(path: Path, blocks: list) -> None:
    page = Page(path)
    c, y = page.c, H - 60
    for block in blocks:
        if block == "PAGE" or y < 80:
            c.showPage()
            y = H - 60
            if block == "PAGE":
                continue
        if isinstance(block, str):
            for line in simpleSplit(block, "Helvetica", 10, WIDTH):
                if y < 60:
                    c.showPage()
                    y = H - 60
                c.setFont("Helvetica", 10)
                c.drawString(MARGIN, y, line)
                y -= 14
            y -= 6
        elif block[0] == "h":
            page.text(W / 2, y, block[1], 13, bold=True, align="center")
            y -= 22
        elif block[0] == "kv":
            page.text(MARGIN, y, block[1], 10, bold=True)
            c.setFont("Helvetica", 10)
            for line in simpleSplit(block[2], "Helvetica", 10, WIDTH - 170):
                c.drawString(MARGIN + 170, y, line)
                y -= 14
            y -= 2
        elif block[0] == "row":
            for x, cell, align in zip((MARGIN, MARGIN + 80, 375, 460, W - MARGIN), block[1],
                                      ("left", "left", "right", "right", "right"), strict=True):
                if cell:
                    page.text(x, y, cell, 9, align=align)
            y -= 15
    page.save()


def main() -> None:
    rng = random.Random(11)
    DOCS.mkdir(parents=True, exist_ok=True)
    LABELS.mkdir(parents=True, exist_ok=True)
    for old in [*DOCS.iterdir(), *LABELS.iterdir()]:
        old.unlink()
    for name, (make, variant) in DOCUMENTS.items():
        blocks, label = make()
        pdf = DOCS / f"{name}.pdf"
        draw(pdf, blocks)
        if variant != "digital":
            to_image(pdf, DOCS / f"{name}.jpg", rng, variant, {})  # first page only: these are all one page
        label["variant"] = variant
        (LABELS / f"{name}.json").write_text(json.dumps(label, indent=2, ensure_ascii=False))
    (LABELS / "_across.json").write_text(json.dumps(ACROSS, indent=2, ensure_ascii=False))
    print(f"wrote {len(DOCUMENTS)} documents to {DOCS} and their labels to {LABELS}")


if __name__ == "__main__":
    main()
