# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.utils import add_days, flt, getdate, nowdate

from kb_lending.loan_management.utils import (
    get_amounts_not_reflected_in_system_for_bank_reconciliation_statement,
    get_entries_for_bank_clearance_summary,
    get_entries_for_bank_reconciliation_statement,
    get_ld_matching_query,
    get_lr_matching_query,
    get_payment_entries_for_bank_clearance,
)
from kb_lending.tests.test_utils import (
    create_loan,
    create_repayment_entry,
    make_loan_disbursement_entry,
)
from kb_lending.tests.utils import LendingTestSuite


class TestLoanBankEntries(LendingTestSuite):
    def test_bank_reconciliation_matching_query(self):
        loan = create_loan(
            "_Test Customer 1",
            "Personal Loan",
            50000,
            "Repay Over Number of Periods",
            2,
        )
        loan.submit()
        disbursement = make_loan_disbursement_entry(
            loan.name, 50000, withhold_security_deposit=True
        )
        disbursement.db_set("reference_number", "REF-LD-1")

        # the withheld deposit is posted back to the bank, so the bank pays out the net amount
        net_amount = 50000 - disbursement.monthly_repayment_amount
        transaction = frappe._dict(
            party_type="Customer", party="_Test Customer 1", reference_number="REF-LD-1"
        )

        def get_match(exact_match, amount):
            transaction.unallocated_amount = amount
            query = get_ld_matching_query(
                disbursement.disbursement_account, exact_match, transaction
            )
            return next(
                (
                    row
                    for row in query.run(as_dict=True)
                    if row.name == disbursement.name
                ),
                None,
            )

        # the Bank Reconciliation Tool dialog reads these columns by name
        row = get_match(False, net_amount)
        self.assertEqual(row.rank, 3)  # reference + party + base
        self.assertEqual(row.paid_amount, net_amount)
        self.assertEqual(row.reference_no, "REF-LD-1")
        self.assertEqual(row.posting_date, getdate(disbursement.posting_date))
        self.assertEqual(
            (row.party_type, row.party), (loan.applicant_type, loan.applicant)
        )
        self.assertEqual(
            row.currency,
            frappe.get_cached_value("Company", loan.company, "default_currency"),
        )

        # exact match uses the net bank amount, not the disbursed amount
        self.assertIsNotNone(get_match(True, net_amount))
        self.assertIsNone(get_match(True, 50000))

        # no reference or party match only keeps the base rank
        transaction.update(party="_Test Customer 2", reference_number="REF-OTHER")
        self.assertEqual(get_match(False, net_amount).rank, 1)

    def test_bank_reconciliation_for_back_dated_disbursement(self):
        loan = create_loan(
            "_Test Customer 1",
            "Personal Loan",
            50000,
            "Repay Over Number of Periods",
            2,
            posting_date=add_days(nowdate(), -30),
        )
        loan.submit()

        # paid 20 days ago, entered today: the GL is dated today
        disbursement_date = add_days(nowdate(), -20)
        disbursement = make_loan_disbursement_entry(
            loan.name,
            50000,
            disbursement_date=disbursement_date,
            withhold_security_deposit=True,
        )
        net_amount = 50000 - disbursement.monthly_repayment_amount
        account = disbursement.disbursement_account
        yesterday = add_days(nowdate(), -1)

        # like Payment Entry: matched by Posting Date, or by Reference Date when filtering by it
        disbursement.db_set("reference_date", disbursement_date)
        transaction = frappe._dict(
            unallocated_amount=net_amount, party_type=None, party=None
        )

        def is_matched(**date_filters):
            query = get_ld_matching_query(
                account, True, transaction, frappe._dict(date_filters)
            )
            return disbursement.name in [row.name for row in query.run(as_dict=True)]

        self.assertFalse(is_matched(from_date=disbursement_date, to_date=yesterday))
        self.assertTrue(is_matched(from_date=disbursement_date, to_date=nowdate()))
        self.assertTrue(
            is_matched(
                filter_by_reference_date=1,
                from_reference_date=disbursement_date,
                to_reference_date=yesterday,
            )
        )

        # Bank Clearance lists it by Posting Date, for the net amount
        def get_bank_clearance_row(from_date, to_date):
            entries = get_payment_entries_for_bank_clearance(
                from_date, to_date, account, None, 1, 0
            )
            return next(
                (row for row in entries if row.payment_entry == disbursement.name), None
            )

        self.assertIsNone(get_bank_clearance_row(disbursement_date, yesterday))
        self.assertEqual(
            get_bank_clearance_row(nowdate(), nowdate()).credit, net_amount
        )

        def get_uncleared_entry(report_date):
            filters = frappe._dict(account=account, report_date=report_date)
            entries = get_entries_for_bank_reconciliation_statement(filters)
            return next(
                (row for row in entries if row.payment_entry == disbursement.name), None
            )

        def get_not_reflected(report_date):
            filters = frappe._dict(account=account, report_date=report_date)
            return (
                get_amounts_not_reflected_in_system_for_bank_reconciliation_statement(
                    filters
                )
            )

        # not cleared: counted from the GL date, for the net amount
        self.assertIsNone(get_uncleared_entry(yesterday))
        row = get_uncleared_entry(nowdate())
        self.assertEqual(flt(row.credit - row.debit), net_amount)

        # cleared before the GL date: paid out by the bank but not in the GL yet
        not_reflected_before = get_not_reflected(yesterday)
        disbursement.db_set("clearance_date", disbursement_date)

        self.assertEqual(
            flt(get_not_reflected(yesterday) - not_reflected_before), -net_amount
        )
        self.assertIsNone(get_uncleared_entry(nowdate()))

        # not counted once this bank is not its Disbursement Account
        disbursement.db_set("disbursement_account", "Payment Account - _TC")
        self.assertEqual(get_not_reflected(yesterday), not_reflected_before)

    def test_bank_reconciliation_for_disbursement_posted_on_disbursement_date(self):
        loan = create_loan(
            "_Test Customer 1",
            "Personal Loan",
            50000,
            "Repay Over Number of Periods",
            2,
            posting_date=add_days(nowdate(), -30),
        )
        loan.submit()

        # an old disbursement is in the ledger on its Disbursement Date, not on its Posting Date
        disbursement_date = add_days(nowdate(), -20)
        disbursement = make_loan_disbursement_entry(
            loan.name, 50000, disbursement_date=disbursement_date
        )
        frappe.db.set_value(
            "GL Entry",
            {"voucher_type": "Loan Disbursement", "voucher_no": disbursement.name},
            "posting_date",
            disbursement_date,
        )
        account = disbursement.disbursement_account

        def get_bank_clearance_row(from_date, to_date):
            entries = get_payment_entries_for_bank_clearance(
                from_date, to_date, account, None, 1, 0
            )
            return next(
                (row for row in entries if row.payment_entry == disbursement.name), None
            )

        self.assertIsNone(get_bank_clearance_row(nowdate(), nowdate()))
        row = get_bank_clearance_row(disbursement_date, disbursement_date)
        self.assertEqual(getdate(row.posting_date), getdate(disbursement_date))

        transaction = frappe._dict(party_type=None, party=None)
        date_filters = frappe._dict(
            from_date=disbursement_date, to_date=disbursement_date
        )
        query = get_ld_matching_query(account, False, transaction, date_filters)
        self.assertIn(disbursement.name, [row.name for row in query.run(as_dict=True)])

    def test_bank_screens_list_a_repayment_on_the_day_it_is_posted(self):
        loan = create_loan(
            "_Test Customer 1",
            "Personal Loan",
            50000,
            "Repay Over Number of Periods",
            2,
        )
        loan.submit()
        make_loan_disbursement_entry(loan.name, 50000)
        repayment = create_repayment_entry(loan.name, nowdate(), 1000)
        repayment.submit()

        # the posting date of a repayment has a time, the dates of the bank screens have none
        account, today, yesterday = (
            repayment.payment_account,
            nowdate(),
            add_days(nowdate(), -1),
        )

        def get_uncleared_entry(report_date):
            filters = frappe._dict(account=account, report_date=report_date)
            entries = get_entries_for_bank_reconciliation_statement(filters)
            return next(
                (row for row in entries if row.payment_entry == repayment.name), None
            )

        def get_summary_row(from_date, to_date):
            filters = frappe._dict(
                account=account, from_date=from_date, to_date=to_date
            )
            entries = get_entries_for_bank_clearance_summary(filters)
            return next((row for row in entries if row[1] == repayment.name), None)

        def get_bank_clearance_row(from_date, to_date):
            entries = get_payment_entries_for_bank_clearance(
                from_date, to_date, account, None, 1, 0
            )
            return next(
                (row for row in entries if row.payment_entry == repayment.name), None
            )

        def is_matched(from_date, to_date):
            transaction = frappe._dict(
                unallocated_amount=1000, party_type=None, party=None
            )
            date_filters = frappe._dict(from_date=from_date, to_date=to_date)
            rows = get_lr_matching_query(account, True, transaction, date_filters).run(
                as_dict=True
            )
            return repayment.name in [row.name for row in rows]

        self.assertIsNone(get_uncleared_entry(yesterday))
        self.assertEqual(get_uncleared_entry(today).debit, 1000)
        self.assertIsNone(get_summary_row(yesterday, yesterday))
        self.assertEqual(get_summary_row(today, today)[6], 1000)
        self.assertIsNone(get_bank_clearance_row(yesterday, yesterday))
        self.assertEqual(get_bank_clearance_row(today, today).debit, 1000)
        self.assertFalse(is_matched(yesterday, yesterday))
        self.assertTrue(is_matched(today, today))

        repayment.db_set("clearance_date", today)
        self.assertIsNone(get_uncleared_entry(today))
