# Copyright (c) 2025, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.query_builder import functions as fn
from frappe.utils import flt, formatdate, get_first_day, getdate, nowdate

from kb_lending.loan_management.report.loan_outstanding_report.loan_outstanding_report import (
	get_applicant_names,
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	# A run scheduled by e-mail has no browser to fill in the defaults
	if not filters.get("company"):
		filters.company = frappe.defaults.get_user_default("Company")
	if not filters.get("as_on_date"):
		filters.as_on_date = nowdate()

	data = get_data(filters)
	if filters.get("view") == "By Month":
		return get_monthly_columns(), get_monthly_data(data)

	return get_columns(), data


def get_columns():
	return [
		{
			"label": _("Loan"),
			"fieldname": "loan",
			"fieldtype": "Link",
			"options": "Loan",
			"width": 180,
		},
		{
			"label": _("Borrower"),
			"fieldname": "applicant",
			"fieldtype": "Dynamic Link",
			"options": "applicant_type",
			"width": 130,
		},
		{
			"label": _("Borrower Name"),
			"fieldname": "applicant_name",
			"fieldtype": "Data",
			"width": 180,
		},
		{
			"label": _("Loan Disbursement"),
			"fieldname": "loan_disbursement",
			"fieldtype": "Link",
			"options": "Loan Disbursement",
			"width": 140,
		},
		{
			"label": _("Loan Product"),
			"fieldname": "loan_product",
			"fieldtype": "Link",
			"options": "Loan Product",
			"width": 150,
		},
		{
			"label": _("Due Date"),
			"fieldname": "payment_date",
			"fieldtype": "Date",
			"width": 110,
		},
		{
			"label": _("Status"),
			"fieldname": "installment_status",
			"fieldtype": "Data",
			"width": 120,
		},
		{
			"label": _("Principal Portion"),
			"fieldname": "principal_amount",
			"fieldtype": "Currency",
			"width": 130,
		},
		{
			"label": _("Interest Portion"),
			"fieldname": "interest_amount",
			"fieldtype": "Currency",
			"width": 130,
		},
		{
			"label": _("Penalties and Charges"),
			"fieldname": "other_amount",
			"fieldtype": "Currency",
			"width": 130,
		},
		{
			"label": _("Installment Amount"),
			"fieldname": "total_payment",
			"fieldtype": "Currency",
			"width": 150,
		},
		{
			"label": _("Borrower Type"),
			"fieldname": "applicant_type",
			"fieldtype": "Data",
			"hidden": 1,
		},
	]


def get_monthly_columns():
	return [
		{"label": _("Month"), "fieldname": "period", "fieldtype": "Data", "width": 220},
		{"label": _("Installments"), "fieldname": "installments", "fieldtype": "Int", "width": 110},
		{
			"label": _("Principal Portion"),
			"fieldname": "principal_amount",
			"fieldtype": "Currency",
			"width": 150,
		},
		{
			"label": _("Interest Portion"),
			"fieldname": "interest_amount",
			"fieldtype": "Currency",
			"width": 150,
		},
		{
			"label": _("Penalties and Charges"),
			"fieldname": "other_amount",
			"fieldtype": "Currency",
			"width": 150,
		},
		{
			"label": _("Installment Amount"),
			"fieldname": "total_payment",
			"fieldtype": "Currency",
			"width": 160,
		},
	]


def get_data(filters):
	if not filters.get("company"):
		frappe.throw(_("Please select Company."))
	if not filters.get("as_on_date"):
		frappe.throw(_("Please select As on Date."))
	if filters.get("to_date") and getdate(filters.get("to_date")) < getdate(filters.get("as_on_date")):
		frappe.throw(_("From Date cannot be after To Date"))

	data = []
	if not filters.get("hide_unpaid"):
		data += get_unpaid_installments(filters)
	data += get_upcoming_installments(filters)

	applicant_names = get_applicant_names({(row.applicant_type, row.applicant) for row in data})
	for row in data:
		row.applicant_name = applicant_names.get((row.applicant_type, row.applicant))

	return data


def apply_loan_filters(query, filters, Loan):
	if filters.get("applicant_type"):
		query = query.where(Loan.applicant_type == filters.get("applicant_type"))
	if filters.get("applicant"):
		query = query.where(Loan.applicant == filters.get("applicant"))
	if filters.get("loan_product"):
		query = query.where(Loan.loan_product == filters.get("loan_product"))
	if filters.get("loan"):
		query = query.where(Loan.name == filters.get("loan"))

	return query


def get_unpaid_installments(filters):
	"""Amounts already called and not fully paid: one line per loan, disbursement and due date."""
	LoanDemand = frappe.qb.DocType("Loan Demand")
	Loan = frappe.qb.DocType("Loan")
	due_date = fn.Date(LoanDemand.demand_date)

	query = (
		frappe.qb.from_(LoanDemand)
		.join(Loan)
		.on(Loan.name == LoanDemand.loan)
		.select(
			LoanDemand.loan,
			LoanDemand.loan_disbursement,
			Loan.loan_product,
			Loan.applicant_type,
			Loan.applicant,
			due_date.as_("payment_date"),
			LoanDemand.demand_subtype,
			fn.Sum(LoanDemand.outstanding_amount).as_("outstanding_amount"),
		)
		.where(LoanDemand.docstatus == 1)
		.where(LoanDemand.outstanding_amount > 0)
		.where(Loan.docstatus == 1)
		.where(Loan.status.notin(["Closed", "Settled", "Written Off"]))
		.where(Loan.company == filters.get("company"))
		.groupby(LoanDemand.loan, LoanDemand.loan_disbursement, due_date, LoanDemand.demand_subtype)
		.orderby(due_date)
		.orderby(LoanDemand.loan)
	)
	query = apply_loan_filters(query, filters, Loan)
	if filters.get("loan_disbursement"):
		query = query.where(LoanDemand.loan_disbursement == filters.get("loan_disbursement"))
	if filters.get("to_date"):
		query = query.where(due_date <= filters.get("to_date"))

	rows = {}
	for demand in query.run(as_dict=True):
		key = (demand.loan, demand.loan_disbursement, demand.payment_date)
		row = rows.setdefault(
			key,
			frappe._dict(
				loan=demand.loan,
				loan_disbursement=demand.loan_disbursement,
				loan_product=demand.loan_product,
				applicant_type=demand.applicant_type,
				applicant=demand.applicant,
				payment_date=demand.payment_date,
				installment_status=_("Due and Unpaid"),
				unpaid=1,
				principal_amount=0.0,
				interest_amount=0.0,
				other_amount=0.0,
				total_payment=0.0,
			),
		)
		amount_field = {"Principal": "principal_amount", "Interest": "interest_amount"}.get(
			demand.demand_subtype, "other_amount"
		)
		row[amount_field] += flt(demand.outstanding_amount)
		row.total_payment += flt(demand.outstanding_amount)

	return list(rows.values())


def get_upcoming_installments(filters):
	"""Lines of the active repayment schedules that fall due from the chosen date and are not called yet."""
	LoanRepaymentSchedule = frappe.qb.DocType("Loan Repayment Schedule")
	RepaymentSchedule = frappe.qb.DocType("Repayment Schedule")
	Loan = frappe.qb.DocType("Loan")

	query = (
		frappe.qb.from_(LoanRepaymentSchedule)
		.join(RepaymentSchedule)
		.on(
			(RepaymentSchedule.parent == LoanRepaymentSchedule.name)
			& (RepaymentSchedule.parentfield == "repayment_schedule")
		)
		.join(Loan)
		.on(Loan.name == LoanRepaymentSchedule.loan)
		.select(
			LoanRepaymentSchedule.loan,
			LoanRepaymentSchedule.loan_disbursement,
			LoanRepaymentSchedule.loan_product,
			LoanRepaymentSchedule.company,
			Loan.applicant_type,
			Loan.applicant,
			RepaymentSchedule.payment_date,
			RepaymentSchedule.principal_amount,
			RepaymentSchedule.interest_amount,
			RepaymentSchedule.total_payment,
		)
		.where(LoanRepaymentSchedule.docstatus == 1)
		.where(LoanRepaymentSchedule.status == "Active")
		# the schedule of a loan that was written off stays active
		.where(Loan.status != "Written Off")
		.where(RepaymentSchedule.payment_date >= filters.get("as_on_date"))
		.where(RepaymentSchedule.demand_generated == 0)
		.where(LoanRepaymentSchedule.company == filters.get("company"))
	)
	query = apply_loan_filters(query, filters, Loan)
	if filters.get("loan_disbursement"):
		query = query.where(LoanRepaymentSchedule.loan_disbursement == filters.get("loan_disbursement"))
	if filters.get("to_date"):
		query = query.where(RepaymentSchedule.payment_date <= filters.get("to_date"))

	query = query.orderby(RepaymentSchedule.payment_date).orderby(LoanRepaymentSchedule.loan)

	rows = query.run(as_dict=True)
	for row in rows:
		row.installment_status = _("Upcoming")
		row.other_amount = 0.0

	return rows


def get_monthly_data(data):
	"""One line for the unpaid instalments, then one line per month of the instalments to come."""
	unpaid_label = _("Unpaid Installments")
	periods = {}
	for row in data:
		if row.get("unpaid"):
			key, label = None, unpaid_label
		else:
			key = get_first_day(row.payment_date)
			label = formatdate(key, "MMMM yyyy")

		period = periods.setdefault(
			key,
			frappe._dict(
				period=label,
				installments=0,
				principal_amount=0.0,
				interest_amount=0.0,
				other_amount=0.0,
				total_payment=0.0,
			),
		)
		period.installments += 1
		for fieldname in ("principal_amount", "interest_amount", "other_amount", "total_payment"):
			period[fieldname] += flt(row.get(fieldname))

	# unpaid first, then the months in order
	return [periods[key] for key in sorted(periods, key=lambda d: (d is not None, d))]
