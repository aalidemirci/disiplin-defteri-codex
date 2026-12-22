"""Toplu sınıf yükseltmenin tekrarını engelleyen iz (yalnız şema; düz alan)."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("okul", "0006_student_status_graduated"),
    ]

    operations = [
        migrations.AddField(
            model_name="schoolyear",
            name="students_promoted_on",
            field=models.DateField(
                blank=True,
                editable=False,
                null=True,
                verbose_name="toplu sınıf yükseltme tarihi",
            ),
        ),
    ]
