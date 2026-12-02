from django.apps import AppConfig


class AepsCommissionConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'aeps_commission'


class AepsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'aeps'

    def ready(self):
        import aeps.signals