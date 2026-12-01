from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("pokedex", "0010_userprofile_avatar_large"),
    ]

    operations = [
        migrations.CreateModel(
            name="JsonDoc",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=128, unique=True)),
                ("data", models.JSONField()),
                ("updated", models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.CreateModel(
            name="PokeApiCache",
            fields=[
                ("key", models.CharField(max_length=32, primary_key=True,
                                         serialize=False)),
                ("data", models.JSONField()),
            ],
        ),
    ]
