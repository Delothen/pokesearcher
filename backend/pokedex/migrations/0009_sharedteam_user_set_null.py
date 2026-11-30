import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('pokedex', '0008_userprofile_last_searches'),
    ]

    operations = [
        migrations.AlterField(
            model_name='sharedteam',
            name='user',
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='shared_teams',
                to=settings.AUTH_USER_MODEL),
        ),
    ]
