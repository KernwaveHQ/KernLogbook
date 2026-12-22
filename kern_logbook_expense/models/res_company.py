from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    kern_logbook_expense_product_id = fields.Many2one(
        'product.product', 'Kilometre Expense Category', check_company=True, domain=[('can_be_expensed', '=', True)],
        help="The expense category used to claim kilometres. Its cost is the amount paid per kilometre.")

    def _get_kern_logbook_expense_product(self):
        self.ensure_one()
        return self.kern_logbook_expense_product_id or self.env.ref(
            'hr_expense.expense_product_mileage', raise_if_not_found=False)
