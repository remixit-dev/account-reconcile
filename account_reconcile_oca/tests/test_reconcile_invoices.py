# Copyright 2026 Remixit
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).
import time

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import TestAccountReconciliationCommon


@tagged("post_install", "-at_install")
class TestReconcileInvoices(TestAccountReconciliationCommon):
    @classmethod
    def default_env_context(cls):
        return {**cls.env.context, "_test_account_reconcile_oca": True}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.reconcile_invoices_auto_reconcile = False
        cls.partner = cls.env["res.partner"].create({"name": "Test partner"})
        cls.other_partner = cls.env["res.partner"].create({"name": "Other partner"})

    def _create_partner_invoice(self, amount=1000, move_type="out_invoice", ref=None):
        invoice = self._create_invoice(
            move_type=move_type,
            invoice_amount=amount,
            currency_id=self.currency_euro_id,
            partner_id=self.partner.id,
        )
        invoice.ref = ref
        invoice.action_post()
        return invoice

    def _create_line(self, payment_ref, partner=None, amount=1000):
        return self.env["account.bank.statement.line"].create(
            {
                "journal_id": self.bank_journal_euro.id,
                "partner_id": partner and partner.id,
                "payment_ref": payment_ref,
                "amount": amount,
                "date": time.strftime("%Y-07-15"),
            }
        )

    def _get_proposal(self, line):
        """Return the invoices proposed, checking that nothing is reconciled."""
        self.assertFalse(line.is_reconciled)
        line_ids = []
        for data in line.reconcile_data_info["data"]:
            line_ids += data.get("counterpart_line_ids") or []
        move_lines = self.env["account.move.line"].browse(line_ids)
        self.assertFalse(any(move_lines.mapped("reconciled")))
        return move_lines.move_id

    def test_text_same_partner(self):
        invoice = self._create_partner_invoice()
        line = self._create_line(f"Transfer {invoice.name} thanks", self.partner)
        self.assertEqual(self._get_proposal(line), invoice)
        line.reconcile_bank_line()
        self.assertTrue(line.is_reconciled)
        self.assertEqual(invoice.amount_residual, 0)

    def test_text_no_partner(self):
        invoice = self._create_partner_invoice()
        line = self._create_line(f"Transfer {invoice.name} thanks")
        self.assertEqual(self._get_proposal(line), invoice)

    def test_text_other_partner(self):
        invoice = self._create_partner_invoice()
        line = self._create_line(f"Transfer {invoice.name}", self.other_partner)
        self.assertFalse(self._get_proposal(line))

    def test_text_vendor_bill(self):
        bill = self._create_partner_invoice(move_type="in_invoice", ref="F-778801")
        line = self._create_line("Payment F-778801 bill", self.partner, -1000)
        self.assertEqual(self._get_proposal(line), bill)

    def test_text_year_and_date(self):
        """A year or a date is not enough to match an entry."""
        self._create_partner_invoice(ref="Services December 2026")
        for text in ("2026", "Payment 2026", "Deposit (2026)"):
            for partner in (self.partner, None):
                line = self._create_line(text, partner)
                self.assertFalse(self._get_proposal(line), text)
        self._create_partner_invoice(ref="27/12/2026")
        for text in ("27/12/2026", "Deposit 27-12-2026", "Deposit 27.12.2026"):
            line = self._create_line(text, amount=10)
            self.assertFalse(self._get_proposal(line), text)

    def test_text_shared_digits(self):
        """Without partner, the digits need the same open amount."""
        invoice = self._create_partner_invoice(ref="Phone 55551234")
        line = self._create_line("Transfer 5555-1234", amount=10)
        self.assertFalse(self._get_proposal(line))
        line = self._create_line("Transfer 5555-1234")
        self.assertEqual(self._get_proposal(line), invoice)
        line = self._create_line("Transfer 5555-1234", self.partner, 10)
        self.assertEqual(self._get_proposal(line), invoice)

    def test_text_partial_no_partner(self):
        invoice = self._create_partner_invoice()
        line = self._create_line(f"Transfer {invoice.name}, thanks", amount=400)
        self.assertEqual(self._get_proposal(line), invoice)
        line.reconcile_bank_line()
        self.assertEqual(invoice.amount_residual, 600)

    def test_text_other_entry_named(self):
        """The entry named in the text is already paid, and another one of other
        partner has the same digits."""
        invoice = self._create_partner_invoice()
        other_invoice = self._create_invoice(
            invoice_amount=1000,
            currency_id=self.currency_euro_id,
            partner_id=self.other_partner.id,
        )
        other_invoice.name = f"OTHER{invoice.name[invoice.name.index('/') :]}"
        other_invoice.action_post()
        line = self._create_line(f"Transfer {invoice.name}")
        self.assertEqual(self._get_proposal(line), invoice)
        line.reconcile_bank_line()
        line = self._create_line(f"Transfer {invoice.name}")
        self.assertFalse(self._get_proposal(line))

    def test_two_lines_same_invoice(self):
        invoice = self._create_partner_invoice()
        lines = self.env["account.bank.statement.line"]
        for _i in range(2):
            lines += self._create_line(f"Transfer {invoice.name}", self.partner)
            self.assertEqual(self._get_proposal(lines[-1]), invoice)
        lines[0].reconcile_bank_line()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            lines[1].reconcile_bank_line()
        lines[1].invalidate_recordset()
        lines[1].clean_reconcile()
        self.assertFalse(self._get_proposal(lines[1]))

    def test_no_criterion(self):
        self.company.reconcile_invoices_match_text = False
        self.company.reconcile_invoices_unique_matching = False
        invoice = self._create_partner_invoice()
        line = self._create_line(f"Transfer {invoice.name}", self.partner)
        self.assertFalse(self._get_proposal(line))

    def test_several_companies(self):
        invoice = self._create_partner_invoice()
        company_2 = self.setup_other_company()["company"]
        journal_2 = self.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", company_2.id)], limit=1
        )
        lines = self.env["account.bank.statement.line"].create(
            [
                {
                    "journal_id": journal.id,
                    "payment_ref": f"Transfer {invoice.name}",
                    "amount": 1000,
                    "date": time.strftime("%Y-07-15"),
                }
                for journal in (self.bank_journal_euro, journal_2)
            ]
        )
        self.assertEqual(lines.company_id, self.company + company_2)
        self.assertEqual(self._get_proposal(lines[0]), invoice)
        self.assertFalse(self._get_proposal(lines[1]))

    def test_amount_disabled(self):
        self._create_partner_invoice()
        line = self._create_line("Deposit", self.partner)
        self.assertFalse(self._get_proposal(line))

    def test_amount_single(self):
        self.company.reconcile_invoices_match_amount = True
        invoice = self._create_partner_invoice()
        self._create_partner_invoice(amount=2000)
        line = self._create_line("Deposit", self.partner)
        self.assertEqual(self._get_proposal(line), invoice)
        line.reconcile_bank_line()
        self.assertEqual(invoice.amount_residual, 0)

    def test_amount_vendor_bill(self):
        self.company.reconcile_invoices_match_amount = True
        bill = self._create_partner_invoice(move_type="in_invoice")
        line = self._create_line("Payment", self.partner, -1000)
        self.assertEqual(self._get_proposal(line), bill)

    def test_amount_several(self):
        self.company.reconcile_invoices_match_amount = True
        self.company.reconcile_invoices_unique_matching = False
        self._create_partner_invoice()
        invoice = self._create_partner_invoice()
        line = self._create_line("Deposit", self.partner)
        self.assertFalse(self._get_proposal(line))
        # The text has priority and tells them apart
        line = self._create_line(f"Transfer {invoice.name}", self.partner)
        self.assertEqual(self._get_proposal(line), invoice)

    def test_amount_other_entry_named(self):
        """The amount is not enough when the text names other entries."""
        self.company.reconcile_invoices_match_amount = True
        invoices = self._create_partner_invoice(500) + self._create_partner_invoice(500)
        self._create_partner_invoice()
        line = self._create_line(" ".join(invoices.mapped("name")), self.partner)
        self.assertFalse(self._get_proposal(line))

    def test_amount_not_matching(self):
        self.company.reconcile_invoices_match_amount = True
        self._create_partner_invoice(amount=2000)
        line = self._create_line("Deposit", self.partner)
        self.assertFalse(self._get_proposal(line))

    def test_amount_other_or_no_partner(self):
        self.company.reconcile_invoices_match_amount = True
        invoice = self._create_partner_invoice()
        for partner in (self.other_partner, None):
            line = self._create_line("Deposit", partner)
            self.assertFalse(self._get_proposal(line))
        line = self._create_line(f"Transfer {invoice.name}", self.other_partner)
        self.assertFalse(self._get_proposal(line))
