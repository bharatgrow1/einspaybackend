"""
Import AEPS commission slabs + settlement charges from Eko's commercials sheet (tab "AePS").

    python manage.py import_aeps_eko_sheet "/path/Eko_ EPS Commercials (4).xlsx"
    python manage.py import_aeps_eko_sheet sheet.xlsx --plan "Platinum Plan" --step 100

Sheet (tab "AePS"):
    Transaction Bracket | Commission
    101-3,000           | 0.004      -> 0.4% of amount
    3,001-10,000        | 13         -> flat Rs 13
    Mini Statment Commission | 0.75  -> flat Rs 0.75 per mini statement
    AePS Fund Settlement | Charge(18% GST)
    101-25,000          | Rs 5+GST
    25,001-2,00,000     | Rs 10+GST

AEPSCommissionSlab.max_commission_percentage is a FIXED Rs pool per slab (see model),
so a % bracket is split into --step wide slabs (default Rs 100). Each slab's pool is
the % of the slab's LOWER bound, so we never pay out more than Eko gives us.

Role split of the pool (editable later on the admin AEPS Commission page):
    retailer 70 / dealer 10 / master 10 / admin 5 / superadmin = remaining 5
Existing slabs keep their admin-edited split unless --reset-split is passed.
"""
import re
from decimal import Decimal, ROUND_DOWN

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from openpyxl import load_workbook

from commission.models import CommissionPlan
from aeps_commission.models import AEPSCommissionSlab, AEPSSettlementCharge

SHEET = "AePS"
CASH_WITHDRAWAL, MINI_STATEMENT = 2, 4
DEFAULT_SPLIT = dict(retailer_commission=70, dealer_commission=10, master_commission=10, admin_commission=5)


def num(text):
    """'3,001' -> Decimal('3001'); '2,00,000' -> Decimal('200000')"""
    return Decimal(re.sub(r"[^\d.]", "", str(text)))


def bracket(text):
    lo, hi = str(text).split("-", 1)
    return num(lo), num(hi)


def paise(value):
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_DOWN)


class Command(BaseCommand):
    help = "Import AEPS commission slabs and settlement charges from Eko commercials sheet"

    def add_arguments(self, parser):
        parser.add_argument("file", type=str)
        parser.add_argument("--plan", action="append",
                            help="Commission plan name (repeatable). Default: all active plans")
        parser.add_argument("--step", type=int, default=100,
                            help="Slab width (Rs) used to split percentage brackets. Default 100")
        parser.add_argument("--reset-split", action="store_true",
                            help="Overwrite role % split on existing slabs too")

    def parse_sheet(self, path):
        try:
            ws = load_workbook(path, data_only=True)[SHEET]
        except KeyError:
            raise CommandError(f'Sheet "{SHEET}" not found in {path}')

        commission, settlement, mini = [], [], None
        section = "commission"
        for label, value, *_ in ws.iter_rows(values_only=True):
            if label is None:
                continue
            text = str(label).strip().lower()
            if "settlement" in text:
                section = "settlement"
                continue
            if "mini" in text:
                mini = Decimal(str(value))
                continue
            if "-" not in str(label) or value is None:
                continue
            lo, hi = bracket(label)
            if section == "commission":
                commission.append((lo, hi, Decimal(str(value))))
            else:
                m = re.search(r"([\d.]+)", str(value))
                settlement.append((lo, hi, Decimal(m.group(1))))
        if not commission:
            raise CommandError("No commission brackets found in AePS tab")
        return commission, mini, settlement

    def build_withdrawal_slabs(self, brackets, step):
        """Value < 1 => percentage of amount (split into steps); else flat Rs."""
        slabs = []
        for lo, hi, value in brackets:
            if value < 1:
                start = lo
                while start <= hi:
                    # end on the next round step: 101-200, 201-300, ...
                    end = min((start // step + 1) * step, hi)
                    slabs.append((start, end, paise(start * value)))
                    start = end + 1
            else:
                slabs.append((lo, hi, paise(value)))
        return slabs

    def upsert_slab(self, plan, service_type, lo, hi, pool, reset_split):
        obj = AEPSCommissionSlab.objects.filter(
            commission_plan=plan, service_type=service_type, min_amount=lo, max_amount=hi).first()
        if obj is None:
            AEPSCommissionSlab.objects.create(
                commission_plan=plan, service_type=service_type, min_amount=lo, max_amount=hi,
                max_commission_percentage=pool, is_active=True, **DEFAULT_SPLIT)
            return "created"
        obj.max_commission_percentage = pool
        obj.is_active = True
        if reset_split:
            for k, v in DEFAULT_SPLIT.items():
                setattr(obj, k, v)
        obj.save()
        return "updated"

    @transaction.atomic
    def handle(self, *args, **opts):
        brackets, mini, settlement = self.parse_sheet(opts["file"])
        slabs = self.build_withdrawal_slabs(brackets, opts["step"])

        plans = CommissionPlan.objects.filter(is_active=True)
        if opts["plan"]:
            plans = CommissionPlan.objects.filter(name__in=opts["plan"])
            missing = set(opts["plan"]) - set(plans.values_list("name", flat=True))
            if missing:
                raise CommandError(f"Plan(s) not found: {', '.join(sorted(missing))}")
        if not plans.exists():
            raise CommandError("No commission plans found")

        wanted_cw = {(lo, hi) for lo, hi, _ in slabs}
        for plan in plans:
            stats = {"created": 0, "updated": 0}
            for lo, hi, pool in slabs:
                stats[self.upsert_slab(plan, CASH_WITHDRAWAL, lo, hi, pool, opts["reset_split"])] += 1
            # Older cash-withdrawal slabs that don't match the sheet would overlap; switch them off
            off = 0
            for old in AEPSCommissionSlab.objects.filter(commission_plan=plan, service_type=CASH_WITHDRAWAL, is_active=True):
                if (old.min_amount, old.max_amount) not in wanted_cw:
                    old.is_active = False
                    old.save(update_fields=["is_active", "updated_at"])
                    off += 1
            if mini is not None:
                # mini statement amount is 0
                stats[self.upsert_slab(plan, MINI_STATEMENT, Decimal("0"), Decimal("0"), paise(mini), opts["reset_split"])] += 1

            for lo, hi, fee in settlement:
                AEPSSettlementCharge.objects.update_or_create(
                    commission_plan=plan, min_amount=lo, max_amount=hi,
                    defaults={"charge_amount": fee, "gst_percentage": Decimal("18"), "is_active": True})

            self.stdout.write(self.style.SUCCESS(
                f"{plan.name} (id {plan.id}): {stats['created']} slabs created, {stats['updated']} updated, "
                f"{off} old withdrawal slabs deactivated, {len(settlement)} settlement charge rows"))

        self.stdout.write(self.style.SUCCESS(
            f"Cash withdrawal: {len(slabs)} slabs (₹{slabs[0][0]}-₹{slabs[-1][1]}); "
            f"mini statement ₹{mini}; settlement charges: "
            + ", ".join(f"₹{lo}-₹{hi}: ₹{fee}+18% GST" for lo, hi, fee in settlement)))
