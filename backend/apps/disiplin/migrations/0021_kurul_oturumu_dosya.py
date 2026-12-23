"""Kurul işleyişi Aşama 2 (kullanıcı kararı, 23.12.2026): bir kurul oturumunda birden çok dosya.

Dosya toplantısı kaydı karar defterindeki kurul oturumuna bağlanır; karar esası ve karşı görüş
dosya başına tutulur (md. 196/2). Yalnız ŞEMA: eski kayıtlarda bağ BOŞ kalır, toplantı
eşleştirilmez / üretilmez. Şifreli alan okunmaz ve yazılmaz (kilitli kipte güvenli).
Geri alma: üç alan ve kısıt silinir; dosya toplantıları ve oturumlar kalır, aralarındaki bağ
kaybolur.
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('disiplin', '0020_kurul_asamasi_otomatik'),
    ]

    operations = [
        migrations.AddField(
            model_name='disciplinemeeting',
            name='council_meeting',
            field=models.ForeignKey(blank=True, help_text='Dosyanın görüşüldüğü kurul toplantısı (karar defteri). Boş = eski kayıt.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='case_meetings', to='disiplin.councilmeeting', verbose_name='kurul oturumu'),
        ),
        migrations.AddField(
            model_name='disciplinemeeting',
            name='decision_basis',
            field=models.CharField(choices=[('UNANIMITY', 'Oy birliği'), ('MAJORITY', 'Oy çoğunluğu')], default='UNANIMITY', max_length=10, verbose_name='karar esası'),
        ),
        migrations.AddField(
            model_name='disciplinemeeting',
            name='dissent_note',
            field=models.TextField(blank=True, default='', help_text='Karara katılmayan üyenin adı ve gerekçesi (md. 196/2).', verbose_name='karşı görüş'),
        ),
        migrations.AddConstraint(
            model_name='disciplinemeeting',
            constraint=models.UniqueConstraint(condition=models.Q(('council_meeting__isnull', False), ('deleted_at__isnull', True)), fields=('council_meeting', 'case'), name='uq_disc_meeting_session_case_alive'),
        ),
    ]
