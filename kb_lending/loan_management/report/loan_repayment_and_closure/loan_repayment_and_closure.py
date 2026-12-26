# Copyright (c) 2013, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe import _
from frappe.utils import add_days, getdate

from kb_lending.loan_management.report.loan_outstanding_report.loan_outstanding_report import (
	get_applicant_names,
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	# A run scheduled by e-mail has no browser to fill in the default
	if not filters.get("company"):
		filters.company = frappe.defaults.get_user_default("Company")

	columns = get_columns()
	data = get_data(filters)
	return columns, data


def get_columns():
	return [
		{"label": _("Value Date"), "fieldtype": "Date", "fieldname": "value_date", "width": 100},
		{"label": _("Posting Date"), "fieldtype": "Date", "fieldname": "posting_date", "width": 100},
		{
			"label": _("Loan Repayment"),
			"fieldtype": "Link",
			"fieldname": "loan_repayment",
			"options": "Loan Repayment",
			"width": 130,
		},
		{
			"label": _("Loan"),
			"fieldtype": "Link",
			"fieldname": "against_loan",
			"options": "Loan",
			"width": 180,
		},
		{
			"label": _("Borrower"),
			"fieldtype": "Dynamic Link",
			"fieldname": "applicant",
			"options": "applicant_type",
			"width": 130,
		},
		{"label": _("Borrower Name"), "fieldtype": "Data", "fieldname": "applicant_name", "width": 180},
		{"label": _("Repayment Type"), "fieldtype": "Data", "fieldname": "repayment_type", "width": 150},
		{
			# what was due on the loan when the repayment was entered: not additive
			"label": _("Amount Payable"),
			"fieldtype": "Currency",
			"fieldname": "overdue_amount",
			"options": "currency",
			"width": 120,
			"disable_total": 1,
		},
		{
			"label": _("Principal Repaid"),
			"fieldtype": "Currency",
			"fieldname": "principal_amount_paid",
			"options": "currency",
			"width": 120,
		},
		{
			"label": _("Interest Paid"),
			"fieldtype": "Currency",
			"fieldname": "total_interest_paid",
			"options": "currency",
			"width": 120,
		},
		{
			"label": _("Penalties Paid"),
			"fieldtype": "Currency",
			"fieldname": "total_penalty_paid",
			"options": "currency",
			"width": 120,
		},
		{
			"label": _("Charges Paid"),
			"fieldtype": "Currency",
			"fieldname": "total_charges_paid",
			"options": "currency",
			"width": 120,
		},
		{
			"label": _("Amount Paid"),
			"fieldtype": "Currency",
			"fieldname": "amount_paid",
			"options": "currency",
			"width": 120,
		},
		{
			# not a link: a loan manager may not hold the right to read currencies
			"label": _("Currency"),
			"fieldtype": "Data",
			"fieldname": "currency",
			"width": 100,
			"hidden": 1,
		},
		{"label": _("Borrower Type"), "fieldtype": "Data", "fieldname": "applicant_type", "hidden": 1},
	]


def get_data(filters):
	filters = frappe._dict(filters or {})
	data = []

	query_filters = [
		["docstatus", "=", 1],
		["company", "=", filters.get("company")],
	]

	from_date, to_date = filters.get("from_date"), filters.get("to_date")
	if from_date and to_date and getdate(from_date) > getdate(to_date):
		frappe.throw(_("From Date cannot be after To Date"))

	# the period is read on the value date, which carries a time of day
	if from_date:
		query_filters.append(["value_date", ">=", getdate(from_date)])
	if to_date:
		query_filters.append(["value_date", "<", add_days(getdate(to_date), 1)])

	if filters.get("applicant_type"):
		query_filters.append(["applicant_type", "=", filters.get("applicant_type")])

	if filters.get("applicant"):
		query_filters.append(["applicant", "=", filters.get("applicant")])

	if filters.get("loan"):
		query_filters.append(["against_loan", "=", filters.get("loan")])

	if filters.get("loan_product"):
		query_filters.append(["loan_product", "=", filters.get("loan_product")])

	loan_repayments = frappe.get_all(
		"Loan Repayment",
		filters=query_filters,
		fields=[
			"posting_date",
			"value_date",
			"repayment_type",
			"applicant_type",
			"applicant",
			"name",
			"against_loan",
			"payable_amount",
			"principal_amount_paid",
			"total_interest_paid",
			"total_penalty_paid",
			"total_charges_paid",
			"amount_paid",
		],
		order_by="value_date asc, creation asc",
	)

	default_currency = frappe.get_cached_value("Company", filters.get("company"), "default_currency")
	applicant_names = get_applicant_names(
		{(repayment.applicant_type, repayment.applicant) for repayment in loan_repayments}
	)

	for repayment in loan_repayments:
		row = {
			"posting_date": repayment.posting_date,
			"value_date": repayment.value_date,
			"against_loan": repayment.against_loan,
			"loan_repayment": repayment.name,
			"applicant_type": repayment.applicant_type,
			"applicant": repayment.applicant,
			"applicant_name": applicant_names.get((repayment.applicant_type, repayment.applicant)),
			"repayment_type": _(repayment.repayment_type),
			"overdue_amount": repayment.payable_amount,
			"principal_amount_paid": repayment.principal_amount_paid,
			"total_interest_paid": repayment.total_interest_paid,
			"total_penalty_paid": repayment.total_penalty_paid,
			"total_charges_paid": repayment.total_charges_paid,
			"amount_paid": repayment.amount_paid,
			"currency": default_currency,
		}

		data.append(row)

	return data
