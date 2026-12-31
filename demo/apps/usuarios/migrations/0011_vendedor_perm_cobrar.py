from django.db import migrations, models


def copiar_a_cobrar(apps, schema_editor):
    """Conserva el permiso previo: quien podía facturar, podía cobrar."""
    Vendedor = apps.get_model('usuarios', 'Vendedor')
    Vendedor.objects.filter(perm_facturar=True).update(perm_cobrar=True)
    Vendedor.objects.filter(perm_facturar=False).update(perm_cobrar=False)


class Migration(migrations.Migration):

    dependencies = [
        ('usuarios', '0010_vendedor_perm_credito_alter_vendedor_cedula'),
    ]

    operations = [
        migrations.AddField(
            model_name='vendedor',
            name='perm_cobrar',
            field=models.BooleanField(
                default=True,
                help_text='Cobrar ventas: registrar pagos totales o parciales de los pedidos.',
                verbose_name='Cobrar',
            ),
        ),
        migrations.AlterField(
            model_name='vendedor',
            name='perm_facturar',
            field=models.BooleanField(
                default=True,
                help_text='Abrir pedidos y agregar productos a las mesas.',
                verbose_name='Facturar',
            ),
        ),
        migrations.RunPython(copiar_a_cobrar, migrations.RunPython.noop),
    ]
