from openpyxl import load_workbook
from django.core.management.base import BaseCommand
from aeps.models import AEPSBank


class Command(BaseCommand):
    help = "Import banks from Excel"

    def add_arguments(self, parser):
        parser.add_argument("file", type=str)

    def handle(self, *args, **options):
        workbook = load_workbook(options["file"])
        sheet = workbook.active

        count = 0

        # First row = Header
        for row in sheet.iter_rows(min_row=2, values_only=True):

            bank_id = row[0]
            bank_name = row[1]
            bank_code = row[2]

            if not bank_id:
                continue

            AEPSBank.objects.update_or_create(
                bank_id=bank_id,
                defaults={
                    "bank_name": bank_name,
                    "bank_code": bank_code,
                },
            )

            count += 1

        self.stdout.write(
            self.style.SUCCESS(f"{count} banks imported successfully.")
        )