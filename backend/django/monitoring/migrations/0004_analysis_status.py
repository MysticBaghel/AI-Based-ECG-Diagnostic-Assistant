# Generated manually to store the five-model analysis statuses.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("monitoring", "0003_session_recorded_duration_seconds"),
    ]

    operations = [
        migrations.AlterField(
            model_name="sessionanalysis",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pending"),
                    ("completed", "Completed"),
                    ("partial", "Partially completed"),
                    ("insufficient_quality", "Insufficient signal quality"),
                    ("unusable", "Unusable signal"),
                    ("failed", "Failed"),
                    ("unavailable", "Analysis unavailable"),
                ],
                default="pending",
                max_length=20,
            ),
        ),
    ]
