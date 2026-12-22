from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import fields, models

MONTHS = [
    ('1', 'January'), ('2', 'February'), ('3', 'March'), ('4', 'April'), ('5', 'May'), ('6', 'June'),
    ('7', 'July'), ('8', 'August'), ('9', 'September'), ('10', 'October'), ('11', 'November'), ('12', 'December'),
]


class ResCompany(models.Model):
    _inherit = 'res.company'

    kern_logbook_first_month = fields.Selection(
        MONTHS, string='Logbook Year Starts In', required=True, default='3',
        help="First month of the tax year the logbooks follow. For individuals in South Africa this is March.")

    def _kern_logbook_year(self, day):
        """ :return: the first and last day of the logbook year `day` falls in """
        self.ensure_one()
        start = date(day.year, int(self.kern_logbook_first_month or '3'), 1)
        if start > day:
            start -= relativedelta(years=1)
        return start, start + relativedelta(years=1, days=-1)
