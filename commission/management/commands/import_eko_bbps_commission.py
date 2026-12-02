from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from decimal import Decimal, ROUND_DOWN
import re

import openpyxl

from bbps.models import Operator
from services.models import ServiceSubCategory
from commission.models import OperatorCommission, CommissionPlan
from users.models import User


# Excel "Category" -> Operator.operator_type (first one is the primary type)
CATEGORY_TYPES = {
    'landline': ['landline', 'postpaid', 'broadband'],
    'postpaid': ['postpaid', 'landline'],
    'prepaid': ['prepaid', 'dth'],
    'electricity': ['electricity'],
    'insurance': ['insurance'],
    'gas': ['gas'],
    'water': ['water', 'municipal_tax', 'municipal_services', 'tax'],
    'broadband': ['broadband', 'cable'],
    'broadband postpaid': ['broadband'],
    'cable': ['cable', 'dth', 'broadband'],
    'municipal corporation': ['municipal_tax', 'tax', 'municipal_services', 'water', 'society'],
    'emi payments': ['loan'],
    'lpg booking': ['lpg', 'gas'],
    'fastag': ['fastag'],
    'credit card payments': ['credit'],
    'education': ['education'],
    'metro': [],
}

# Operator.operator_type -> ServiceSubCategory.name (PeOne names; ported from kwikinstape)
# Recharge / DTH operators go under the Recharge and DTH/Cable categories,
# bill-payment operators under "Bill Payment" - same grouping the admin
# Add Commission page shows.
TYPE_SUBCATEGORY = {
    'prepaid': 'Mobile Prepaid',
    'postpaid': 'Mobile Postpaid',
    'dth': 'DTH Recharge',
    'cable': 'Cable TV',
    'electricity': 'Electricity Bill',
    'broadband': 'Broadband Bill',
    'gas': 'Gas Bill',
    'lpg': 'LPG Cylinder Payment',
    'water': 'Water Bill',
    'landline': 'Landline Bill',
    'tax': 'Municipal Tax Payment',
    'credit': 'Credit Card Bill Payment',
    'society': 'Housing Society Maintenance',
    'ott': 'OTT Subscription Payment',
    'subscription_2': 'Subscription2 Payment',
    'education': 'Education Fee Payment',
    'municipal_tax': 'Municipal Tax Payment',
    'municipal_services': 'Municipal Service Payment',
    'clubs': 'Clubs and Associations Payment',
    'hospital': 'Hospital Bill Payment',
    'insurance': 'Insurance Premium Payment',
    'loan': 'Loan EMI Payment',
    'fastag': 'Fastag bbps',
}

# Excel rows that are one rate for a whole category (not a single biller).
# They apply to every operator of that type that has no row of its own.
CATEGORY_WIDE = {
    ('education', 'Fee Payment'): 'education',
    ('credit card payments', 'Credit card bill payment'): 'credit',
}

# Excel name differs from the name stored in bbps.Operator.
# (category, excel name) -> EKO operator_id(s)
ALIASES = {
    ('electricity', 'Reliance Energy_Mumbai'): ['242'],
    ('postpaid', 'BSNL Cellone'): ['89'],
    ('electricity', 'MSEB Mumbai'): ['62'],
    ('electricity', 'Tata Power Delhi Distribution Ltd'): ['24'],
    ('landline', 'Tata TeleServices_CDMA'): ['252'],
    ('insurance', 'Birla Sun Life Insurance'): ['303'],
    ('electricity', 'Madhya Gujarat Vij Company'): ['107'],
    ('electricity', 'Dakshin Gujarat Vij Company'): ['101'],
    ('electricity', 'Paschim Gujarat Vij Company'): ['109'],
    ('electricity', 'Uttar Gujarat Vij Company'): ['115'],
    ('electricity', 'BEST'): ['53'],
    ('electricity', 'Chhattisgarh Electricity Board'): ['61'],
    ('electricity', 'Jaipur Vidyut Vitran Nigam Ltd'): ['125'],
    ('electricity', 'Jodhpur Vidyut Vitran Nigam Ltd'): ['145'],
    ('electricity', 'Bangalore Electricity Supply'): ['56'],
    ('electricity', 'MP Paschim Vidyut Vitaran - INDO'): ['59'],
    ('electricity', 'Jamshedpur Utilities & Services'): ['69'],
    ('water', 'Bangalore Water Supply'): ['161'],
    ('insurance', 'Bharti Axa Life Insurance'): ['343'],
    ('electricity', 'Daman and Diu Electricity Department'): ['142'],
    ('electricity', 'Calcutta Electricity Supply Co. Ltd.'): ['60'],
    ('electricity', 'Meghalaya Power Distribution Cor. Ltd'): ['5164'],
    ('broadband', 'ACT BroadBand'): ['159'],
    ('landline', 'BSNL Landline - Individual'): ['64'],
    ('electricity', 'Ajmer Vidyut Vitran Nigam Ltd'): ['126'],
    ('broadband', 'Hathway'): ['147'],
    ('broadband', 'SpectraNet Broadband'): ['182'],
    ('cable', 'Hathway Digital TV'): ['272'],
    ('postpaid', 'Reliance Jio Postpaid'): ['172'],
    ('postpaid', 'Vodafone Postpaid'): ['615'],
    ('broadband', 'Nextra'): ['180'],
    ('gas', 'Siti Energy'): ['113'],
    ('electricity', 'Assam Power Distribution Company Ltd'): ['96'],
    ('electricity', 'Assam Power Distribution Company Ltd (NON-RAPDR)'): ['160'],
    ('emi payments', 'Bajaj Finance Ltd (Overdue Payments)'): ['340'],
    ('electricity', 'Uttar Pradesh Power Corp. Ltd. (UPPCL) - URBAN'): ['131'],
    ('electricity', 'South Bihar Power Distribution Company Ltd.'): ['82'],
    ('electricity', 'North Bihar Power Distribution Company Ltd.'): ['81'],
    ('gas', 'Haryana City Gas'): ['124'],
    ('gas', 'Sabarmati Gas Limited (SGL)'): ['132'],
    ('electricity', 'WESCO Utility'): ['143'],
    ('electricity', 'Gulbarga Electricity Supply Company Limited'): ['148'],
    ('electricity', 'Uttar Haryana Bijli Vitran Nigam (UHBVN)'): ['150'],
    ('electricity', 'Dakshin Haryana Bijli Vitran Nigam (DHBVN)'): ['153'],
    ('electricity', 'Punjab State Power Corporation Ltd (PSPCL)'): ['546'],
    ('gas', 'Unique Central Piped Gases Pvt Ltd (UCPGPL)'): ['189'],
    ('electricity', 'Jharkhand Bijli Vitran Nigam Limited (JBVNL)'): ['171'],
    ('electricity', 'Chamundeshwari Electricity Supply Corp Ltd (CESCOM)'): ['155'],
    ('electricity', 'Hubli Electricity Supply Company Ltd (HESCOM)'): ['156'],
    ('electricity', 'West Bengal State Electricity Distribution Co. Ltd (WBSEDCL)'): ['204'],
    ('electricity', 'Himachal Pradesh Electricity'): ['166'],
    ('electricity', 'M.P. Poorv Kshetra Vidyut Vitaran – RURAL'): ['175'],
    ('electricity', 'Mangalore Electricity Supply Co. Ltd (MESCOM)'): ['244'],
    ('electricity', 'Kannan Devan Hills Plantations Company Private Limited'): ['465'],
    ('electricity', 'Central Power Distribution Corporation Ltd. of Andhra Pradesh (APCPDCL)'): ['3018'],
    ('water', 'New Delhi Municipal Council (NDMC) - WaterWater'): ['179'],
    ('water', 'Bhopal Municipal Corporation'): ['162'],
    ('water', 'Gwalior Municipal Corporation'): ['165'],
    ('water', 'Jabalpur Municipal Corporation'): ['459'],
    ('water', 'Surat Municipal Corporation'): ['183'],
    ('water', 'Mysuru Citi Corporation'): ['496'],
    ('water', 'Delhi Development Authority - Water'): ['361'],
    ('water', 'Kalyan Dombivali Municipal Corporation - Water'): ['462'],
    ('water', 'Nagar Nigam Aligarh- Water'): ['522'],
    ('water', 'Shivamogga City Corporation - Water Tax'): ['566'],
    ('broadband', 'FusionNet Broadband'): ['222'],
    ('broadband', 'ASIANET Broadband (ASIANET)'): ['201', '219'],
    ('broadband', 'Alliance Broadband'): ['308'],
    ('lpg booking', 'Hindustan Petroleum Corporation Ltd (HPCL)'): ['270'],
    ('lpg booking', 'Bharat Petroleum Corporation Limited (BPCL)'): ['275'],
    ('lpg booking', 'Indian Oil Corporation Limited'): ['438'],
    ('fastag', 'Indian Highways Management Company Ltd – Indusind FASTag'): ['268'],
    ('fastag', 'Bank Of Baroda'): ['337'],
    ('fastag', 'ICICI Bank'): ['596'],
    ('fastag', 'Axis Bank'): ['326'],
    ('fastag', 'Kotak Mahindra Bank'): ['472'],
    ('fastag', 'Federal Bank - FASTag'): ['590'],
    ('fastag', 'Transaction Analyst FASTag'): ['600'],
    ('insurance', 'Religare Health Insurance Co Ltd.'): ['554'],
    ('insurance', 'Reliance General Insurance Company Limited'): ['550'],
    ('emi payments', 'Faircent'): ['384'],
    ('emi payments', 'i2iFunding'): ['428'],
    ('emi payments', 'ICICI Bank Ltd - Loans'): ['430'],
    ('emi payments', 'Mahindra Rural Housing Finance'): ['488'],
    ('emi payments', 'Bussan Auto Finance India Pvt Ltd'): ['345'],
    ('emi payments', 'Muthoot Money - Gold Loan'): ['515'],
    ('municipal corporation', 'Madhya Pradesh Urban (e-Nagarpalika ) - Property'): ['484'],
    ('municipal corporation', 'Prayagraj Nagar Nigam - Property'): ['544'],
    ('prepaid', 'JIO Mobile'): ['90'],
    ('prepaid', 'AIRTEL Mobile'): ['1'],
    ('prepaid', 'VI Mobile'): ['400'],
    ('prepaid', 'BSNL Special Mobile'): ['5'],
    ('prepaid', 'BSNL Recharge Mobile'): ['5'],
    ('prepaid', 'Airtel DTH DTH'): ['21'],
    ('prepaid', 'Dish TV DTH'): ['16'],
    ('prepaid', 'Tata Play DTH'): ['20'],
    ('prepaid', 'Videocon D2H DTH'): ['95'],
}

COMPANY_SUFFIXES = {'ltd', 'limited', 'pvt', 'private', 'co', 'company'}


def compact(name):
    return re.sub(r'[^a-z0-9]', '', name.lower().replace('&', 'and'))


def core_tokens(name):
    words = re.sub(r'[^a-z0-9]+', ' ', name.lower().replace('&', ' and ')).split()
    return tuple(w for w in words if w not in COMPANY_SUFFIXES)


class Command(BaseCommand):
    help = (
        "Import BBPS operator commission from the EKO commercials Excel "
        "('BBPS Instant' sheet). Admin gets 100% of the commission value; "
        "master/dealer/retailer start at 0% and admin distributes from the panel."
    )

    def add_arguments(self, parser):
        parser.add_argument('xlsx_file', type=str)
        parser.add_argument('--sheet', default='BBPS Instant')
        parser.add_argument('--plan', help="plan_type of the commission plan (default: all active plans)")
        parser.add_argument('--dry-run', action='store_true', help="Show what would change, save nothing")
        parser.add_argument(
            '--keep-split', action='store_true',
            help="Do not reset admin/master/dealer/retailer % on rows that already exist"
        )

    def handle(self, *args, **options):
        superadmin = User.objects.filter(role='superadmin', is_active=True).first()
        if not superadmin:
            raise CommandError("Superadmin not found")

        if options['plan']:
            plans = list(CommissionPlan.objects.filter(plan_type=options['plan'].lower().strip()))
        else:
            plans = list(CommissionPlan.objects.filter(is_active=True).order_by('id'))
        if not plans:
            raise CommandError("Commission plan not found")

        subcategories = {s.name: s for s in ServiceSubCategory.objects.all()}

        workbook = openpyxl.load_workbook(options['xlsx_file'], data_only=True)
        if options['sheet'] not in workbook.sheetnames:
            raise CommandError(f"Sheet '{options['sheet']}' not found. Sheets: {workbook.sheetnames}")
        rows = self.read_rows(workbook[options['sheet']])

        operators = list(Operator.objects.all())
        by_id = {o.operator_id: o for o in operators}
        by_compact = {}
        by_tokens = {}
        by_type = {}
        for o in operators:
            by_compact.setdefault(compact(o.operator_name), []).append(o)
            by_tokens.setdefault(core_tokens(o.operator_name), []).append(o)
            by_type.setdefault(o.operator_type, []).append(o)

        assigned = {}      # operator pk -> (row, is_primary_type)
        unmatched = []
        conflicts = []
        category_wide = []

        for row in rows:
            key = (row['category'], row['name'])
            if key in CATEGORY_WIDE:
                category_wide.append((row, CATEGORY_WIDE[key]))
                continue

            types = CATEGORY_TYPES.get(row['category'], [])
            if key in ALIASES:
                matches = [by_id[i] for i in ALIASES[key] if i in by_id]
            else:
                matches = (
                    self.pick_by_type(by_compact.get(compact(row['name']), []), types)
                    or by_compact.get(compact(row['name']), [])
                    or self.pick_by_type(by_tokens.get(core_tokens(row['name']), []), types)
                )

            if not matches:
                unmatched.append(row)
                continue

            for operator in matches:
                primary = bool(types) and operator.operator_type == types[0]
                previous = assigned.get(operator.pk)
                if previous and (previous[0]['type'], previous[0]['value']) != (row['type'], row['value']):
                    conflicts.append((operator, previous[0], row))
                    if previous[1] or not primary:
                        continue
                assigned[operator.pk] = (row, primary)

        for row, operator_type in category_wide:
            for operator in by_type.get(operator_type, []):
                assigned.setdefault(operator.pk, (row, True))

        missing_subcategory = set()
        operators_by_pk = {o.pk: o for o in operators}
        per_plan = []

        with transaction.atomic():
          for plan in plans:
            created = updated = deactivated = 0
            for operator_pk, (row, _) in assigned.items():
                operator = operators_by_pk[operator_pk]
                subcategory = subcategories.get(TYPE_SUBCATEGORY.get(operator.operator_type))
                if not subcategory:
                    missing_subcategory.add(operator.operator_type)
                    continue

                # commission lookup at transaction time is operator + plan,
                # so keep exactly one active row per operator in this plan
                existing = list(
                    OperatorCommission.objects.filter(
                        operator=operator, commission_plan=plan, operator_circle__isnull=True
                    ).order_by('id')
                )
                obj = next((e for e in existing if e.service_subcategory_id == subcategory.id), None)
                if obj is None and existing:
                    obj = existing[0]
                is_new = obj is None
                if is_new:
                    obj = OperatorCommission(
                        operator=operator, commission_plan=plan, operator_circle=None,
                        created_by=superadmin
                    )

                obj.service_subcategory = subcategory
                obj.operator_name = operator.operator_name
                obj.operator_type = operator.operator_type
                obj.commission_type = row['type']
                obj.max_commission_value = row['value']
                obj.commission_value = row['value']
                obj.is_active = True
                if is_new or not options['keep_split']:
                    obj.admin_commission = Decimal('100')
                    obj.master_commission = Decimal('0')
                    obj.dealer_commission = Decimal('0')
                    obj.retailer_commission = Decimal('0')
                obj.save()

                for extra in existing:
                    if extra.pk != obj.pk and extra.is_active:
                        extra.is_active = False
                        extra.save(update_fields=['is_active', 'updated_at'])
                        deactivated += 1

                if is_new:
                    created += 1
                else:
                    updated += 1

            per_plan.append((plan, created, updated, deactivated))

          if options['dry_run']:
              transaction.set_rollback(True)

        if conflicts:
            self.stdout.write(self.style.WARNING("\nOperators listed twice in Excel with different rates:"))
            for operator, first, second in conflicts:
                kept = assigned[operator.pk][0]
                self.stdout.write(self.style.WARNING(
                    f"- {operator.operator_name} ({operator.operator_id}): "
                    f"{first['category']} {first['value']} / {second['category']} {second['value']}"
                    f" -> kept {kept['category']} {kept['value']}"
                ))

        if unmatched:
            self.stdout.write(self.style.WARNING("\nSkipped Excel rows (operator not found in DB):"))
            for row in unmatched:
                self.stdout.write(self.style.WARNING(
                    f"- {row['name']} | {row['category']} | {row['type']} {row['value']}"
                ))

        if missing_subcategory:
            self.stdout.write(self.style.ERROR(
                f"\nNo service subcategory for operator types: {sorted(missing_subcategory)}"
            ))

        for plan, created, updated, deactivated in per_plan:
            self.stdout.write(self.style.SUCCESS(
                f"{'DRY RUN - nothing saved. ' if options['dry_run'] else ''}"
                f"Plan: {plan.name} (id {plan.id}) | Created: {created} | Updated: {updated} | "
                f"Duplicate rows deactivated: {deactivated}"
            ))
        self.stdout.write(self.style.SUCCESS(
            f"Excel rows: {len(rows)} | operators matched: {len(assigned)} | Excel rows skipped: {len(unmatched)}"
        ))

    def read_rows(self, sheet):
        rows = []
        header = None
        for values in sheet.iter_rows(values_only=True):
            cells = [str(v).strip() if isinstance(v, str) else v for v in values]
            if header is None:
                if 'Operator Name' in cells:
                    header = cells
                    name_col = header.index('Operator Name')
                    category_col = header.index('Category')
                    type_col = header.index('Commission Type')
                    # first commission column = base rate (same column the
                    # CSV importer uses as "B2B Commission BELOW 5K")
                    value_col = next(
                        i for i, h in enumerate(header)
                        if isinstance(h, str) and h.startswith('Commission (')
                    )
                continue

            name = cells[name_col]
            if not name or cells[value_col] is None:
                continue

            commission_type = str(cells[type_col]).lower()
            value = Decimal(str(cells[value_col]))
            if commission_type == 'percentage':
                # Excel stores 2.56% as 0.0256
                value = value * 100
            elif commission_type != 'fixed':
                raise CommandError(f"Unknown commission type '{cells[type_col]}' for {name}")

            rows.append({
                'name': name,
                'category': str(cells[category_col]).lower(),
                'type': commission_type,
                # PeOne stores 2 decimals; round DOWN so we never pay more than Eko gives
                'value': value.quantize(Decimal('0.01'), rounding=ROUND_DOWN),
            })

        if header is None:
            raise CommandError("Header row with 'Operator Name' not found")
        return rows

    @staticmethod
    def pick_by_type(candidates, types):
        for operator_type in types:
            matches = [o for o in candidates if o.operator_type == operator_type]
            if matches:
                return matches
        return []
