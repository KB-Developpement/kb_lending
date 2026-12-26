// Copyright (c) 2016, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt
/* eslint-disable */

frappe.query_reports["Loan Repayment and Closure"] = {
	"filters": [
		{
			"fieldname":"company",
			"label": __("Company"),
			"fieldtype": "Link",
			"options": "Company",
			"reqd": 1,
			"default": frappe.defaults.get_user_default("Company")
		},
		{
			"fieldname":"loan_product",
			"label": __("Loan Product"),
			"fieldtype": "Link",
			"options": "Loan Product",
		},
		{
			"fieldname":"from_date",
			"label": __("From Value Date"),
			"fieldtype": "Date",
			"reqd": 1,
			"default": frappe.datetime.add_months(frappe.datetime.get_today(), -1)
		},
		{
			"fieldname":"to_date",
			"label": __("To Value Date"),
			"fieldtype": "Date",
			"reqd": 1,
			"default": frappe.datetime.get_today()
		},
		{
			"fieldname":"loan",
			"label": __("Loan"),
			"fieldtype": "Link",
			"options": "Loan",
		},
		{
			"fieldname":"applicant_type",
			"label": __("Borrower Type"),
			"fieldtype": "Select",
			"options": ["", "Customer", "Employee"],
			on_change: function() {
				frappe.query_report.set_filter_value('applicant', "");
				frappe.query_report.refresh();
			}
		},
		{
			"fieldname": "applicant",
			"label": __("Borrower"),
			"fieldtype": "Dynamic Link",
			"get_options": function() {
				var applicant_type = frappe.query_report.get_filter_value('applicant_type');
				var applicant = frappe.query_report.get_filter_value('applicant');
				if(applicant && !applicant_type) {
					frappe.throw(__("Please select the borrower type first"));
				}
				return applicant_type;
			}

		},
	]
};
