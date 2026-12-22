from itertools import pairwise
from math import ceil

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import clean_context


class KernLogbookEntry(models.AbstractModel):
    """ What belongs to the logbook of a driver, a vehicle and a day. """
    _name = 'kern.logbook.entry'
    _description = 'Logbook Entry'

    date = fields.Date(required=True, default=fields.Date.context_today, index=True)
    vehicle_id = fields.Many2one(
        'kern.logbook.vehicle', 'Vehicle', required=True, index=True, ondelete='restrict',
        default=lambda self: self.env['kern.logbook.vehicle']._get_default())
    user_id = fields.Many2one(
        'res.users', 'Driver', required=True, index=True, default=lambda self: self.env.user,
        domain=[('share', '=', False)])
    logbook_id = fields.Many2one('kern.logbook', 'Logbook', readonly=True, index=True, ondelete='restrict', copy=False)
    company_id = fields.Many2one(related='vehicle_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    is_locked = fields.Boolean(compute='_compute_is_locked')

    @api.depends('logbook_id.state')
    def _compute_is_locked(self):
        for entry in self:
            entry.is_locked = entry.logbook_id.state == 'closed'

    @api.constrains('vehicle_id', 'user_id')
    def _check_driver(self):
        for entry in self:
            vehicle = entry.vehicle_id.sudo()
            if entry.user_id not in vehicle.user_id | vehicle.driver_ids:
                raise ValidationError(self.env._(
                    "%(driver)s is not a driver of %(vehicle)s. Add them to its drivers first.",
                    driver=entry.user_id.name, vehicle=vehicle.name))

    def _fits(self, logbook):
        self.ensure_one()
        return (self.user_id == logbook.user_id and self.vehicle_id == logbook.vehicle_id
                and logbook.date_from <= self.date <= logbook.date_to)

    def _assign_logbook(self):
        for entry in self:
            logbook = self.env['kern.logbook']._get_or_create(entry.user_id, entry.vehicle_id, entry.date)
            if entry.logbook_id != logbook:
                entry.logbook_id._check_open()
                logbook._check_open()
                super(KernLogbookEntry, entry).write({'logbook_id': logbook.id})

    @api.model_create_multi
    def create(self, vals_list):
        entries = super().create([{key: value for key, value in vals.items() if key != 'logbook_id'}
                                  for vals in vals_list])
        entries._assign_logbook()
        return entries

    def write(self, vals):
        vals = {key: value for key, value in vals.items() if key != 'logbook_id'}
        if not vals:
            return True
        if self._changes_record(vals):
            self.logbook_id._check_open()
        result = super().write(vals)
        if set(vals) & {'date', 'vehicle_id', 'user_id'}:
            self._assign_logbook()
        return result

    def _changes_record(self, vals):
        """ :return: whether writing `vals` changes the record itself, not only the messages about it """
        return any(name in self._fields and not name.startswith(('message_', 'activity_')) for name in vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_closed(self):
        self.logbook_id._check_open()


class KernLogbookTrip(models.Model):
    _name = 'kern.logbook.trip'
    _description = 'Trip'
    _inherit = ['kern.logbook.entry', 'mail.thread']
    _order = 'date desc, odometer_start desc, id desc'

    name = fields.Char(compute='_compute_name', store=True)
    state = fields.Selection(
        [('driving', 'Driving'), ('done', 'Done')], default='done', required=True, tracking=True, copy=False)
    trip_type = fields.Selection(
        [('business', 'Business'), ('private', 'Private')], required=True, default='business', tracking=True,
        help="Travel between your home and your usual workplace is private. Private trips do not have to be logged.")
    route_id = fields.Many2one('kern.logbook.route', 'Saved Route', ondelete='set null')
    origin = fields.Char('From', compute='_compute_from_route', store=True, readonly=False, precompute=True,
                         tracking=True)
    destination = fields.Char('To', compute='_compute_from_route', store=True, readonly=False, precompute=True,
                              tracking=True)
    partner_id = fields.Many2one('res.partner', 'Customer', index='btree_not_null')
    reason = fields.Char(tracking=True, help='Why you went, for example "Sales meeting with Thandi".')
    round_trip = fields.Boolean('There and Back', help="The kilometres cover the drive there and back.")
    odometer_start = fields.Float('Odometer at Start', digits=(16, 1), aggregator=None, tracking=True, copy=False)
    odometer_end = fields.Float('Odometer at End', digits=(16, 1), aggregator=None, tracking=True, copy=False)
    vehicle_odometer = fields.Float(related='vehicle_id.odometer', string='Last Odometer')
    distance = fields.Float('Kilometres', digits=(16, 1), compute='_compute_distance', store=True, readonly=False,
                            precompute=True, tracking=True)
    note = fields.Text('Notes')
    issue = fields.Char('To Check', compute='_compute_issue', search='_search_issue')

    _distance_positive = models.Constraint(
        'CHECK(distance >= 0 AND odometer_start >= 0 AND odometer_end >= 0)',
        'Kilometres and odometer readings cannot be negative.')

    # ------------------------------------------------------------------
    # Compute
    # ------------------------------------------------------------------

    @api.depends('origin', 'destination')
    def _compute_name(self):
        for trip in self:
            trip.name = ' → '.join(place for place in (trip.origin, trip.destination) if place) or self.env._('Trip')

    @api.depends('route_id')
    def _compute_from_route(self):
        for trip in self:
            route = trip.route_id
            trip.origin = route.origin or trip.origin
            trip.destination = route.destination or trip.destination

    @api.onchange('route_id')
    def _onchange_route_id(self):
        if self.route_id:
            self.trip_type = self.route_id.trip_type
            self.partner_id = self.route_id.partner_id or self.partner_id
            self.reason = self.route_id.reason or self.reason

    @api.depends('odometer_start', 'odometer_end', 'route_id', 'round_trip')
    def _compute_distance(self):
        for trip in self:
            if trip.odometer_start and trip.odometer_end:
                trip.distance = max(trip.odometer_end - trip.odometer_start, 0.0)
            elif trip.route_id.distance and trip.state == 'done':
                trip.distance = trip.route_id.distance * (2 if trip.round_trip else 1)
            else:
                trip.distance = trip.distance

    @api.depends('date', 'state', 'trip_type', 'origin', 'destination', 'reason', 'distance', 'odometer_start',
                 'odometer_end', 'vehicle_id.trip_ids.date', 'vehicle_id.trip_ids.odometer_start',
                 'vehicle_id.trip_ids.odometer_end')
    def _compute_issue(self):
        today = fields.Date.context_today(self)
        clashes = self._get_odometer_clashes()
        for trip in self:
            issues = []
            if trip.state == 'driving':
                if trip.date and trip.date < today:
                    issues.append(self.env._("not finished"))
            else:
                if not trip.distance:
                    issues.append(self.env._("no kilometres"))
                if trip.trip_type == 'business':
                    if not trip.origin or not trip.destination:
                        issues.append(self.env._("from or to is missing"))
                    if not (trip.reason or '').strip():
                        issues.append(self.env._("no reason"))
            if trip.date and trip.date > today:
                issues.append(self.env._("dated in the future"))
            if trip._origin.id in clashes:
                issues.append(self.env._("the odometer does not follow the other trips"))
            trip.issue = ', '.join(issues) or False

    def _get_odometer_clashes(self):
        """ :return: ids of the trips that start before the previous one ended, on the odometer or the calendar """
        clashes = set()
        if not self.vehicle_id.ids:
            return clashes
        # the trips of the other drivers of a shared vehicle count too
        read = self.sudo().search([
            ('vehicle_id', 'in', self.vehicle_id.ids), ('odometer_start', '>', 0), ('odometer_end', '>', 0)])
        for trips in read.grouped('vehicle_id').values():
            for previous, trip in pairwise(trips.sorted(lambda trip: (trip.odometer_start, trip.odometer_end))):
                if trip.odometer_start < previous.odometer_end - 0.05 or trip.date < previous.date:
                    clashes |= {previous.id, trip.id}
        return clashes

    def _search_issue(self, operator, value):
        if operator not in ('in', 'not in') or set(value) - {False}:
            return NotImplemented
        found = self.search([]).filtered('issue').ids
        return [('id', 'not in' if operator == 'in' else 'in', found)]

    # ------------------------------------------------------------------
    # Constraints and ORM
    # ------------------------------------------------------------------

    @api.constrains('odometer_start', 'odometer_end')
    def _check_odometer(self):
        for trip in self:
            if trip.odometer_end and trip.odometer_end < trip.odometer_start:
                raise ValidationError(self.env._("The odometer at the end is lower than at the start."))

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        route = self.env['kern.logbook.route'].browse(values.get('route_id') or self.env.context.get('default_route_id'))
        if route:
            values.update({
                name: value for name, value in {
                    'trip_type': route.trip_type, 'partner_id': route.partner_id.id, 'reason': route.reason,
                }.items() if name in fields_list and value})
        if values.get('state') == 'driving' and values.get('vehicle_id') and 'odometer_start' in fields_list:
            vehicle = self.env['kern.logbook.vehicle'].browse(values['vehicle_id'])
            values.setdefault('odometer_start', vehicle.odometer)
        return values

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_finish(self):
        for trip in self:
            if not trip.odometer_end and not trip.distance:
                raise UserError(self.env._("Enter the odometer at the end, or the kilometres."))
        self.write({'state': 'done'})

    def _new_trip_action(self, values):
        return {
            'name': self.env._('New Trip'),
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'view_mode': 'form',
            'context': {f'default_{name}': value for name, value in values.items()},
        }

    def _get_repeat_values(self):
        self.ensure_one()
        return {
            'vehicle_id': self.vehicle_id.id,
            'trip_type': self.trip_type,
            'origin': self.origin,
            'destination': self.destination,
            'partner_id': self.partner_id.id,
            'reason': self.reason,
            'round_trip': self.round_trip,
            'distance': self.distance,
        }

    def action_log_again(self):
        """ The same trip, today """
        return self._new_trip_action(self._get_repeat_values())

    def action_log_return(self):
        """ The way back, on the same day """
        return self._new_trip_action({
            **self._get_repeat_values(), 'origin': self.destination, 'destination': self.origin,
            'date': fields.Date.to_string(self.date), 'odometer_start': self.odometer_end})

    def action_save_route(self):
        self.ensure_one()
        if not self.origin or not self.destination:
            raise UserError(self.env._("Fill in where the trip starts and ends first."))
        routes = self.env['kern.logbook.route'].with_context(clean_context(self.env.context))
        self.route_id = routes.create({
            'name': f'{self.origin} → {self.destination}',
            'user_id': self.user_id.id,
            'origin': self.origin,
            'destination': self.destination,
            'distance': self.distance / 2 if self.round_trip else self.distance,
            'trip_type': self.trip_type,
            'partner_id': self.partner_id.id,
            'reason': self.reason,
        })

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def _get_row(self):
        """ :return: the trip as a line of the log """
        self.ensure_one()
        reason = self.reason or ''
        if self.partner_id and self.partner_id.name and self.partner_id.name.lower() not in reason.lower():
            reason = f'{self.partner_id.name}: {reason}' if reason else self.partner_id.name
        destination = self.destination or ''
        if self.round_trip and destination:
            destination = self.env._("%s and back", destination)
        return {
            'id': self.id, 'date': self.date, 'start': self.odometer_start, 'end': self.odometer_end,
            'km': self.distance, 'from': self.origin or '', 'to': destination, 'reason': reason,
            'fuel': 0.0, 'repair': 0.0,
        }

    @api.model
    def _split_pages(self, rows):
        """ Share the lines of a log out over landscape A4 pages, by the height they need at most.

        :return: a list with the rows of each page, at least one page
        """
        def height(row):
            lines = max(ceil(len(row['from']) / 28), ceil(len(row['to']) / 30), ceil(len(row['reason']) / 36), 1)
            return 9 + 13 * lines

        pages, room = [[]], 470  # the first page starts with the details of the logbook
        for row in rows:
            if height(row) > room and pages[-1]:
                pages.append([])
                room = 610
            pages[-1].append(row)
            room -= height(row)
        if room < 90 and len(pages[-1]) > 1:  # the total and the signature
            pages.append([pages[-1].pop()])
        return pages

    def _get_log_groups(self):
        """ :return: the business trips printed on their own, e.g. for a claim: [(driver, vehicle, rows)] """
        trips = self.filtered(lambda trip: trip.trip_type == 'business' and trip.state == 'done')
        return [
            (driver, vehicle, [trip._get_row() for trip in group.sorted(lambda t: (t.date, t.odometer_start, t.id))])
            for (driver, vehicle), group in trips.grouped(lambda trip: (trip.user_id, trip.vehicle_id)).items()]
