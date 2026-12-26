# Copyright (c) 2026, KB-Developpement and contributors
# For license information, please see license.txt

"""Apply the report settings of this release to existing sites: retired reports, total row, background run.

`bench migrate` keeps the site's own value of these three fields when it reloads a report
(`ignore_values` in `frappe/modules/import_file.py`), so the value in the `.json` file only reaches
new sites. Runs once: an administrator can enable a report again afterwards.
"""

import frappe

REPORTS = {
    "Disbursement Analysis Report": {"add_total_row": 1},
    "Loan Repayment and Closure": {"add_total_row": 1},
    "Past Cashflow Report": {"disabled": 1},
}


def execute():
    for report, values in REPORTS.items():
        if not frappe.db.exists("Report", {"name": report, "is_standard": "Yes"}):
            continue
        frappe.db.set_value("Report", report, values, update_modified=False)
