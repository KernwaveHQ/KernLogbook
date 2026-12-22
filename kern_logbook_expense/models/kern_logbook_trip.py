from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import clean_context, format_date


class KernLogbookTrip(models.Model):
    _inherit = 'kern.logbook.trip'

    expense_id = fields.Many2one('hr.expense', 'Expense Claim', readonly=True, copy=False, index='btree_not_null',
                                 ondelete='set null', groups='base.group_user')

    def _changes_record(self, vals):
        # a trip can be claimed after its logbook was closed
        return super()._changes_record({name: value for name, value in vals.items() if name != 'expense_id'})

    def write(self, vals):
        if set(vals) & {'date', 'vehicle_id', 'user_id', 'trip_type', 'distance', 'odometer_start', 'odometer_end'}:
            self._check_not_claimed()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_claimed(self):
        self._check_not_claimed()

    def _check_not_claimed(self):
        if self.sudo().expense_id:
            raise UserError(self.env._("This trip is in an expense claim. Delete the claim first."))

    def action_create_expense(self):
        """ Claim the selected business trips: one expense for each driver and vehicle. """
        trips = self.filtered(
            lambda trip: trip.trip_type == 'business' and trip.state == 'done' and not trip.sudo().expense_id)
        if not trips:
            raise UserError(self.env._("There is nothing to claim: choose finished business trips not claimed yet."))
        incomplete = trips.filtered('issue')
        if incomplete:
            raise UserError(self.env._("Sort this trip out first: %(trip)s, %(issue)s.",
                                       trip=incomplete[0].name, issue=incomplete[0].issue))
        expenses = self.env['hr.expense'].with_context(clean_context(self.env.context))
        for (driver, vehicle), claimed in trips.grouped(lambda trip: (trip.user_id, trip.vehicle_id)).items():
            company = vehicle.company_id
            employee = driver.sudo().with_company(company).employee_id
            if not employee:
                raise UserError(self.env._("%s has no employee record to claim for.", driver.name))
            product = company.sudo()._get_kern_logbook_expense_product()
            if not product or not product.with_company(company).standard_price:
                raise UserError(self.env._(
                    "Choose the expense category for kilometres in the logbook settings, and set its cost per kilometre."))
            claimed = claimed.sorted(lambda trip: (trip.date, trip.odometer_start, trip.id))
            first, last = (format_date(self.env, day) for day in (claimed[0].date, claimed[-1].date))
            expense = expenses.with_company(company).create({
                'name': self.env._("Business kilometres %(vehicle)s, %(period)s", vehicle=vehicle.name,
                                   period=first if first == last else f'{first} - {last}'),
                'employee_id': employee.id,
                'product_id': product.id,
                'quantity': sum(claimed.mapped('distance')),
                'date': claimed[-1].date,
                'description': '\n'.join(
                    f'{format_date(self.env, trip.date)}: {trip.name}, {trip.distance:g} km, {trip.reason}'
                    for trip in claimed),
            })
            claimed.write({'expense_id': expense.id})
            expenses |= expense
        action = {
            'name': self.env._('Expense Claim'),
            'type': 'ir.actions.act_window',
            'res_model': 'hr.expense',
            'view_mode': 'list,form',
            'domain': [('id', 'in', expenses.ids)],
        }
        if len(expenses) == 1:
            action.update(view_mode='form', res_id=expenses.id)
        return action
