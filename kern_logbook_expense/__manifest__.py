{
    'name': 'KernLogbook - Expense Claims',
    'version': '20.0.1.0.1',
    'category': 'Human Resources/Fleet',
    'summary': 'Claim the business kilometres of your logbook as an expense',
    'author': 'Kernwave',
    'website': 'https://kernwave.com',
    'license': 'LGPL-3',
    'depends': ['kern_logbook', 'hr_expense'],
    'data': [
        'views/kern_logbook_trip_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'images': ['static/description/banner.png'],
    'auto_install': True,
}
