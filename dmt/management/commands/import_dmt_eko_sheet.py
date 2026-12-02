"""
Import DMT charges/commission from Eko's commercials sheet (tab "DMT-BC").

    python manage.py import_dmt_eko_sheet "/path/Eko_ EPS Commercials (4).xlsx"
    python manage.py import_dmt_eko_sheet sheet.xlsx --plan "Platinum Plan"

Sheet columns used (one row per transaction amount, 100..5000):
    E  Transaction Amount
    F  Total customer fee deducted by bank @1%      -> DMTChargeScheme.flat_charge
    G  Customer fee net of GST (A)                  -> EKOChargeConfig.customer_fee_net_gst
    H  Eko pricing (B)                              -> EKOChargeConfig.eko_pricing
    J  Commission after TDS (2%)                    -> eko_commission / commission_after_tds

Slabs follow kwikinstape: 100-1000 is one slab, then 1001-1100, 1101-1200, ...
Role split of the commission (editable later from admin DMT Charges page):
    100-1000 slab: retailer 60 / dealer 10 / master 10 / admin 10 / superadmin 10
    other slabs:   retailer 70 / dealer 10 / master 10 / admin 5  / superadmin 5
Existing slabs of a plan are updated in place, so admin edits to the split are kept
unless --reset-split is passed.
"""
from decimal import Decimal, ROUND_HALF_UP

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from openpyxl import load_workbook

from commission.models import CommissionPlan
from dmt.models import EKOChargeConfig, DMTChargeScheme

SHEET = "DMT-BC"
FIRST_SLAB_TO = Decimal("1000")
SPLIT_FIRST = dict(retailer_percentage=60, dealer_percentage=10, master_percentage=10,
                   admin_percentage=10, superadmin_percentage=10)
SPLIT_REST = dict(retailer_percentage=70, dealer_percentage=10, master_percentage=10,
                  admin_percentage=5, superadmin_percentage=5)


def d2(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class Command(BaseCommand):
    help = "Import DMT slabs (charges + Eko commission) from Eko commercials sheet"

    def add_arguments(self, parser):
        parser.add_argument("file", type=str)
        parser.add_argument("--plan", action="append",
                            help="Commission plan name (repeatable). Default: all active plans")
        parser.add_argument("--reset-split", action="store_true",
                            help="Overwrite role % split on existing slabs too")

    def read_rows(self, path):
        try:
            ws = load_workbook(path, data_only=True)[SHEET]
        except KeyError:
            raise CommandError(f'Sheet "{SHEET}" not found in {path}')
        rows = []
        for r in ws.iter_rows(min_row=2, values_only=True):
            amount = r[4] if len(r) > 4 else None
            if not isinstance(amount, (int, float)):
                continue
            rows.append({
                "amount": d2(amount),
                "fee": d2(r[5]),
                "fee_net_gst": d2(r[6]),
                "eko_pricing": d2(r[7]),
                "commission": d2(r[9]),
            })
        if not rows:
            raise CommandError("No DMT rows found in sheet")
        return sorted(rows, key=lambda x: x["amount"])

    def build_slabs(self, rows):
        """Collapse rows into kwikinstape-style slabs."""
        slabs = []
        first = [r for r in rows if r["amount"] <= FIRST_SLAB_TO]
        if first:
            top = first[-1]
            slabs.append({**top, "from": first[0]["amount"], "to": top["amount"], "split": SPLIT_FIRST})
        prev_to = first[-1]["amount"] if first else None
        for r in rows:
            if r["amount"] <= FIRST_SLAB_TO:
                continue
            start = (prev_to + 1) if prev_to is not None else r["amount"]
            slabs.append({**r, "from": start, "to": r["amount"], "split": SPLIT_REST})
            prev_to = r["amount"]
        return slabs

    @transaction.atomic
    def handle(self, *args, **opts):
        slabs = self.build_slabs(self.read_rows(opts["file"]))

        plans = CommissionPlan.objects.filter(is_active=True)
        if opts["plan"]:
            plans = CommissionPlan.objects.filter(name__in=opts["plan"])
            missing = set(opts["plan"]) - set(plans.values_list("name", flat=True))
            if missing:
                raise CommandError(f"Plan(s) not found: {', '.join(sorted(missing))}")
        if not plans.exists():
            raise CommandError("No commission plans found")

        # Eko reference table: replace fully with the sheet
        EKOChargeConfig.objects.all().delete()
        EKOChargeConfig.objects.bulk_create([
            EKOChargeConfig(
                amount_from=s["from"], amount_to=s["to"],
                customer_fee_net_gst=s["fee_net_gst"], eko_pricing=s["eko_pricing"],
                commission_after_tds=s["commission"],
            ) for s in slabs
        ])

        sheet_ranges = {(s["from"], s["to"]) for s in slabs}
        for plan in plans:
            created = updated = deactivated = 0
            for s in slabs:
                defaults = {
                    "name": f"{plan.name} DMT Slab",
                    "amount_range": f"{s['from']:.0f}-{s['to']:.0f}",
                    "eko_commission": s["commission"],
                    "charge_type": "flat",
                    "flat_charge": s["fee"],
                    "percentage_charge": Decimal("0"),
                    "is_active": True,
                }
                obj = DMTChargeScheme.objects.filter(
                    plan=plan, amount_from=s["from"], amount_to=s["to"]).first()
                if obj is None:
                    DMTChargeScheme.objects.create(
                        plan=plan, amount_from=s["from"], amount_to=s["to"],
                        **defaults, **s["split"])
                    created += 1
                else:
                    for k, v in defaults.items():
                        setattr(obj, k, v)
                    if opts["reset_split"]:
                        for k, v in s["split"].items():
                            setattr(obj, k, v)
                    obj.save()
                    updated += 1
            # Old slabs that overlap the sheet but aren't sheet slabs would shadow them
            for old in DMTChargeScheme.objects.filter(plan=plan, is_active=True):
                if (old.amount_from, old.amount_to) not in sheet_ranges:
                    old.is_active = False
                    old.save(update_fields=["is_active", "updated_at"])
                    deactivated += 1
            self.stdout.write(self.style.SUCCESS(
                f"{plan.name} (id {plan.id}): {created} created, {updated} updated, "
                f"{deactivated} old slabs deactivated"))

        self.stdout.write(self.style.SUCCESS(
            f"{len(slabs)} slabs imported from {SHEET} (₹{slabs[0]['from']:.0f} - ₹{slabs[-1]['to']:.0f})"))
