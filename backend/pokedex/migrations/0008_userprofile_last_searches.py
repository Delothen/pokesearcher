from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('pokedex', '0007_userprofile_last_search'),
    ]

    operations = [
        migrations.AddField(
            model_name='userprofile',
            name='last_searches',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
