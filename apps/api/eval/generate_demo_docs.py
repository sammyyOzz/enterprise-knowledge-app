"""
Generates the demo document pack for a fictional company, "Aldermoor Systems".

    uv run --package api python apps/api/eval/generate_demo_docs.py

The facts in these documents are the single source of truth for eval/questions.json, so
re-generating is safe: the output is deterministic. Requires python-docx and pymupdf, which
the API already depends on.
"""

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
from docx import Document as DocxDocument

OUT = Path(__file__).parent / "demo_docs"
NOTE = "Sample data for demonstration. Aldermoor Systems is a fictional company."


# ----------------------------------------------------------------------------- content model
# A block is: a paragraph (str), ("bullets", [str]), ("table", [header], [[row], ...]) or ("code", str)
@dataclass
class Section:
    level: int  # 1 or 2
    heading: str
    blocks: list = field(default_factory=list)


@dataclass
class DocSpec:
    title: str
    subtitle: str
    sections: list[Section]


def S(level: int, heading: str, *blocks) -> Section:
    return Section(level, heading, list(blocks))


def table(header: list[str], *rows: list[str]):
    return ("table", header, [list(r) for r in rows])


def bullets(*items: str):
    return ("bullets", list(items))


# ----------------------------------------------------------------------------- the documents
LEAVE_2025 = DocSpec(
    "Leave Policy 2025",
    "Aldermoor Systems. Effective 1 January 2025. Owner: People Team.",
    [
        S(1, "1. Purpose and scope",
          "This policy explains the leave that Aldermoor Systems employees are entitled to and how to request it. "
          "It applies to all full-time employees in the Lagos, Nairobi and London offices. Part-time employees receive leave pro rata."),
        S(1, "2. Annual leave"),
        S(2, "2.1 Entitlement",
          "Annual leave is earned per leave year, which runs from 1 January to 31 December. The number of paid working days depends on length of service, as shown below.",
          table(["Length of service", "Annual leave"],
                ["Under 1 year", "1.5 days for each month worked"],
                ["1 to 3 years", "20 days"],
                ["4 to 6 years", "23 days"],
                ["7 years or more", "25 days"])),
        S(2, "2.2 Carry-over",
          "Employees may carry over up to 5 unused days into the next leave year. Carried-over days must be taken by 31 March; any days not taken by then are forfeited."),
        S(2, "2.3 Requesting leave",
          "Leave of 5 working days or more must be requested at least 10 working days in advance through PeopleHub. Your manager will approve or decline the request within 3 working days."),
        S(1, "3. Sick leave",
          "Employees receive 10 paid sick days per leave year. Tell your manager before 9:30 on the first day of absence. "
          "A medical certificate is required for any absence longer than 3 consecutive working days."),
        S(1, "4. Parental leave",
          "The primary caregiver receives 12 weeks of leave on full pay. The secondary caregiver receives 2 weeks of leave on full pay. "
          "Parental leave must start within 6 months of the birth or adoption."),
        S(1, "5. Bereavement leave",
          "Employees receive 3 paid days following the death of an immediate family member (spouse, partner, parent, child or sibling)."),
        S(1, "6. Unpaid leave",
          "With the approval of a department head, employees may take up to 20 working days of unpaid leave per leave year."),
        S(1, "7. Leave on termination",
          "Accrued annual leave that has not been taken is paid out when employment ends, at the employee's basic daily rate. "
          "Outside of termination, unused leave beyond the carry-over limit is not paid out."),
    ],
)

LEAVE_2026 = DocSpec(
    "Leave Policy 2026",
    "Aldermoor Systems. Effective 1 January 2026. Owner: People Team.",
    [
        S(1, "1. Purpose and scope",
          "This policy explains the leave that Aldermoor Systems employees are entitled to and how to request it. "
          "It applies to all full-time employees in the Lagos, Nairobi and London offices. Part-time employees receive leave pro rata."),
        S(1, "2. Annual leave"),
        S(2, "2.1 Entitlement",
          "Annual leave is earned per leave year, which runs from 1 January to 31 December. The number of paid working days depends on length of service, as shown below.",
          table(["Length of service", "Annual leave"],
                ["Under 1 year", "1.75 days for each month worked"],
                ["1 to 3 years", "22 days"],
                ["4 to 6 years", "25 days"],
                ["7 years or more", "27 days"])),
        S(2, "2.2 Carry-over",
          "Employees may carry over up to 10 unused days into the next leave year. Carried-over days must be taken by 30 April; any days not taken by then are forfeited."),
        S(2, "2.3 Requesting leave",
          "Leave of 5 working days or more must be requested at least 7 working days in advance through PeopleHub. Your manager will approve or decline the request within 2 working days."),
        S(1, "3. Wellbeing days",
          "From 2026, every employee receives 2 paid wellbeing days per leave year in addition to annual leave. No reason needs to be given. Wellbeing days cannot be carried over."),
        S(1, "4. Sick leave",
          "Employees receive 12 paid sick days per leave year. Tell your manager before 9:30 on the first day of absence. "
          "A medical certificate is required for any absence longer than 2 consecutive working days."),
        S(1, "5. Parental leave",
          "The primary caregiver receives 16 weeks of leave on full pay. The secondary caregiver receives 4 weeks of leave on full pay. "
          "Parental leave must start within 6 months of the birth or adoption."),
        S(1, "6. Bereavement leave",
          "Employees receive 5 paid days following the death of an immediate family member (spouse, partner, parent, child or sibling). "
          "They receive 2 paid days following the death of an extended family member (grandparent, aunt, uncle or in-law)."),
        S(1, "7. Unpaid leave",
          "With the approval of a department head, employees may take up to 30 working days of unpaid leave per leave year."),
        S(1, "8. Leave on termination",
          "Accrued annual leave that has not been taken is paid out when employment ends, at the employee's basic daily rate. "
          "Outside of termination, unused leave beyond the carry-over limit is not paid out."),
    ],
)

EXPENSE = DocSpec(
    "Expense and Travel Policy",
    "Aldermoor Systems. Version 3.2, effective 1 March 2026. Owner: Finance.",
    [
        S(1, "1. Principles",
          "Employees should spend company money as carefully as their own. Expenses must be business-related, reasonable and supported by evidence."),
        S(1, "2. Submitting claims"),
        S(2, "2.1 How and when",
          "Submit claims through the Expenso portal within 30 days of the expense date. Claims submitted later than 30 days are rejected unless the Finance Director approves an exception. "
          "Approved claims are reimbursed within 10 working days."),
        S(2, "2.2 Receipts",
          "A receipt or invoice is required for every expense over $25. For smaller amounts, a short description in Expenso is enough."),
        S(2, "2.3 Forms",
          bullets("Form EX-14: request for a travel advance (cash paid before a trip).",
                  "Form EX-22: mileage claim when using a personal car for business.",
                  "Form EX-31: request to exceed a spending limit.")),
        S(1, "3. Approval limits",
          "Every claim must be approved before it is paid. The approver depends on the amount.",
          table(["Claim amount (USD)", "Approver"],
                ["Up to $200", "Line manager"],
                ["$201 to $1,000", "Department head"],
                ["$1,001 to $5,000", "Finance Director"],
                ["Over $5,000", "Chief Financial Officer"])),
        S(1, "4. Travel"),
        S(2, "4.1 Flights",
          "Book economy class for flights shorter than 6 hours. Premium economy is allowed for flights of 6 hours or more. Business class requires written approval from the Chief Financial Officer."),
        S(2, "4.2 Hotels",
          "The nightly hotel limit is $250 in Tier 1 cities (London, New York and Singapore) and $160 in all other cities."),
        S(2, "4.3 Meals and local transport",
          "The meal allowance is $55 per day on travel days. Rent compact cars only. Taxis and ride-hailing are allowed when public transport is unavailable or unsafe."),
        S(1, "5. Client entertainment",
          "Client entertainment is limited to $75 per person per event. Events with a total cost above $500 need prior approval from the department head."),
        S(1, "6. Expenses that are not reimbursed",
          bullets("Alcohol, except during approved client entertainment.",
                  "Fines and penalties, including parking and traffic fines.",
                  "Personal travel added to a business trip.",
                  "Upgrades beyond the limits in section 4.")),
        S(1, "7. Corporate cards",
          "Report a lost or stolen corporate card to the Finance Helpdesk within 24 hours. Email finance-helpdesk@aldermoor.example or call extension 4100."),
    ],
)

IT_SECURITY = DocSpec(
    "IT Security Policy",
    "Aldermoor Systems. Version 2.4, effective 1 February 2026. Owner: Security team.",
    [
        S(1, "1. Accounts and passwords",
          "Passwords must be at least 14 characters long and must be unique to each system. All employees must use VaultKey, the company password manager. "
          "Passwords are changed only when a compromise is suspected, not on a fixed schedule.",
          "Multi-factor authentication (MFA) is required on every company system. Administrators must use hardware security keys (FIDO2) instead of phone-based codes."),
        S(1, "2. Laptops and devices",
          "All company laptops must have full-disk encryption turned on. Screens lock automatically after 5 minutes of inactivity. "
          "USB storage devices are blocked by default; request an exception with Form SEC-9.",
          "To check that disk encryption is on for a Mac, run this command in Terminal:",
          ("code", "fdesetup status"),
          "Report a lost or stolen device to the Security Desk within 2 hours. Email security@aldermoor.example or call extension 5000."),
        S(1, "3. Patching and vulnerabilities",
          "Critical vulnerabilities must be patched within 72 hours. High-severity vulnerabilities must be patched within 14 days. Medium and low severity vulnerabilities must be patched within 30 days."),
        S(1, "4. Data classification",
          "Company data has four levels: Public, Internal, Confidential and Restricted. "
          "Restricted data (customer personal data, payroll and financial records) must never be stored on personal devices or sent through personal email accounts."),
        S(1, "5. Software and vendors",
          "New software must be approved by the Security team before it is installed. Request approval with Form SEC-7. Vendors that handle Confidential or Restricted data need a security review."),
        S(1, "6. Incident response",
          "Incidents are rated SEV1 (service outage or data breach), SEV2 (major degradation) or SEV3 (minor issue). "
          "For a SEV1 incident, the on-call incident commander must be engaged within 15 minutes. "
          "Do not investigate a suspected breach yourself; report it to the Security Desk."),
    ],
)

REMOTE = DocSpec(
    "Remote and Hybrid Work Policy",
    "Aldermoor Systems. Effective 1 January 2026. Owner: People Team.",
    [
        S(1, "1. Eligibility",
          "Employees become eligible for hybrid work after completing 3 months of employment. Hybrid employees may work remotely up to 3 days per week. "
          "Fully remote arrangements require approval from the department head and the People Team."),
        S(1, "2. Core hours",
          "Everyone must be available between 10:00 and 15:00 West Africa Time (WAT), regardless of where they work. Meetings with several people should be scheduled inside these hours."),
        S(1, "3. Home office support",
          "New remote and hybrid employees receive a one-time home office stipend of $400 for equipment such as a monitor, chair or desk. "
          "Employees working from home also receive a monthly internet allowance of $30. Co-working space memberships are not reimbursed unless the department head approves them in advance."),
        S(1, "4. Working from another country",
          "Employees may work from another country for up to 20 working days per calendar year. This requires approval from both the People Team and the Legal team at least 30 days before the trip, because of tax and right-to-work rules."),
        S(1, "5. Security when working remotely",
          "Use the company VPN, called Tunnelhub, whenever you are on public Wi-Fi. Do not use personal laptops for company work."),
    ],
)

ONBOARDING = DocSpec(
    "Employee Onboarding Guide",
    "Aldermoor Systems. Updated January 2026. Owner: People Team.",
    [
        S(1, "Welcome",
          "Welcome to Aldermoor Systems. This guide covers what happens in your first weeks, the accounts you need, and who to contact when you need help."),
        S(1, "Your first day",
          "Arrive at reception at 9:00. Collect your laptop from the IT Help Desk before the 10:00 welcome session with the People Team. Your manager will introduce your onboarding buddy over lunch."),
        S(1, "Your first week",
          table(["Day", "Activity"],
                ["Monday", "Welcome session and laptop setup"],
                ["Tuesday", "Account setup: email, PeopleHub, Expenso and VaultKey"],
                ["Wednesday", "Meet your team and review your 90-day plan"],
                ["Thursday", "Security awareness training"],
                ["Friday", "First check-in with your manager"])),
        S(1, "Accounts you will need",
          bullets("Email and calendar: set up by IT on your first day.",
                  "PeopleHub: leave requests, payslips and personal details.",
                  "Expenso: expense claims.",
                  "VaultKey: the company password manager. Set it up within your first 2 days.")),
        S(1, "Probation",
          "Probation lasts 3 months. You will have review meetings with your manager at 6 weeks and at 12 weeks."),
        S(1, "Mandatory training",
          "Security awareness training must be completed within 14 days of your start date. Anti-bribery training must be completed within 30 days."),
        S(1, "Who to contact",
          table(["Topic", "Contact"],
                ["IT problems", "IT Help Desk, extension 4000"],
                ["Leave, payroll and benefits", "People Team, extension 3000"],
                ["Expense claims and corporate cards", "Finance Helpdesk, extension 4100"],
                ["Lost devices and security incidents", "Security Desk, extension 5000"])),
    ],
)

BENEFITS = DocSpec(
    "Benefits Summary 2026",
    "Aldermoor Systems. Effective 1 January 2026. Owner: People Team.",
    [
        S(1, "1. Health insurance",
          "Aldermoor Systems pays 100% of health insurance for the employee and 80% for dependants (a spouse or partner and up to 3 children). "
          "The annual outpatient limit is $5,000 per person and the inpatient limit is $50,000 per person. Dental and vision are each covered up to $400 per person per year."),
        S(1, "2. Pension",
          "The company contributes 10% of basic salary to the pension plan. Employees contribute 8%. Employees can contribute up to 5% more, and the company matches 50% of that additional contribution."),
        S(1, "3. Life insurance",
          "Every employee is covered for 3 times annual basic salary."),
        S(1, "4. Learning and development",
          "Each employee has a learning budget of $750 per year for courses, books and conferences. Unused budget does not roll over to the next year."),
        S(1, "5. Wellness",
          "The company reimburses 50% of gym or fitness class fees, up to $40 per month."),
        S(1, "6. Employee referral bonus",
          "Employees who refer a successful candidate receive a bonus of $1,500, paid after the new hire completes their 3-month probation."),
    ],
)

CALENDAR_ROWS = [
    ["2026-01-01", "New Year's Day", "Lagos; Nairobi; London", ""],
    ["2026-04-03", "Good Friday", "Lagos; Nairobi; London", ""],
    ["2026-04-06", "Easter Monday", "Lagos; Nairobi; London", ""],
    ["2026-05-01", "Workers' Day", "Lagos; Nairobi", ""],
    ["2026-05-25", "Spring Bank Holiday", "London", ""],
    ["2026-06-01", "Madaraka Day", "Nairobi", ""],
    ["2026-06-12", "Democracy Day", "Lagos", ""],
    ["2026-10-01", "Independence Day", "Lagos", ""],
    ["2026-10-20", "Mashujaa Day", "Nairobi", ""],
    ["2026-12-12", "Jamhuri Day", "Nairobi", "Falls on a Saturday"],
    ["2026-12-25", "Christmas Day", "Lagos; Nairobi; London", ""],
    ["2026-12-26", "Boxing Day", "Lagos; London", "Falls on a Saturday"],
    ["2026-12-28", "Year-end shutdown", "Lagos; Nairobi; London", "Company closure, not deducted from annual leave"],
    ["2026-12-29", "Year-end shutdown", "Lagos; Nairobi; London", "Company closure, not deducted from annual leave"],
    ["2026-12-30", "Year-end shutdown", "Lagos; Nairobi; London", "Company closure, not deducted from annual leave"],
    ["2026-12-31", "Year-end shutdown", "Lagos; Nairobi; London", "Company closure, not deducted from annual leave"],
]

DIRECTORY_ROWS = [
    ["Adaeze Okonkwo", "Head of People", "People", "Lagos", "3001", "adaeze.okonkwo@aldermoor.example"],
    ["Daniel Mwangi", "Finance Director", "Finance", "Nairobi", "4101", "daniel.mwangi@aldermoor.example"],
    ["Chidi Eze", "Chief Financial Officer", "Finance", "Lagos", "4102", "chidi.eze@aldermoor.example"],
    ["Priya Raman", "Head of Engineering", "Engineering", "London", "6001", "priya.raman@aldermoor.example"],
    ["Tunde Bakare", "IT Support Lead", "IT", "Lagos", "4001", "tunde.bakare@aldermoor.example"],
    ["Grace Wanjiru", "Security Manager", "Security", "Nairobi", "5001", "grace.wanjiru@aldermoor.example"],
    ["Oliver Hartley", "General Counsel", "Legal", "London", "7001", "oliver.hartley@aldermoor.example"],
    ["Amara Nwosu", "Office Manager", "Operations", "Lagos", "2001", "amara.nwosu@aldermoor.example"],
    ["Sofia Lindqvist", "Head of Sales", "Sales", "London", "8001", "sofia.lindqvist@aldermoor.example"],
    ["Kevin Otieno", "Payroll Specialist", "People", "Nairobi", "3002", "kevin.otieno@aldermoor.example"],
    ["Hannah Brooks", "Recruiter", "People", "London", "3003", "hannah.brooks@aldermoor.example"],
]


# ----------------------------------------------------------------------------- renderers
def write_docx(spec: DocSpec, path: Path) -> None:
    doc = DocxDocument()
    doc.core_properties.title = spec.title
    doc.core_properties.author = "Aldermoor Systems (sample)"
    doc.add_heading(spec.title, level=0)
    doc.add_paragraph(spec.subtitle)
    for section in spec.sections:
        doc.add_heading(section.heading, level=section.level)
        for block in section.blocks:
            if isinstance(block, str):
                doc.add_paragraph(block)
            elif block[0] == "bullets":
                for item in block[1]:
                    doc.add_paragraph(item, style="List Bullet")
            elif block[0] == "table":
                _, header, rows = block
                tbl = doc.add_table(rows=1, cols=len(header))
                tbl.style = "Table Grid"
                for i, name in enumerate(header):
                    tbl.rows[0].cells[i].text = name
                    for run in tbl.rows[0].cells[i].paragraphs[0].runs:
                        run.bold = True
                for row in rows:
                    cells = tbl.add_row().cells
                    for i, value in enumerate(row):
                        cells[i].text = value
                doc.add_paragraph()
            elif block[0] == "code":
                doc.add_paragraph(block[1])
    doc.add_paragraph(NOTE)
    doc.save(path)


def _html(spec: DocSpec) -> str:
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    parts = [f"<h1>{esc(spec.title)}</h1>", f"<p class='sub'>{esc(spec.subtitle)}</p>"]
    for section in spec.sections:
        parts.append(f"<h{section.level + 1}>{esc(section.heading)}</h{section.level + 1}>")
        for block in section.blocks:
            if isinstance(block, str):
                parts.append(f"<p>{esc(block)}</p>")
            elif block[0] == "bullets":
                parts.append("<ul>" + "".join(f"<li>{esc(i)}</li>" for i in block[1]) + "</ul>")
            elif block[0] == "table":
                _, header, rows = block
                head = "".join(f"<th>{esc(h)}</th>" for h in header)
                body = "".join("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in r) + "</tr>" for r in rows)
                parts.append(f"<table><tr>{head}</tr>{body}</table><p></p>")
            elif block[0] == "code":
                parts.append(f"<p><b>{esc(block[1])}</b></p>")
    parts.append(f"<p class='note'>{esc(NOTE)}</p>")
    return "\n".join(parts)


CSS = """
body { font-family: sans-serif; font-size: 11pt; line-height: 1.35; }
h1 { font-size: 22pt; margin-bottom: 2pt; }
h2 { font-size: 14pt; margin-top: 16pt; margin-bottom: 4pt; }
h3 { font-size: 12pt; margin-top: 10pt; margin-bottom: 2pt; }
p.sub { color: #555555; margin-bottom: 10pt; }
p.note { color: #777777; font-size: 9pt; margin-top: 18pt; }
table { border-collapse: collapse; }
th { background-color: #e8edf2; text-align: left; padding: 4pt; border: 1px solid #999999; }
td { padding: 4pt; border: 1px solid #999999; }
"""


def write_pdf(spec: DocSpec, path: Path) -> None:
    story = pymupdf.Story(html=_html(spec), user_css=CSS)
    writer = pymupdf.DocumentWriter(str(path))
    page_rect = pymupdf.paper_rect("a4")
    content = page_rect + (54, 54, -54, -54)
    more = True
    while more:
        device = writer.begin_page(page_rect)
        more, _ = story.place(content)
        story.draw(device)
        writer.end_page()
    writer.close()

    # Add PDF bookmarks (outline) so heading paths can be recovered at ingestion time.
    doc = pymupdf.open(path)
    toc = []
    for section in spec.sections:
        for page_number in range(doc.page_count):
            if doc[page_number].search_for(section.heading):
                toc.append([section.level, section.heading, page_number + 1])
                break
    doc.set_toc(toc)
    doc.set_metadata({"title": spec.title, "author": "Aldermoor Systems (sample)"})
    tmp = path.with_suffix(".tmp.pdf")
    doc.save(tmp, garbage=3, deflate=True)
    doc.close()
    tmp.replace(path)


def write_markdown(spec: DocSpec, path: Path) -> None:
    lines = [f"# {spec.title}", "", spec.subtitle, ""]
    for section in spec.sections:
        lines += [f"{'#' * (section.level + 1)} {section.heading}", ""]
        for block in section.blocks:
            if isinstance(block, str):
                lines += [block, ""]
            elif block[0] == "bullets":
                lines += [f"- {item}" for item in block[1]] + [""]
            elif block[0] == "table":
                _, header, rows = block
                lines += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
                lines += ["| " + " | ".join(r) + " |" for r in rows] + [""]
            elif block[0] == "code":
                lines += ["```bash", block[1], "```", ""]
    lines += [f"*{NOTE}*", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def write_text(spec: DocSpec, path: Path) -> None:
    lines = [spec.title.upper(), spec.subtitle, ""]
    for section in spec.sections:
        lines += [section.heading.upper(), ""]
        for block in section.blocks:
            if isinstance(block, str):
                lines += [block, ""]
            elif block[0] == "bullets":
                lines += [f"- {item}" for item in block[1]] + [""]
            elif block[0] == "table":
                _, header, rows = block
                lines += [" | ".join(r) for r in [header, *rows]] + [""]
            elif block[0] == "code":
                lines += [block[1], ""]
    lines += [NOTE, ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    write_docx(LEAVE_2025, OUT / "leave-policy-2025.docx")
    write_docx(LEAVE_2026, OUT / "leave-policy-2026.docx")
    write_docx(ONBOARDING, OUT / "onboarding-guide.docx")
    write_pdf(EXPENSE, OUT / "expense-policy.pdf")
    write_pdf(BENEFITS, OUT / "benefits-summary.pdf")
    write_markdown(IT_SECURITY, OUT / "it-security-policy.md")
    write_text(REMOTE, OUT / "remote-work-policy.txt")
    write_csv(OUT / "holiday-calendar-2026.csv", ["date", "holiday", "offices", "notes"], CALENDAR_ROWS)
    write_csv(OUT / "office-directory.csv", ["name", "title", "department", "office", "extension", "email"], DIRECTORY_ROWS)
    for path in sorted(OUT.iterdir()):
        print(f"{path.name:32} {path.stat().st_size:>7,} bytes")


if __name__ == "__main__":
    main()