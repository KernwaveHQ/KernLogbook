import io
from collections import defaultdict
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import clean_context, format_date

# the kinds of cost with their own column in the exported log
LOG_COSTS = ('fuel', 'repair')


class KernLogbook(models.Model):
    """ The logbook of one driver, for one vehicle, over one tax year. """
    _name = 'kern.logbook'
    _description = 'Logbook'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_from desc, id desc'
    _check_company_auto = True

    name = fields.Char(compute='_compute_name', store=True)
    user_id = fields.Many2one(
        'res.users', 'Driver', required=True, default=lambda self: self.env.user, index=True, tracking=True,
        domain=[('share', '=', False)])
    vehicle_id = fields.Many2one(
        'kern.logbook.vehicle', 'Vehicle', required=True, index=True, ondelete='restrict', tracking=True,
        check_company=True, default=lambda self: self.env['kern.logbook.vehicle']._get_default())
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date_from = fields.Date(
        'From', required=True, tracking=True,
        default=lambda self: self.env.company._kern_logbook_year(fields.Date.context_today(self))[0])
    date_to = fields.Date(
        'To', compute='_compute_date_to', store=True, readonly=False, required=True, precompute=True, tracking=True,
        help="Change it when you stopped using the vehicle during the year, or for a rental.")
    state = fields.Selection(
        [('open', 'Open'), ('closed', 'Closed')], default='open', required=True, tracking=True, copy=False)

    odometer_open = fields.Float('Opening Odometer', digits=(16, 1), tracking=True, copy=False)
    odometer_close = fields.Float('Closing Odometer', digits=(16, 1), tracking=True, copy=False)
    photo_open = fields.Image('Opening Photo', max_width=1920, max_height=1920, copy=False)
    photo_close = fields.Image('Closing Photo', max_width=1920, max_height=1920, copy=False)

    trip_ids = fields.One2many('kern.logbook.trip', 'logbook_id', 'Trips')
    cost_ids = fields.One2many('kern.logbook.cost', 'logbook_id', 'Costs')
    trip_count = fields.Integer(compute='_compute_km')
    total_km = fields.Float('Total Kilometres', digits=(16, 1), compute='_compute_km')
    business_km = fields.Float('Business Kilometres', digits=(16, 1), compute='_compute_km')
    private_km = fields.Float('Private Kilometres', digits=(16, 1), compute='_compute_km',
                              help="All kilometres driven less the business trips logged.")
    business_share = fields.Float('Business Use', compute='_compute_km')
    issue_count = fields.Integer('To Check', compute='_compute_issues')
    issue_text = fields.Text('What to Check', compute='_compute_issues')

    rate_id = fields.Many2one('kern.logbook.rate', 'Rates', compute='_compute_amounts')
    cost_total = fields.Monetary('Running Costs', compute='_compute_amounts',
                                 help="All costs logged, except tolls and parking.")
    toll_total = fields.Monetary('Tolls and Parking', compute='_compute_amounts')
    reimbursement = fields.Monetary('Value at the Rate per km', compute='_compute_amounts',
                                    help="Business kilometres multiplied by the published rate per kilometre.")
    deemed_amount = fields.Monetary('Using the Cost Table', compute='_compute_amounts')
    actual_amount = fields.Monetary('Using Actual Costs', compute='_compute_amounts')
    allowance = fields.Monetary('Travel Allowance Received', tracking=True,
                                help="The travel allowance on your payslips for this period. Without one there is "
                                     "nothing to deduct from.")
    deduction = fields.Monetary('Estimated Deduction', compute='_compute_amounts',
                                help="The higher of the two methods, up to the allowance received. An estimate only.")

    _odometer_positive = models.Constraint(
        'CHECK(odometer_open >= 0 AND odometer_close >= 0)', 'An odometer reading cannot be negative.')

    # ------------------------------------------------------------------
    # Compute
    # ------------------------------------------------------------------

    @api.depends('vehicle_id.name', 'date_from', 'date_to')
    def _compute_name(self):
        for logbook in self:
            if logbook.date_from and logbook.date_to:
                years = (str(logbook.date_from.year) if logbook.date_from.year == logbook.date_to.year
                         else f'{logbook.date_from.year}/{logbook.date_to.year % 100:02d}')
                logbook.name = f'{logbook.vehicle_id.name or ""} {years}'.strip()
            else:
                logbook.name = logbook.vehicle_id.name

    @api.depends('date_from', 'company_id')
    def _compute_date_to(self):
        for logbook in self:
            if logbook.date_from:
                logbook.date_to = (logbook.company_id or self.env.company)._kern_logbook_year(logbook.date_from)[1]

    @api.depends('odometer_open', 'odometer_close', 'trip_ids.distance', 'trip_ids.trip_type', 'trip_ids.state')
    def _compute_km(self):
        business = {
            logbook.id: distance for logbook, distance in self.env['kern.logbook.trip']._read_group(
                [('logbook_id', 'in', self.ids), ('trip_type', '=', 'business'), ('state', '=', 'done')],
                ['logbook_id'], ['distance:sum'])}
        counts = {logbook.id: count for logbook, count in self.env['kern.logbook.trip']._read_group(
            [('logbook_id', 'in', self.ids)], ['logbook_id'], ['__count'])}
        for logbook in self:
            logbook.trip_count = counts.get(logbook._origin.id, 0)
            logbook.business_km = business.get(logbook._origin.id, 0.0)
            has_total = logbook.odometer_close and logbook.odometer_close >= logbook.odometer_open
            logbook.total_km = logbook.odometer_close - logbook.odometer_open if has_total else 0.0
            logbook.private_km = max(logbook.total_km - logbook.business_km, 0.0)
            logbook.business_share = min(logbook.business_km / logbook.total_km, 1.0) if logbook.total_km else 0.0

    @api.depends('odometer_open', 'odometer_close', 'trip_ids.issue', 'trip_ids.odometer_start',
                 'trip_ids.odometer_end', 'business_km', 'total_km')
    def _compute_issues(self):
        for logbook in self:
            messages = logbook._get_issues()
            logbook.issue_count = len(messages)
            logbook.issue_text = '\n'.join(messages)

    def _get_issues(self):
        """ :return: what would raise questions if the logbook were audited, as a list of sentences """
        self.ensure_one()
        messages = []
        if self.odometer_close and self.odometer_close < self.odometer_open:
            messages.append(self.env._("The closing odometer is lower than the opening one."))
        elif self.odometer_close and self.business_km > self.total_km + 0.05:
            messages.append(self.env._("The business trips add up to more than the vehicle drove."))
        read = self.trip_ids.filtered(lambda trip: trip.odometer_start and trip.odometer_end)
        if self.odometer_open and any(trip.odometer_start < self.odometer_open - 0.05 for trip in read):
            messages.append(self.env._("A trip starts below the opening odometer."))
        if self.odometer_close and any(trip.odometer_end > self.odometer_close + 0.05 for trip in read):
            messages.append(self.env._("A trip ends above the closing odometer."))
        for trip in self.trip_ids.filtered('issue').sorted(lambda trip: (trip.date, trip.id)):
            messages.append(f'{format_date(self.env, trip.date)}: {trip.issue}')
        return messages

    @api.depends('total_km', 'business_km', 'allowance', 'date_from', 'date_to', 'cost_ids.amount', 'cost_ids.kind',
                 'vehicle_id.purchase_value', 'vehicle_id.pays_fuel', 'vehicle_id.pays_maintenance', 'currency_id')
    def _compute_amounts(self):
        for logbook in self:
            rate = self.env['kern.logbook.rate']
            if logbook.date_from:
                rate = rate._get_for(logbook.date_from, logbook.currency_id)
            tolls = sum(logbook.cost_ids.filtered(lambda cost: cost.kind == 'toll').mapped('amount'))
            logbook.rate_id = rate
            logbook.toll_total = tolls
            logbook.cost_total = sum(logbook.cost_ids.mapped('amount')) - tolls
            logbook.reimbursement = logbook.business_km * rate.km_rate
            logbook.actual_amount = logbook.cost_total * logbook.business_share
            logbook.deemed_amount = logbook._get_deemed_amount(rate)
            logbook.deduction = min(max(logbook.deemed_amount, logbook.actual_amount), logbook.allowance)

    def _get_deemed_amount(self, rate):
        """ The cost table: the fixed cost, for the days the vehicle was used, spread over all kilometres, plus the
        fuel and maintenance the driver paid, for each business kilometre. """
        self.ensure_one()
        vehicle = self.vehicle_id
        line = rate._get_line(vehicle.purchase_value) if rate and vehicle.purchase_value else False
        if not line or not self.total_km:
            return 0.0
        year_start, year_end = self.company_id._kern_logbook_year(self.date_from)
        days = (min(self.date_to, year_end) - self.date_from).days + 1
        fixed = line.fixed_cost * days / ((year_end - year_start).days + 1)
        per_km = fixed / self.total_km
        if vehicle.pays_fuel:
            per_km += line.fuel_cents / 100
        if vehicle.pays_maintenance:
            per_km += line.maintenance_cents / 100
        return per_km * min(self.business_km, self.total_km)

    # ------------------------------------------------------------------
    # Constraints and ORM
    # ------------------------------------------------------------------

    @api.constrains('date_from', 'date_to', 'user_id', 'vehicle_id')
    def _check_period(self):
        for logbook in self:
            if logbook.date_from > logbook.date_to:
                raise ValidationError(self.env._("The logbook must start before it ends."))
            if logbook.date_to >= logbook.date_from + relativedelta(years=1):
                raise ValidationError(self.env._("A logbook covers one year at most."))
            if self.search_count(Domain('id', '!=', logbook.id) & logbook._get_overlap_domain(), limit=1):
                raise ValidationError(self.env._(
                    "This driver already has a logbook for this vehicle in part of this period."))

    def _get_overlap_domain(self):
        self.ensure_one()
        return Domain([
            ('user_id', '=', self.user_id.id), ('vehicle_id', '=', self.vehicle_id.id),
            ('date_from', '<=', self.date_to), ('date_to', '>=', self.date_from)])

    @api.model_create_multi
    def create(self, vals_list):
        logbooks = super().create(vals_list)
        for logbook in logbooks.filtered(lambda logbook: not logbook.odometer_open):
            previous = self.search([
                ('user_id', '=', logbook.user_id.id), ('vehicle_id', '=', logbook.vehicle_id.id),
                ('date_to', '=', logbook.date_from - timedelta(days=1))], limit=1)
            if previous.odometer_close:
                logbook.odometer_open = previous.odometer_close
        logbooks._collect_entries()
        return logbooks

    def write(self, vals):
        if set(vals) & {'date_from', 'date_to', 'user_id', 'vehicle_id', 'company_id', 'odometer_open',
                        'odometer_close', 'photo_open', 'photo_close', 'allowance'}:
            self._check_open()
        result = super().write(vals)
        if set(vals) & {'date_from', 'date_to', 'user_id', 'vehicle_id'}:
            self._collect_entries()
        if vals.get('odometer_open'):
            self.activity_feedback(['kern_logbook.mail_activity_type_opening'])
        if vals.get('odometer_close'):
            self.activity_feedback(['kern_logbook.mail_activity_type_closing'])
            self._carry_closing_odometer()
        return result

    def _carry_closing_odometer(self):
        """ The next logbook opens with the reading this one closed with, unless it has its own already. """
        for logbook in self:
            following = self.search([
                ('user_id', '=', logbook.user_id.id), ('vehicle_id', '=', logbook.vehicle_id.id),
                ('date_from', '=', logbook.date_to + timedelta(days=1)), ('odometer_open', '=', 0),
                ('state', '=', 'open')], limit=1)
            if following:
                following.odometer_open = logbook.odometer_close

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used(self):
        for logbook in self:
            if logbook.state == 'closed' or logbook.trip_ids or logbook.cost_ids:
                raise UserError(self.env._(
                    "The logbook %s holds records you may be asked for. Only an empty, open one can be deleted.",
                    logbook.name))

    def _check_open(self):
        closed = self.filtered(lambda logbook: logbook.state == 'closed')
        if closed:
            raise UserError(self.env._("The logbook %s is closed. Reopen it to change it.", closed[0].name))

    def _collect_entries(self):
        """ Put the trips and costs of the period in the logbook, and send those outside it to theirs. """
        for logbook in self:
            for entries in (logbook.trip_ids, logbook.cost_ids):
                entries.filtered(lambda entry: not entry._fits(logbook))._assign_logbook()
            for model in ('kern.logbook.trip', 'kern.logbook.cost'):
                self.env[model].search([
                    ('user_id', '=', logbook.user_id.id), ('vehicle_id', '=', logbook.vehicle_id.id),
                    ('date', '>=', logbook.date_from), ('date', '<=', logbook.date_to),
                    ('logbook_id', '!=', logbook.id)])._assign_logbook()

    @api.model
    def _get_or_create(self, user, vehicle, day):
        """ :return: the logbook of the driver and vehicle for this day, made for the tax year when there is none """
        domain = [('user_id', '=', user.id), ('vehicle_id', '=', vehicle.id)]
        logbook = self.search([*domain, ('date_from', '<=', day), ('date_to', '>=', day)], limit=1)
        if logbook:
            return logbook
        # the defaults in the context are those of the trip
        self = self.with_context(clean_context(self.env.context))  # noqa: PLW0642
        start, end = vehicle.company_id._kern_logbook_year(day)
        # leave room for the logbooks there are already, e.g. of a rental
        before = self.search([*domain, ('date_to', '<', day), ('date_to', '>=', start)], order='date_to desc', limit=1)
        after = self.search([*domain, ('date_from', '>', day), ('date_from', '<=', end)], order='date_from', limit=1)
        return self.create({
            'user_id': user.id,
            'vehicle_id': vehicle.id,
            'company_id': vehicle.company_id.id,
            'date_from': before.date_to + timedelta(days=1) if before else start,
            'date_to': after.date_from - timedelta(days=1) if after else end,
        })

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_close(self):
        for logbook in self:
            if not logbook.odometer_close:
                raise UserError(self.env._("Enter the closing odometer reading first."))
            if logbook.issue_count:
                raise UserError(self.env._("Sort these out first:\n%s", logbook.issue_text))
        self.write({'state': 'closed'})

    def action_reopen(self):
        self.write({'state': 'open'})

    def action_open_trips(self):
        self.ensure_one()
        return {
            **self.env['ir.actions.act_window']._for_xml_id('kern_logbook.kern_logbook_trip_action'),
            'domain': [('logbook_id', '=', self.id)],
            'context': {'default_vehicle_id': self.vehicle_id.id, 'default_user_id': self.user_id.id},
        }

    def action_open_issues(self):
        self.ensure_one()
        return {**self.action_open_trips(),
                'domain': [('id', 'in', self.trip_ids.filtered('issue').ids)]}

    def action_export_xlsx(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': f'/kern_logbook/{self.id}/xlsx', 'target': 'self'}

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def _get_rows(self):
        """ :return: the lines of the log: the business trips, and the days with fuel or repairs, by date """
        self.ensure_one()
        rows = [trip._get_row() for trip in self.trip_ids
                if trip.trip_type == 'business' and trip.state == 'done']
        costs = defaultdict(lambda: dict.fromkeys(LOG_COSTS, 0.0))
        for cost in self.cost_ids.filtered(lambda cost: cost.kind in LOG_COSTS):
            costs[cost.date][cost.kind] += cost.amount
        # a cost goes on the first trip of its day, or on a line of its own
        rows.sort(key=lambda row: (row['date'], row['start'], row['id']))
        for row in rows:
            row.update(costs.pop(row['date'], {}))
        rows += [{'id': 0, 'date': day, 'start': 0.0, 'end': 0.0, 'km': 0.0, 'from': '', 'to': '', 'reason': '',
                  **amounts} for day, amounts in costs.items()]
        return sorted(rows, key=lambda row: row['date'])

    def _get_xlsx(self):
        """ :return: the logbook as the bytes of an Excel file """
        import xlsxwriter  # noqa: PLC0415

        self.ensure_one()
        output = io.BytesIO()
        # texts typed by users must never be read as formulas or links
        workbook = xlsxwriter.Workbook(output, {
            'in_memory': True, 'strings_to_formulas': False, 'strings_to_urls': False})
        title = workbook.add_format({'bold': True, 'font_size': 14})
        bold = workbook.add_format({'bold': True})
        head = workbook.add_format({'bold': True, 'bg_color': '#06070B', 'font_color': '#FFFFFF', 'text_wrap': True,
                                    'valign': 'vcenter', 'border': 1})
        cell = workbook.add_format({'border': 1, 'text_wrap': True, 'valign': 'top'})
        day = workbook.add_format({'border': 1, 'num_format': 'yyyy-mm-dd', 'valign': 'top', 'align': 'left'})
        km = workbook.add_format({'border': 1, 'num_format': '#,##0.0', 'valign': 'top'})
        money = workbook.add_format({'border': 1, 'num_format': '#,##0.00', 'valign': 'top'})
        km_total = workbook.add_format({'border': 1, 'num_format': '#,##0.0', 'bold': True})
        money_total = workbook.add_format({'border': 1, 'num_format': '#,##0.00', 'bold': True})
        share = workbook.add_format({'border': 1, 'num_format': '0.0%'})

        sheet = workbook.add_worksheet(self.env._('Logbook'))
        sheet.set_landscape()
        sheet.set_paper(9)
        sheet.fit_to_pages(1, 0)
        for column, width in enumerate((12, 12, 12, 12, 28, 28, 36, 14, 16)):
            sheet.set_column(column, column, width)
        sheet.write_string(0, 0, self.env._('Travel Logbook'), title)
        details = [
            (self.env._('Driver'), self.user_id.name, cell),
            (self.env._('Vehicle'), self.vehicle_id.display_name, cell),
            (self.env._('Period'), f'{self.date_from} - {self.date_to}', cell),
            (self.env._('Opening kilometres'), self.odometer_open, km),
            (self.env._('Closing kilometres'), self.odometer_close, km),
            (self.env._('Total kilometres'), self.total_km, km),
            (self.env._('Business kilometres'), self.business_km, km),
            (self.env._('Private kilometres'), self.private_km, km),
            (self.env._('Business use'), self.business_share, share),
        ]
        line = 2
        for label, value, style in details:
            sheet.write_string(line, 0, label, bold)
            if isinstance(value, str):
                sheet.write_string(line, 3, value, style)
            else:
                sheet.write_number(line, 3, value, style)
            line += 1
        line += 1
        for column, label in enumerate((
            self.env._('Date'), self.env._('Opening km'), self.env._('Closing km'), self.env._('Business km'),
            self.env._('From'), self.env._('To'), self.env._('Reason'), self.env._('Fuel and oil'),
            self.env._('Repairs and maintenance'),
        )):
            sheet.write_string(line, column, label, head)
        sheet.repeat_rows(line)
        sheet.freeze_panes(line + 1, 0)
        rows = self._get_rows()
        for row in rows:
            line += 1
            sheet.write_datetime(line, 0, fields.Datetime.to_datetime(row['date']), day)
            for column, key in ((1, 'start'), (2, 'end'), (3, 'km')):
                if row[key]:
                    sheet.write_number(line, column, row[key], km)
                else:
                    sheet.write_blank(line, column, None, km)
            for column, key in ((4, 'from'), (5, 'to'), (6, 'reason')):
                sheet.write_string(line, column, row[key], cell)
            for column, key in ((7, 'fuel'), (8, 'repair')):
                if row.get(key):
                    sheet.write_number(line, column, row[key], money)
                else:
                    sheet.write_blank(line, column, None, money)
        line += 1
        sheet.write_string(line, 0, self.env._('Total'), head)
        for column in (1, 2, 4, 5, 6):
            sheet.write_blank(line, column, None, cell)
        sheet.write_number(line, 3, sum(row['km'] for row in rows), km_total)
        for column, key in ((7, 'fuel'), (8, 'repair')):
            sheet.write_number(line, column, sum(row.get(key) or 0.0 for row in rows), money_total)
        workbook.close()
        return output.getvalue()

    # ------------------------------------------------------------------
    # Scheduled
    # ------------------------------------------------------------------

    @api.model
    def _cron_year_reminders(self):
        """ Open the next logbook when a year ends, and ask the drivers for the readings of the first and last day. """
        today = fields.Date.context_today(self)
        ended = self.search([('date_to', '<', today), ('date_to', '>=', today - timedelta(days=7)),
                             ('vehicle_id.active', '=', True), ('vehicle_id.ownership', 'in', ('own', 'company'))])
        for logbook in ended:
            year_end = logbook.company_id._kern_logbook_year(logbook.date_from)[1]
            if logbook.date_to == year_end and logbook.user_id.active:
                self._get_or_create(logbook.user_id, logbook.vehicle_id, today)
        closing = self.search([('state', '=', 'open'), ('odometer_close', '=', 0), ('date_to', '<=', today),
                               ('date_to', '>=', today - timedelta(days=30))])
        closing._remind('kern_logbook.mail_activity_type_closing')
        opening = self.search([('state', '=', 'open'), ('odometer_open', '=', 0), ('date_from', '<=', today),
                               ('date_from', '>=', today - timedelta(days=30))])
        opening._remind('kern_logbook.mail_activity_type_opening')

    def _remind(self, activity_type):
        """ Schedule the activity once """
        activity_type_id = self.env.ref(activity_type).id
        for logbook in self:
            if activity_type_id not in logbook.activity_ids.activity_type_id.ids:
                logbook.activity_schedule(activity_type, user_id=logbook.user_id.id)
