from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('pokedex', '0009_sharedteam_user_set_null'),
    ]

    operations = [
        migrations.AddField(
            model_name='userprofile',
            name='avatar_large',
            field=models.TextField(blank=True, default=''),
        ),
    ]
