"""Ders yılı yaşam döngüsü — oluşturma + tek-aktif kuralı (F1-T6).

Tek-aktif kuralı iki katmanlıdır: burada "önce eskisini kapat" sırası, DB'de
`uq_schoolyear_single_active` koşullu kısıtı (yarış/hata sigortası).
"""

from __future__ import annotations

from datetime import date

from django.db import transaction
from django.utils import timezone

from apps.okul.models import SchoolYear, Student, StudentClassRecord


@transaction.atomic
def create_school_year(
    *, name: str, start_date: date, end_date: date, activate: bool = False
) -> SchoolYear:
    """Yeni ders yılı açar; `activate=True` ise tek-aktif kuralıyla aktifleştirir."""
    year: SchoolYear = SchoolYear.objects.create(
        name=name.strip(), start_date=start_date, end_date=end_date
    )
    if activate:
        activate_school_year(year)
    return year


def record_student_classes(year: SchoolYear) -> None:
    """Öğrencilerin bugünkü sınıfını `year` için saklar; VAR OLAN kayıt ezilmez.

    Sınıflar henüz yeni yıla göre değişmemişken çağrılmalıdır. İlk kayıt kazanır: eski yıla
    dönüp yeniden ileri geçilirse yükseltilmiş sınıflar geçmiş yılın üstüne yazılmasın.
    """
    StudentClassRecord.objects.bulk_create(
        [
            StudentClassRecord(
                student_id=pk, school_year=year, class_level=level, class_section=section
            )
            for pk, level, section in Student.objects.exclude(class_level=None)
            .exclude(class_section="")
            .values_list("pk", "class_level", "class_section")
        ],
        ignore_conflicts=True,
    )


@transaction.atomic
def activate_school_year(year: SchoolYear) -> SchoolYear:
    """Verilen yılı aktifleştirir; diğer aktif yıllar ÖNCE kapatılır (kısıt sırası).

    Daha YENİ bir yıla geçiliyorsa biten yılın sınıfları saklanır (`record_student_classes`).
    """
    outgoing = SchoolYear.objects.filter(is_active=True).exclude(pk=year.pk).first()
    if outgoing is not None and outgoing.start_date < year.start_date:
        record_student_classes(outgoing)
    SchoolYear.objects.filter(is_active=True).exclude(pk=year.pk).update(
        is_active=False, updated_at=timezone.now()
    )
    if not year.is_active:
        year.is_active = True
        year.save(update_fields=["is_active", "updated_at"])
    return year
