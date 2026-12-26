# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.query_builder.functions import Coalesce
from frappe.utils import getdate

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
		{
			"label": _("Loan"),
			"fieldname": "loan_account",
			"fieldtype": "Link",
			"options": "Loan",
			"width": 180,
		},
		{
			"label": _("Loan Disbursement"),
			"fieldname": "loan_disbursement_id",
			"fieldtype": "Link",
			"options": "Loan Disbursement",
			"width": 180,
		},
		{
			"label": _("Borrower"),
			"fieldname": "applicant",
			"fieldtype": "Dynamic Link",
			"options": "applicant_type",
			"width": 150,
		},
		{"label": _("Borrower Name"), "fieldname": "applicant_name", "fieldtype": "Data", "width": 180},
		{
			"label": _("Borrower Type"),
			"fieldname": "applicant_type",
			"fieldtype": "Data",
			"width": 120,
		},
		{
			"label": _("Tranche Number"),
			"fieldname": "tranche_number",
			"fieldtype": "Int",
			"width": 120,
			"disable_total": 1,
		},
		{
			"label": _("Interest Rate"),
			"fieldname": "interest_rate",
			"fieldtype": "Percent",
			"width": 120,
			"disable_total": 1,
		},
		{
			"label": _("Maturity Date"),
			"fieldname": "maturity_date",
			"fieldtype": "Date",
			"width": 130,
		},
		{
			"label": _("Disbursement Date"),
			"fieldname": "disbursement_date",
			"fieldtype": "Date",
			"width": 130,
		},
		{
			"label": _("Disbursed Amount"),
			"fieldname": "disbursed_amount",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 140,
		},
		{
			"label": _("Charge Type"),
			"fieldname": "charge_type",
			"fieldtype": "Data",
			"width": 200,
		},
		{
			"label": _("Charge Amount"),
			"fieldname": "charge_amount",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 140,
		},
		{
			# not a link: a loan manager may not hold the right to read currencies
			"label": _("Currency"),
			"fieldname": "currency",
			"fieldtype": "Data",
			"hidden": 1,
		},
	]


def get_data(filters):
	from_date, to_date = filters.get("from_date"), filters.get("to_date")
	if from_date and to_date and getdate(from_date) > getdate(to_date):
		frappe.throw(_("From Date cannot be after To Date"))

	LoanDisbursement = DocType("Loan Disbursement")
	Loan = DocType("Loan")
	LoanDisbursementCharge = DocType("Loan Disbursement Charge")
	LoanRepaymentSchedule = DocType("Loan Repayment Schedule")

	# Subquery to get maturity date from repayment schedule
	maturity_date_subquery = (
		frappe.qb.from_(LoanRepaymentSchedule)
		.select(LoanRepaymentSchedule.maturity_date)
		.where(LoanRepaymentSchedule.loan_disbursement == LoanDisbursement.name)
		.where(LoanRepaymentSchedule.docstatus == 1)
		.where(LoanRepaymentSchedule.status.isin(["Active", "Closed"]))
		.limit(1)
	)

	query = (
		frappe.qb.from_(LoanDisbursement)
		.left_join(Loan)
		.on(LoanDisbursement.against_loan == Loan.name)
		.left_join(LoanDisbursementCharge)
		.on(LoanDisbursementCharge.parent == LoanDisbursement.name)
		.select(
			Loan.name.as_("loan_account"),
			LoanDisbursement.name.as_("loan_disbursement_id"),
			Loan.applicant.as_("applicant"),
			Loan.applicant_type.as_("applicant_type"),
			LoanDisbursement.tranche_number.as_("tranche_number"),
			Loan.rate_of_interest.as_("interest_rate"),
			maturity_date_subquery.as_("maturity_date"),
			LoanDisbursement.disbursement_date.as_("disbursement_date"),
			LoanDisbursement.disbursed_amount.as_("disbursed_amount"),
			Coalesce(LoanDisbursementCharge.charge, "").as_("charge_type"),
			Coalesce(LoanDisbursementCharge.amount, 0).as_("charge_amount"),
		)
		.where(LoanDisbursement.docstatus == 1)
	)

	if filters.get("company"):
		query = query.where(LoanDisbursement.company == filters.get("company"))
	if filters.get("applicant_type"):
		query = query.where(Loan.applicant_type == filters.get("applicant_type"))
	if filters.get("applicant"):
		query = query.where(Loan.applicant == filters.get("applicant"))
	if filters.get("loan_product"):
		query = query.where(Loan.loan_product == filters.get("loan_product"))
	if filters.get("loan"):
		query = query.where(Loan.name == filters.get("loan"))
	if filters.get("loan_disbursement"):
		query = query.where(LoanDisbursement.name == filters.get("loan_disbursement"))
	if from_date:
		query = query.where(LoanDisbursement.disbursement_date >= getdate(from_date))
	if to_date:
		query = query.where(LoanDisbursement.disbursement_date <= getdate(to_date))

	query = query.orderby(
		LoanDisbursement.against_loan,
		LoanDisbursement.disbursement_date,
		LoanDisbursement.tranche_number,
		LoanDisbursement.creation,
		LoanDisbursement.name,
		LoanDisbursementCharge.idx,
	)

	data = query.run(as_dict=True)
	set_details(data, filters.get("company"))
	return data


def set_details(data, company):
	applicant_names = get_applicant_names({(row.applicant_type, row.applicant) for row in data})
	loan_maturity_dates = get_loan_maturity_dates({row.loan_account for row in data if not row.maturity_date})
	currency = frappe.get_cached_value("Company", company, "default_currency") if company else None

	previous_disbursement = None
	for row in data:
		row.applicant_name = applicant_names.get((row.applicant_type, row.applicant))
		row.maturity_date = row.maturity_date or loan_maturity_dates.get(row.loan_account)
		row.currency = currency

		# one row per charge: the amount paid out is shown once, so that the column can be added up
		if row.loan_disbursement_id == previous_disbursement:
			row.disbursed_amount = None
		previous_disbursement = row.loan_disbursement_id


def get_loan_maturity_dates(loans):
	"""Returns {loan: maturity date of its active schedule}.

	The schedule of a tranche is replaced when the next one is paid out: the tranche is then repaid
	on the schedule of the loan.
	"""
	if not loans:
		return {}

	return dict(
		frappe.get_all(
			"Loan Repayment Schedule",
			filters={"loan": ("in", list(loans)), "docstatus": 1, "status": "Active"},
			fields=["loan", "maturity_date"],
			order_by="creation",
			as_list=True,
		)
	)
