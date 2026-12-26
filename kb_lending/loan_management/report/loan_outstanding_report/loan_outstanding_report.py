import frappe
from frappe import _
from frappe.query_builder import Case, DocType
from frappe.query_builder import functions as fn
from frappe.utils import add_days, cint, date_diff, flt, getdate, nowdate

from kb_lending.loan_management.doctype.loan_repayment.loan_repayment import (
	get_pending_principal_amount,
)

# These documents settle an amount due without any payment
WAIVER_TYPES = ("Interest Waiver", "Penalty Waiver", "Charges Waiver")

# Figures that belong to the loan as a whole (a term loan paid out in several tranches has one balance)
LOAN_LEVEL_FIELDS = (
	"loan_amount",
	"principal_amount_paid",
	"total_interest_paid",
	"total_amount_paid",
	"pending_principal_amount",
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	# A run scheduled by e-mail has no browser to fill in the defaults
	if not filters.get("company"):
		filters.company = frappe.defaults.get_user_default("Company")
	if not filters.get("as_on_date"):
		filters.as_on_date = nowdate()

	columns = get_columns(filters)
	data = get_data(filters)
	chart = get_chart_data(data)

	return columns, data, None, chart


def get_chart_data(data):
	total_principal_outstanding = sum(flt(row.get("pending_principal_amount")) for row in data)
	total_principal_overdue = sum(flt(row.get("principal_overdue")) for row in data)
	total_interest_overdue = sum(flt(row.get("interest_overdue")) for row in data)

	chart = {
		"data": {
			"labels": [
				_("Outstanding Principal"),
				_("Principal Due and Unpaid"),
				_("Interest Due and Unpaid"),
			],
			"datasets": [
				{
					"name": _("Amounts"),
					"values": [total_principal_outstanding, total_principal_overdue, total_interest_overdue],
				},
			],
		},
		"type": "donut",
		"colors": ["#fc4f51", "#78d6ff", "#7575ff"],
	}
	return chart


def show_disbursements(filters):
	filters = filters or {}
	return bool(cint(filters.get("show_disbursements")) or filters.get("loan_disbursement"))


def get_columns(filters=None):
	return [
		{"label": _("Loan"), "fieldname": "loan", "fieldtype": "Link", "options": "Loan", "width": 180},
		{
			"label": _("Borrower"),
			"fieldname": "applicant",
			"fieldtype": "Dynamic Link",
			"options": "applicant_type",
			"width": 130,
		},
		{"label": _("Borrower Name"), "fieldname": "applicant_name", "fieldtype": "Data", "width": 180},
		{
			"label": _("Loan Product"),
			"fieldname": "loan_product",
			"fieldtype": "Link",
			"options": "Loan Product",
			"width": 150,
		},
		{"label": _("Loan Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 110},
		{"label": _("Loan Amount"), "fieldname": "loan_amount", "fieldtype": "Currency", "width": 130},
		{
			"label": _("Loan Disbursement"),
			"fieldname": "loan_disbursement",
			"fieldtype": "Link",
			"options": "Loan Disbursement",
			"width": 150,
			"hidden": 0 if show_disbursements(filters) else 1,
		},
		{
			"label": _("Disbursement Date"),
			"fieldname": "disbursement_date",
			"fieldtype": "Date",
			"width": 110,
		},
		{
			"label": _("Disbursed Amount"),
			"fieldname": "disbursed_amount",
			"fieldtype": "Currency",
			"width": 130,
		},
		{
			"label": _("Monthly Installment"),
			"fieldname": "monthly_repayment_amount",
			"fieldtype": "Currency",
			"width": 130,
		},
		{
			"label": _("Last Due Date"),
			"fieldname": "maturity_date",
			"fieldtype": "Date",
			"width": 110,
		},
		{
			"label": _("Principal Repaid"),
			"fieldname": "principal_amount_paid",
			"fieldtype": "Currency",
			"width": 140,
		},
		{
			"label": _("Interest Paid"),
			"fieldname": "total_interest_paid",
			"fieldtype": "Currency",
			"width": 130,
		},
		{
			"label": _("Total Repaid"),
			"fieldname": "total_amount_paid",
			"fieldtype": "Currency",
			"width": 140,
		},
		{
			"label": _("Outstanding Principal"),
			"fieldname": "pending_principal_amount",
			"fieldtype": "Currency",
			"width": 150,
		},
		{
			"label": _("Principal Due and Unpaid"),
			"fieldname": "principal_overdue",
			"fieldtype": "Currency",
			"width": 150,
		},
		{
			"label": _("Interest Due and Unpaid"),
			"fieldname": "interest_overdue",
			"fieldtype": "Currency",
			"width": 150,
		},
		{
			"label": _("Unpaid Installments"),
			"fieldname": "total_installments_overdue",
			"fieldtype": "Int",
			"width": 120,
			"disable_total": 1,
		},
		{
			"label": _("Days Past Due"),
			"fieldname": "days_past_due",
			"fieldtype": "Int",
			"width": 120,
			"disable_total": 1,
		},
		{
			"label": _("Number of Installments"),
			"fieldname": "repayment_period",
			"fieldtype": "Int",
			"width": 100,
			"disable_total": 1,
		},
		{
			"label": _("Installments Raised"),
			"fieldname": "total_installments_raised",
			"fieldtype": "Int",
			"width": 100,
			"disable_total": 1,
		},
		{
			"label": _("Installments Paid"),
			"fieldname": "total_installments_paid",
			"fieldtype": "Int",
			"width": 100,
			"disable_total": 1,
		},
		{
			"label": _("Interest Rate (%)"),
			"fieldname": "rate_of_interest",
			"fieldtype": "Percent",
			"width": 120,
			"disable_total": 1,
		},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 130},
		{"label": _("Borrower Type"), "fieldname": "applicant_type", "fieldtype": "Data", "hidden": 1},
	]


def get_data(filters):
	filters = frappe._dict(filters or {})
	as_on_date = getdate(filters.get("as_on_date") or nowdate())

	disbursement_records = get_disbursements(filters, as_on_date)
	if not disbursement_records:
		return []

	loans = list({record.loan for record in disbursement_records})
	repayment_map = get_bulk_repayment_details(loans, as_on_date)
	adjustment_map = get_bulk_balance_adjustments(loans, as_on_date)
	write_off_map = get_bulk_write_offs(loans, as_on_date)
	disbursed_as_on_date_map = get_disbursed_amount_as_on_date(loans, as_on_date)
	demand_map = get_overdues_for_loans(loans, as_on_date)
	schedule_map = get_bulk_emi_details([record.loan_disbursement for record in disbursement_records])
	applicant_names = get_applicant_names(
		{(record.applicant_type, record.applicant) for record in disbursement_records}
	)

	records_by_loan = {}
	for record in disbursement_records:
		records_by_loan.setdefault(record.loan, []).append(record)

	report_rows = []
	for loan, records in records_by_loan.items():
		loan_record = records[0]
		is_line_of_credit = loan_record.repayment_schedule_type == "Line of Credit"
		is_written_off = flt(write_off_map.get(loan)) > 0
		loan_repayments = {
			disbursement: totals
			for (repaid_loan, disbursement), totals in repayment_map.items()
			if repaid_loan == loan
		}
		loan_demands = {
			disbursement: position
			for (demand_loan, disbursement), position in demand_map.items()
			if demand_loan == loan
		}

		tranche_rows = []
		for record in records:
			disbursement = record.loan_disbursement
			schedule = schedule_map.get(disbursement) or {}
			if schedule and schedule.get("status") != "Active" and record.status != "Closed":
				schedule = {}

			tranche_row = frappe._dict(
				loan_disbursement=disbursement,
				disbursement_date=record.disbursement_date,
				disbursed_amount=flt(record.disbursed_amount),
				# left empty for a tranche whose schedule was replaced by a later one
				monthly_repayment_amount=schedule.get("monthly_repayment_amount"),
				maturity_date=schedule.get("maturity_date"),
				repayment_period=schedule.get("repayment_period"),
			)
			tranche_row.update(get_demand_figures([loan_demands.get(disbursement)], as_on_date, is_written_off))
			if is_line_of_credit:
				# every drawdown of a line of credit is repaid on its own
				totals = loan_repayments.get(disbursement) or {}
				tranche_row.update(
					principal_amount_paid=flt(totals.get("principal_amount_paid")),
					total_interest_paid=flt(totals.get("total_interest_paid")),
					total_amount_paid=flt(totals.get("total_amount_paid")),
					pending_principal_amount=flt(record.disbursed_amount)
					- flt(totals.get("principal_amount_paid")),
				)
			tranche_rows.append(tranche_row)

		loan_row = frappe._dict(
			loan=loan,
			applicant_type=loan_record.applicant_type,
			applicant=loan_record.applicant,
			applicant_name=applicant_names.get((loan_record.applicant_type, loan_record.applicant)),
			loan_product=loan_record.loan_product,
			posting_date=loan_record.posting_date,
			loan_amount=flt(loan_record.loan_amount),
			rate_of_interest=loan_record.rate_of_interest,
			status=_(loan_record.status),
		)

		if is_line_of_credit:
			# the drawdowns, plus any repayment that names no disbursement
			repayments = [*tranche_rows, loan_repayments.get(None) or {}]
			for fieldname in ("principal_amount_paid", "total_interest_paid", "total_amount_paid"):
				loan_row[fieldname] = sum(flt(totals.get(fieldname)) for totals in repayments)
			loan_row.pending_principal_amount = sum(
				flt(row.pending_principal_amount) for row in tranche_rows
			) - flt((loan_repayments.get(None) or {}).get("principal_amount_paid"))
		else:
			for fieldname in ("principal_amount_paid", "total_interest_paid", "total_amount_paid"):
				loan_row[fieldname] = sum(flt(totals.get(fieldname)) for totals in loan_repayments.values())

			adjustments = adjustment_map.get(loan, {})
			disbursed_as_on_date = flt(disbursed_as_on_date_map.get(loan))
			was_fully_disbursed_as_on_date = disbursed_as_on_date >= flt(loan_record.loan_amount)
			status_for_formula = (
				loan_record.status if was_fully_disbursed_as_on_date else "Partially Disbursed"
			)

			loan_row.pending_principal_amount = get_pending_principal_amount(
				frappe._dict(
					status=status_for_formula,
					repayment_schedule_type=loan_record.repayment_schedule_type,
					disbursed_amount=disbursed_as_on_date,
					total_payment=loan_record.total_payment,
					debit_adjustment_amount=flt(adjustments.get("debit_adjustment_amount")),
					credit_adjustment_amount=flt(adjustments.get("credit_adjustment_amount")),
					total_principal_paid=loan_row.principal_amount_paid,
					total_interest_payable=loan_record.total_interest_payable,
				)
			)

		if is_written_off:
			# the whole balance is written off at once; what is recovered later is an income, not a repayment due
			loan_row.pending_principal_amount = max(
				flt(loan_row.pending_principal_amount - flt(write_off_map.get(loan)), 2), 0
			)

		if not cint(filters.get("include_closed")) and is_closed_as_on_date(
			loan_record, loan_row.pending_principal_amount, as_on_date, is_written_off
		):
			continue

		if show_disbursements(filters):
			for idx, tranche_row in enumerate(tranche_rows):
				row = frappe._dict(loan_row)
				if idx or is_line_of_credit:
					# loan-level figures are shown once, so that the total row stays right
					for fieldname in LOAN_LEVEL_FIELDS:
						row[fieldname] = None
				if not idx:
					row.loan_amount = loan_row.loan_amount
					if loan_demands.get(None):
						# called amounts that name no disbursement go with the first line of the loan
						add_figures(
							tranche_row, get_demand_figures([loan_demands[None]], as_on_date, is_written_off)
						)
				row.update(tranche_row)
				report_rows.append(row)
		else:
			loan_row.update(
				loan_disbursement=tranche_rows[0].loan_disbursement if len(tranche_rows) == 1 else None,
				disbursement_date=min(row.disbursement_date for row in tranche_rows),
				disbursed_amount=sum(row.disbursed_amount for row in tranche_rows),
				monthly_repayment_amount=sum(flt(row.monthly_repayment_amount) for row in tranche_rows),
				maturity_date=max((row.maturity_date for row in tranche_rows if row.maturity_date), default=None),
				repayment_period=max(cint(row.repayment_period) for row in tranche_rows)
				or cint(loan_record.repayment_periods),
			)
			loan_row.update(get_demand_figures(list(loan_demands.values()), as_on_date, is_written_off))
			report_rows.append(loan_row)

	return report_rows


def is_closed_as_on_date(loan_record, pending_principal_amount, as_on_date, is_written_off=False):
	if is_written_off:
		return True
	if loan_record.status != "Closed":
		return False
	if loan_record.closure_date:
		return getdate(loan_record.closure_date) <= as_on_date
	# closed without a recorded date: listed as long as a balance remained
	return flt(pending_principal_amount, 2) <= 0


def get_demand_figures(positions, as_on_date, is_written_off=False):
	"""Adds up the called-and-unpaid position of one or several disbursements."""
	positions = [position for position in positions if position]
	oldest_unpaid = min(
		(position["oldest_unpaid"] for position in positions if position["oldest_unpaid"]), default=None
	)
	raised = sum(position["installments_raised"] for position in positions)
	unpaid = sum(position["installments_unpaid"] for position in positions)

	if is_written_off:
		# nothing is due any more on what had been called
		return {
			"principal_overdue": 0,
			"interest_overdue": 0,
			"total_installments_raised": raised,
			"total_installments_paid": raised - unpaid,
			"total_installments_overdue": 0,
			"days_past_due": 0,
		}

	return {
		"principal_overdue": sum(position["principal_overdue"] for position in positions),
		"interest_overdue": sum(position["interest_overdue"] for position in positions),
		"total_installments_raised": raised,
		"total_installments_paid": raised - unpaid,
		"total_installments_overdue": unpaid,
		# same count as on the loan: the day the oldest unpaid instalment fell due is day one
		"days_past_due": date_diff(as_on_date, oldest_unpaid) + 1 if oldest_unpaid else 0,
	}


def add_figures(row, figures):
	for fieldname in (
		"principal_overdue",
		"interest_overdue",
		"total_installments_raised",
		"total_installments_paid",
		"total_installments_overdue",
	):
		row[fieldname] = flt(row.get(fieldname)) + flt(figures.get(fieldname))
	row["days_past_due"] = max(cint(row.get("days_past_due")), cint(figures.get("days_past_due")))


def get_disbursements(filters, as_on_date):
	Loan = DocType("Loan")
	LoanDisbursement = DocType("Loan Disbursement")

	loan_disbursement_query = (
		frappe.qb.from_(LoanDisbursement)
		.inner_join(Loan)
		.on(Loan.name == LoanDisbursement.against_loan)
		.select(
			LoanDisbursement.name.as_("loan_disbursement"),
			LoanDisbursement.disbursement_date,
			LoanDisbursement.disbursed_amount,
			Loan.name.as_("loan"),
			Loan.applicant_type,
			Loan.applicant,
			Loan.loan_product,
			Loan.posting_date,
			Loan.loan_amount,
			Loan.status,
			Loan.closure_date,
			Loan.rate_of_interest,
			Loan.repayment_schedule_type,
			Loan.repayment_periods,
			Loan.total_payment,
			Loan.total_interest_payable,
		)
		.where(Loan.docstatus == 1)
		.where(LoanDisbursement.docstatus == 1)
		.where(LoanDisbursement.disbursement_date <= as_on_date)
		.orderby(Loan.posting_date)
		.orderby(Loan.name)
		.orderby(LoanDisbursement.disbursement_date)
		.orderby(LoanDisbursement.name)
	)

	if filters.get("company"):
		loan_disbursement_query = loan_disbursement_query.where(Loan.company == filters["company"])
	if filters.get("applicant_type"):
		loan_disbursement_query = loan_disbursement_query.where(
			Loan.applicant_type == filters["applicant_type"]
		)
	if filters.get("loan_product"):
		loan_disbursement_query = loan_disbursement_query.where(
			Loan.loan_product == filters["loan_product"]
		)
	if filters.get("applicant"):
		loan_disbursement_query = loan_disbursement_query.where(Loan.applicant == filters["applicant"])
	if filters.get("loan"):
		loan_disbursement_query = loan_disbursement_query.where(Loan.name == filters["loan"])
	if filters.get("loan_disbursement"):
		loan_disbursement_query = loan_disbursement_query.where(
			LoanDisbursement.name == filters["loan_disbursement"]
		)

	return loan_disbursement_query.run(as_dict=True)


def get_bulk_repayment_details(loans, as_on_date):
	"""Repayments with a value date up to the date: {(loan, disbursement or None): totals}."""
	Repayment = DocType("Loan Repayment")

	raw_repayment_data = (
		frappe.qb.from_(Repayment)
		.select(
			Repayment.against_loan.as_("loan"),
			Repayment.loan_disbursement.as_("loan_disbursement"),
			fn.Sum(Repayment.principal_amount_paid).as_("principal_amount_paid"),
			fn.Sum(
				Case().when(Repayment.repayment_type.isin(WAIVER_TYPES), 0).else_(Repayment.total_interest_paid)
			).as_("total_interest_paid"),
			fn.Sum(
				Case().when(Repayment.repayment_type.isin(WAIVER_TYPES), 0).else_(Repayment.amount_paid)
			).as_("total_amount_paid"),
		)
		.where(
			(Repayment.docstatus == 1)
			& (Repayment.against_loan.isin(loans))
			# the value date carries a time of day
			& (Repayment.value_date < add_days(as_on_date, 1))
		)
		.groupby(Repayment.against_loan, Repayment.loan_disbursement)
	).run(as_dict=True)

	repayment_map = {}
	for row in raw_repayment_data:
		repayment_map[(row.get("loan"), row.get("loan_disbursement") or None)] = {
			"principal_amount_paid": flt(row.get("principal_amount_paid")),
			"total_interest_paid": flt(row.get("total_interest_paid")),
			"total_amount_paid": flt(row.get("total_amount_paid")),
		}

	return repayment_map


def get_bulk_balance_adjustments(loans, as_on_date):
	LoanBalanceAdjustment = DocType("Loan Balance Adjustment")

	raw_adjustment_data = (
		frappe.qb.from_(LoanBalanceAdjustment)
		.select(
			LoanBalanceAdjustment.loan,
			LoanBalanceAdjustment.adjustment_type,
			fn.Sum(LoanBalanceAdjustment.amount).as_("amount"),
		)
		.where(
			(LoanBalanceAdjustment.docstatus == 1)
			& (LoanBalanceAdjustment.loan.isin(loans))
			& (LoanBalanceAdjustment.posting_date <= as_on_date)
		)
		.groupby(LoanBalanceAdjustment.loan, LoanBalanceAdjustment.adjustment_type)
	).run(as_dict=True)

	adjustment_map = {}
	for row in raw_adjustment_data:
		totals = adjustment_map.setdefault(
			row["loan"], {"debit_adjustment_amount": 0.0, "credit_adjustment_amount": 0.0}
		)
		if row["adjustment_type"] == "Debit Adjustment":
			totals["debit_adjustment_amount"] = flt(row["amount"])
		elif row["adjustment_type"] == "Credit Adjustment":
			totals["credit_adjustment_amount"] = flt(row["amount"])

	return adjustment_map


def get_bulk_write_offs(loans, as_on_date):
	"""Principal written off up to the date, by loan."""
	WriteOff = DocType("Loan Write Off")

	rows = (
		frappe.qb.from_(WriteOff)
		.select(WriteOff.loan, fn.Sum(WriteOff.write_off_amount))
		.where((WriteOff.docstatus == 1) & (WriteOff.loan.isin(loans)) & (WriteOff.value_date <= as_on_date))
		.groupby(WriteOff.loan)
	).run()

	return {row[0]: flt(row[1]) for row in rows}


def get_disbursed_amount_as_on_date(loans, as_on_date):
	LoanDisbursement = DocType("Loan Disbursement")

	raw_data = (
		frappe.qb.from_(LoanDisbursement)
		.select(LoanDisbursement.against_loan.as_("loan"), fn.Sum(LoanDisbursement.disbursed_amount))
		.where(
			(LoanDisbursement.docstatus == 1)
			& (LoanDisbursement.against_loan.isin(loans))
			& (LoanDisbursement.disbursement_date <= as_on_date)
		)
		.groupby(LoanDisbursement.against_loan)
	).run()

	return {row[0]: flt(row[1]) for row in raw_data}


def get_bulk_emi_details(disbursement_names):
	"""Instalment amount, number of instalments and last due date of the schedule in force."""
	RepaymentSchedule = DocType("Loan Repayment Schedule")
	raw_emi_data = (
		frappe.qb.from_(RepaymentSchedule)
		.select(
			RepaymentSchedule.loan_disbursement,
			RepaymentSchedule.status,
			RepaymentSchedule.repayment_periods,
			RepaymentSchedule.monthly_repayment_amount,
			RepaymentSchedule.maturity_date,
		)
		.where(
			(RepaymentSchedule.loan_disbursement.isin(disbursement_names))
			& (RepaymentSchedule.docstatus == 1)
			& (RepaymentSchedule.status.isin(["Active", "Closed"]))
		)
		.orderby(RepaymentSchedule.creation)
	).run(as_dict=True)

	emi_summary_map = {}
	for row in raw_emi_data:
		# an active schedule wins over the closed one it may have replaced
		if row["status"] == "Closed" and row["loan_disbursement"] in emi_summary_map:
			continue
		emi_summary_map[row["loan_disbursement"]] = {
			"status": row["status"],
			"repayment_period": cint(row.get("repayment_periods")),
			"monthly_repayment_amount": flt(row.get("monthly_repayment_amount")),
			"maturity_date": row.get("maturity_date"),
		}
	return emi_summary_map


def get_overdues_for_loans(loans, as_on_date):
	"""Principal and interest called up to the date and their unpaid part as on that date.

	Returns {(loan, disbursement or None): position}. An instalment is the set of demands of one
	disbursement that fall due on the same day.
	"""
	LoanDemand = DocType("Loan Demand")
	RepaymentDetail = DocType("Loan Repayment Detail")
	Repayment = DocType("Loan Repayment")
	next_day = add_days(as_on_date, 1)

	demand_conditions = (
		(LoanDemand.docstatus == 1)
		& (LoanDemand.loan.isin(loans))
		& (LoanDemand.demand_subtype.isin(["Principal", "Interest"]))
		# the demand date carries a time of day
		& (LoanDemand.demand_date < next_day)
	)

	raw_demand_data = (
		frappe.qb.from_(LoanDemand)
		.select(
			LoanDemand.name.as_("demand"),
			LoanDemand.loan.as_("loan"),
			LoanDemand.loan_disbursement.as_("loan_disbursement"),
			LoanDemand.demand_subtype,
			fn.Date(LoanDemand.demand_date).as_("demand_date"),
			LoanDemand.demand_amount,
			LoanDemand.paid_amount,
		)
		.where(demand_conditions)
	).run(as_dict=True)

	if not raw_demand_data:
		return {}

	# what each demand had received as on the date, from the allocation lines of the repayments
	allocations = (
		frappe.qb.from_(RepaymentDetail)
		.inner_join(LoanDemand)
		.on(LoanDemand.name == RepaymentDetail.loan_demand)
		.inner_join(Repayment)
		.on(Repayment.name == RepaymentDetail.parent)
		.select(
			RepaymentDetail.loan_demand.as_("demand"),
			fn.Sum(
				Case()
				.when((Repayment.docstatus == 1) & (Repayment.value_date < next_day), RepaymentDetail.paid_amount)
				.else_(0)
			).as_("paid"),
		)
		.where(demand_conditions)
		.groupby(RepaymentDetail.loan_demand)
	).run(as_dict=True)
	paid_via_repayment_detail = {row["demand"]: flt(row["paid"]) for row in allocations}

	installments = {}
	demand_map = {}
	for row in raw_demand_data:
		key = (row["loan"], row["loan_disbursement"] or None)
		if row["demand"] in paid_via_repayment_detail:
			paid = paid_via_repayment_detail[row["demand"]]
		else:
			# Some demands are created already fully paid, with no Loan
			# Repayment Detail allocation, and never get one later.
			paid = flt(row["paid_amount"])

		outstanding = flt(row["demand_amount"]) - paid
		position = demand_map.setdefault(
			key,
			{
				"principal_overdue": 0.0,
				"interest_overdue": 0.0,
				"installments_raised": 0,
				"installments_unpaid": 0,
				"oldest_unpaid": None,
			},
		)
		if row["demand_subtype"] == "Principal":
			position["principal_overdue"] += outstanding
		else:
			position["interest_overdue"] += outstanding

		installment = (*key, row["demand_date"])
		installments[installment] = installments.get(installment, 0.0) + outstanding

	for (loan, loan_disbursement, demand_date), outstanding in installments.items():
		position = demand_map[(loan, loan_disbursement)]
		position["installments_raised"] += 1
		if flt(outstanding, 2) > 0:
			position["installments_unpaid"] += 1
			if not position["oldest_unpaid"] or demand_date < position["oldest_unpaid"]:
				position["oldest_unpaid"] = demand_date

	return demand_map


def get_applicant_names(applicants):
	"""Returns {(applicant_type, applicant): name} for the given (applicant_type, applicant) pairs.

	Loan.applicant_name cannot be relied upon: only the form fills it, and only for employees.
	"""
	name_fields = {"Customer": "customer_name", "Employee": "employee_name"}
	names = {}
	for applicant_type, name_field in name_fields.items():
		ids = list({applicant for doctype, applicant in applicants if doctype == applicant_type and applicant})
		if not ids:
			continue
		for row in frappe.get_all(applicant_type, filters={"name": ("in", ids)}, fields=["name", name_field]):
			names[(applicant_type, row.name)] = row.get(name_field)
	return names
