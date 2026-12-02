"""
The DMT checkboxes on the admin Permission page now control what a retailer
can do in DMT. Before this they had no effect, so every retailer could use DMT.

To keep existing data/access unchanged, every existing retailer gets the DMT
permissions ticked here. Admins can untick them afterwards.
"""
from django.contrib.auth.management import create_permissions
from django.db import migrations

RETAILER_DMT_PERMS = [
    "add_dmtsenderprofile",
    "view_dmtsenderprofile",
    "add_dmtrecipient",
    "view_dmtrecipient",
    "add_dmttransaction",
    "view_dmttransaction",
]


def forwards(apps, schema_editor):
    # Permission rows are normally created after migrate; make sure they exist
    dmt_config = apps.get_app_config("dmt")
    dmt_config.models_module = True
    create_permissions(dmt_config, apps=apps, verbosity=0)
    dmt_config.models_module = None

    Permission = apps.get_model("auth", "Permission")
    User = apps.get_model("users", "User")

    perms = list(Permission.objects.filter(
        content_type__app_label="dmt", codename__in=RETAILER_DMT_PERMS
    ))
    Through = User.user_permissions.through
    retailer_ids = list(User.objects.filter(role="retailer").values_list("id", flat=True))
    existing = set(
        Through.objects.filter(user_id__in=retailer_ids, permission__in=perms)
        .values_list("user_id", "permission_id")
    )
    Through.objects.bulk_create([
        Through(user_id=uid, permission_id=p.id)
        for uid in retailer_ids for p in perms
        if (uid, p.id) not in existing
    ])


class Migration(migrations.Migration):

    dependencies = [
        ("dmt", "0008_delete_dmtamountrange_and_more"),
        ("users", "0020_user_eko_biometric_kyc_alter_rolepermission_role_and_more"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
