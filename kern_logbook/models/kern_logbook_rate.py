from odoo import api, fields, models
from odoo.exceptions import ValidationError


class KernLogbookRate(models.Model):
    """ The published travel rates of one tax year. """
    _name = 'kern.logbook.rate'
    _description = 'Travel Rates'
    _order = 'date_from desc, id desc'

    name = fields.Char(required=True)
    date_from = fields.Date('From', required=True)
    date_to = fields.Date('To', required=True)
    currency_id = fields.Many2one('res.currency', required=True, default=lambda self: self.env.company.currency_id)
    km_rate = fields.Float(
        'Rate per km', digits=(16, 4), required=True,
        help="The most an employer may pay per business kilometre without tax being due.")
    source = fields.Char(help="Where the rates were published, so that anyone can check them.")
    line_ids = fields.One2many('kern.logbook.rate.line', 'rate_id', 'Cost Table', copy=True)

    @api.constrains('date_from', 'date_to', 'currency_id')
    def _check_dates(self):
        for rate in self:
            if rate.date_from > rate.date_to:
                raise ValidationError(self.env._("The rates must start before they end."))
            if self.search_count([
                ('id', '!=', rate.id), ('currency_id', '=', rate.currency_id.id),
                ('date_from', '<=', rate.date_to), ('date_to', '>=', rate.date_from),
            ], limit=1):
                raise ValidationError(self.env._("There are already rates for part of this period."))

    @api.model
    def _get_for(self, day, currency):
        """ :return: the rates in force on `day` in `currency`, if any """
        return self.search([
            ('date_from', '<=', day), ('date_to', '>=', day), ('currency_id', '=', currency.id)], limit=1)

    def _get_line(self, vehicle_value):
        """ :return: the row of the cost table for a vehicle of this value """
        self.ensure_one()
        lines = self.line_ids.sorted(lambda line: (not line.value_to, line.value_to))
        return next((line for line in lines if not line.value_to or vehicle_value <= line.value_to), lines.browse())


class KernLogbookRateLine(models.Model):
    _name = 'kern.logbook.rate.line'
    _description = 'Travel Rate by Vehicle Value'
    _order = 'rate_id, sequence, id'

    rate_id = fields.Many2one('kern.logbook.rate', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    currency_id = fields.Many2one(related='rate_id.currency_id')
    value_to = fields.Monetary('Vehicle Value Up To', help="Leave at 0 for the last row, which has no upper limit.")
    fixed_cost = fields.Monetary('Fixed Cost per Year')
    fuel_cents = fields.Float('Fuel (cents/km)', digits=(16, 1))
    maintenance_cents = fields.Float('Maintenance (cents/km)', digits=(16, 1))
