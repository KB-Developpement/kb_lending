# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, flt, fmt_money, getdate, nowdate

from kb_lending.loan_management.report.loan_outstanding_report.loan_outstanding_report import (
	get_applicant_names,
)

# Repayment documents that leave the borrower's balance unchanged: a capitalization moves an amount due
# into the principal, a recovery concerns a loan that the write off already took out of the balance.
NEUTRAL_REPAYMENT_TYPES = (
	"Interest Capitalization",
	"Penalty Capitalization",
	"Charges Capitalization",
	"Principal Capitalization",
	"Write Off Recovery",
	"Write Off Settlement",
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	set_default_filters(filters)
	validate_filters(filters)
	columns = get_columns(filters)
	data = get_data(filters)
	return columns, data


def set_default_filters(filters):
	# A run scheduled by e-mail has no browser to fill in the defaults
	if not filters.get("company"):
		filters.company = frappe.defaults.get_user_default("Company")
	if not filters.get("to_date"):
		filters.to_date = nowdate()
	if not filters.get("from_date"):
		filters.from_date = add_months(filters.to_date, -12)


def validate_filters(filters):
	if getdate(filters["from_date"]) > getdate(filters["to_date"]):
		frappe.throw(_("From Date cannot be after To Date"))


def get_columns(filters):
	default_currency = frappe.get_cached_value("Company", filters.get("company"), "default_currency")
	is_grouped = filters.get("group_by") == "Grouped"

	columns = [
		{"label": _("Date"), "fieldtype": "Date", "fieldname": "posting_date", "width": 110},
		{
			"label": _("Transaction Type"),
			"fieldtype": "Data",
			"fieldname": "transaction_type",
			"width": 230,
		},
	]

	if not is_grouped:
		columns.append({
			"label": _("Transaction"),
			"fieldtype": "Dynamic Link",
			"fieldname": "transaction_name",
			"options": "transaction_doctype",
			"width": 130,
		})

	columns.extend([
		{
			"label": _("Loan"),
			"fieldtype": "Link",
			"fieldname": "loan",
			"options": "Loan",
			"width": 180,
		},
		{
			"label": _("Borrower"),
			"fieldtype": "Dynamic Link",
			"fieldname": "applicant",
			"options": "applicant_type",
			"width": 120,
		},
		{"label": _("Borrower Name"), "fieldtype": "Data", "fieldname": "applicant_name", "width": 170},
		{
			"label": _("Debit ({0})").format(default_currency),
			"fieldtype": "Currency",
			"fieldname": "debit",
			"options": "currency",
			"width": 130,
		},
		{
			"label": _("Credit ({0})").format(default_currency),
			"fieldtype": "Currency",
			"fieldname": "credit",
			"options": "currency",
			"width": 130,
		},
		{
			"label": _("Balance ({0})").format(default_currency),
			"fieldtype": "Currency",
			"fieldname": "balance",
			"options": "currency",
			"width": 140,
		},
		{"label": _("Remarks"), "fieldtype": "Data", "fieldname": "remarks", "width": 280},
		{
			# not a link: a loan manager may not hold the right to read currencies
			"label": _("Currency"),
			"fieldtype": "Data",
			"fieldname": "currency",
			"width": 80,
			"hidden": 1,
		},
		{
			"label": _("Transaction DocType"),
			"fieldtype": "Data",
			"fieldname": "transaction_doctype",
			"width": 0,
			"hidden": 1,
		},
		{
			"label": _("Borrower Type"),
			"fieldtype": "Data",
			"fieldname": "applicant_type",
			"width": 0,
			"hidden": 1,
		},
	])

	return columns


def get_data(filters):
	"""One statement per loan: opening balance, movements of the period, total and closing balance."""
	default_currency = frappe.get_cached_value("Company", filters.get("company"), "default_currency")
	loans = get_loans(filters)
	if not loans:
		return []

	from_date = getdate(filters.get("from_date"))
	opening_balances = {}
	entries_by_loan = {}
	for entry in get_entries([loan.name for loan in loans], getdate(filters.get("to_date"))):
		if entry["posting_date"] < from_date:
			opening_balances[entry["loan"]] = (
				opening_balances.get(entry["loan"], 0) + entry["debit"] - entry["credit"]
			)
		else:
			entries_by_loan.setdefault(entry["loan"], []).append(entry)

	data = []
	closing_rows = []
	for loan in loans:
		entries = entries_by_loan.get(loan.name, [])
		opening = flt(opening_balances.get(loan.name), get_precision())
		if not entries and not opening and not filters.get("loan"):
			# nothing happened in the period and nothing was due before it
			continue

		totals = get_totals(opening, entries)
		if filters.get("group_by") == "Grouped":
			entries = group_entries(entries)

		statement = get_result_as_list(
			[totals.opening, *entries, totals.total, totals.closing], default_currency
		)
		for row in statement:
			row.update(
				loan=loan.name,
				applicant_type=loan.applicant_type,
				applicant=loan.applicant,
				applicant_name=loan.applicant_name,
			)

		data.extend(statement)
		closing_rows.append(totals.closing)

	if len(closing_rows) > 1:
		data.append(get_grand_total(closing_rows, default_currency))

	return data


def get_loans(filters):
	conditions = {"company": filters.get("company"), "docstatus": 1}

	for fieldname in ("applicant_type", "applicant", "loan_product"):
		if filters.get(fieldname):
			conditions[fieldname] = filters.get(fieldname)

	if filters.get("loan"):
		conditions["name"] = filters.get("loan")

	loans = frappe.get_list(
		"Loan",
		filters=conditions,
		fields=["name", "applicant_type", "applicant"],
		order_by="posting_date asc, name asc",
		limit_page_length=0,
	)

	applicant_names = get_applicant_names({(loan.applicant_type, loan.applicant) for loan in loans})
	for loan in loans:
		loan.applicant_name = applicant_names.get((loan.applicant_type, loan.applicant)) or loan.applicant

	# the loans of a borrower follow each other
	loans.sort(key=lambda loan: ((loan.applicant_name or "").lower(), loan.applicant or ""))
	return loans


def get_precision():
	return cint(frappe.db.get_default("currency_precision")) or 2


def get_totals_dict():
	return frappe._dict(
		opening=frappe._dict(
			transaction_type=_("Balance Brought Forward"), debit=0.0, credit=0.0, summary_row="opening"
		),
		total=frappe._dict(transaction_type=_("Total"), debit=0.0, credit=0.0, summary_row="total"),
		closing=frappe._dict(
			transaction_type=_("Closing (Opening + Total)"), debit=0.0, credit=0.0, summary_row="closing"
		),
	)


def get_totals(opening_balance, entries):
	totals = get_totals_dict()

	for key in ("opening", "closing"):
		if opening_balance < 0:
			totals[key].credit = abs(opening_balance)
		else:
			totals[key].debit = opening_balance

	for entry in entries:
		for key in ("total", "closing"):
			totals[key].debit += flt(entry.get("debit"))
			totals[key].credit += flt(entry.get("credit"))

	return totals


def get_grand_total(closing_rows, currency):
	return frappe._dict(
		transaction_type=_("Total of All Loans"),
		debit=sum(row.debit for row in closing_rows),
		credit=sum(row.credit for row in closing_rows),
		balance=sum(row.balance for row in closing_rows),
		currency=currency,
		summary_row="grand_total",
	)


def get_result_as_list(data, currency):
	precision = get_precision()
	balance = 0

	for d in data:
		if d.get("summary_row"):
			balance = 0

		balance = flt(balance + flt(d.get("debit")) - flt(d.get("credit")), precision)
		d["balance"] = balance
		d["currency"] = currency
		d.pop("_sort_order", None)

	return data


def group_entries(entries):
	"""Merges the movements of the same day, type and loan."""
	grouped = {}
	for entry in entries:
		key = (str(getdate(entry["posting_date"])), entry["transaction_type"], entry["loan"])
		if key not in grouped:
			grouped[key] = {
				"posting_date": entry["posting_date"],
				"transaction_type": entry["transaction_type"],
				"loan": entry["loan"],
				"debit": 0,
				"credit": 0,
				"remarks": "",
				"_sort_order": entry.get("_sort_order", 0),
			}
		grouped[key]["debit"] += flt(entry.get("debit"))
		grouped[key]["credit"] += flt(entry.get("credit"))

	result = list(grouped.values())
	result.sort(key=lambda x: (getdate(x["posting_date"]), x.get("_sort_order", 0)))
	return result


def get_entries(loans, to_date):
	"""All the movements of the loans up to a date, oldest first."""
	entries = [
		*get_disbursement_entries(loans, to_date),
		*get_demand_entries(loans, to_date),
		*get_adjustment_entries(loans, to_date),
		*get_repayment_entries(loans, to_date),
		*get_write_off_entries(loans, to_date),
		*get_refund_entries(loans, to_date),
	]
	entries.sort(key=lambda x: (x["posting_date"], x["_sort_order"]))
	return entries


def get_documents(doctype, loan_field, date_field, loans, to_date, fields, conditions=None):
	return frappe.get_all(
		doctype,
		filters=[
			["docstatus", "=", 1],
			[loan_field, "in", loans],
			# some of these dates carry a time of day
			[date_field, "<", add_days(to_date, 1)],
			*(conditions or []),
		],
		fields=["name", f"{loan_field} as loan", f"{date_field} as posting_date", *fields],
		order_by=f"{date_field} asc, creation asc",
	)


def get_entry(doctype, document, transaction_type, sort_order, debit=0, credit=0, remarks=""):
	return {
		"posting_date": getdate(document.posting_date),
		"transaction_type": transaction_type,
		"transaction_doctype": doctype,
		"transaction_name": document.name,
		"loan": document.loan,
		"debit": flt(debit),
		"credit": flt(credit),
		"remarks": remarks,
		"_sort_order": sort_order,
	}


def get_disbursement_entries(loans, to_date):
	doctype = "Loan Disbursement"
	return [
		get_entry(doctype, d, _("Disbursement"), 0, debit=d.disbursed_amount)
		for d in get_documents(
			doctype, "against_loan", "disbursement_date", loans, to_date, ["disbursed_amount"]
		)
	]


def get_demand_entries(loans, to_date):
	doctype = "Loan Demand"
	demands = get_documents(
		doctype,
		"loan",
		"demand_date",
		loans,
		to_date,
		["demand_type", "demand_subtype", "demand_amount"],
		# the principal is already on the statement since the disbursement
		[["demand_subtype", "!=", "Principal"]],
	)

	entries = []
	for d in demands:
		# interest of the broken period is withheld from the amount paid out: called and paid at once
		paid_at_source = d.demand_amount if d.demand_type == "BPI" else 0
		entries.append(
			get_entry(
				doctype, d, get_demand_label(d), 1, debit=d.demand_amount, credit=paid_at_source
			)
		)

	return entries


def get_demand_label(demand):
	if demand.demand_type == "BPI":
		return _("Broken Period Interest")
	if demand.demand_type == "Charges":
		return _("Charges: {0}").format(_(demand.demand_subtype))
	if demand.demand_subtype == "Interest":
		return _("Installment Interest") if demand.demand_type == "EMI" else _("Interest Due")
	if demand.demand_subtype == "Penalty":
		return _("Late Payment Penalty")
	return _(demand.demand_subtype or demand.demand_type)


def get_adjustment_entries(loans, to_date):
	doctype = "Loan Balance Adjustment"
	entries = []
	for d in get_documents(
		doctype, "loan", "posting_date", loans, to_date, ["adjustment_type", "amount", "remarks"]
	):
		side = "debit" if d.adjustment_type == "Debit Adjustment" else "credit"
		entries.append(
			get_entry(doctype, d, _(d.adjustment_type), 2, remarks=d.remarks or "", **{side: d.amount})
		)

	return entries


def get_repayment_entries(loans, to_date):
	doctype = "Loan Repayment"
	repayments = get_documents(
		doctype,
		"against_loan",
		"value_date",
		loans,
		to_date,
		[
			"repayment_type",
			"principal_amount_paid",
			"total_interest_paid",
			"total_penalty_paid",
			"total_charges_paid",
			"excess_amount",
			"amount_paid",
		],
	)

	entries = []
	for r in repayments:
		is_neutral = r.repayment_type in NEUTRAL_REPAYMENT_TYPES
		entries.append(
			get_entry(
				doctype,
				r,
				_(r.repayment_type) if r.repayment_type else _("Repayment"),
				3,
				debit=r.amount_paid if is_neutral else 0,
				credit=r.amount_paid,
				remarks=get_breakdown(r),
			)
		)

		if flt(r.excess_amount) < 0 and not is_neutral:
			# the loan was closed although a small amount was missing
			entries.append(
				get_entry(doctype, r, _("Small Balance Waived"), 3, credit=abs(flt(r.excess_amount)))
			)

	return entries


def get_breakdown(repayment):
	breakdown = []
	for label, amount in (
		(_("Principal: {0}"), repayment.principal_amount_paid),
		(_("Interest: {0}"), repayment.total_interest_paid),
		(_("Penalties: {0}"), repayment.total_penalty_paid),
		(_("Charges: {0}"), repayment.total_charges_paid),
		(_("Overpaid: {0}"), max(flt(repayment.excess_amount), 0)),
	):
		if flt(amount):
			breakdown.append(label.format(fmt_money(amount, 2)))

	return " ; ".join(breakdown)


def get_write_off_entries(loans, to_date):
	doctype = "Loan Write Off"
	return [
		get_entry(doctype, d, _("Loan Write Off"), 4, credit=d.write_off_amount)
		for d in get_documents(doctype, "loan", "value_date", loans, to_date, ["write_off_amount"])
	]


def get_refund_entries(loans, to_date):
	doctype = "Loan Refund"
	return [
		get_entry(doctype, d, _("Refund to the Borrower"), 5, debit=d.refund_amount)
		for d in get_documents(
			doctype,
			"loan",
			"value_date",
			loans,
			to_date,
			["refund_amount"],
			# the security deposit is held apart from the balance of the loan
			[["is_security_amount_refund", "=", 0]],
		)
	]
