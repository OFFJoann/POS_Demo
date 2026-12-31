"""
URLs principales de la versión demo (sin login ni salida a autenticación).
"""
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path

from apps.productos.views import carta_digital
from demo_core import views as demo_views


def healthz(_request):
    return JsonResponse({'status': 'ok'})


urlpatterns = [
    # Rutas de autenticación redirigen siempre a la aplicación (nunca login).
    path('acceder/', demo_views.auth_redirect, name='acceder'),
    path('acceder/2fa/', demo_views.auth_redirect, name='verificar_2fa'),
    path('salir/', demo_views.auth_redirect, name='salir'),
    path('admin/logout/', demo_views.auth_redirect),

    path('healthz/', healthz, name='healthz'),
    path('demo/outbox/', demo_views.outbox_view, name='demo_outbox'),
    path('media/<path:name>', demo_views.serve_media, name='demo_media'),

    path('admin/', admin.site.urls),
    path('carta/', carta_digital, name='carta_digital'),
    path('configuracion/', include('apps.configuracion.urls')),
    path('', include('apps.usuarios.urls')),
    path('productos/', include('apps.productos.urls')),
    path('inventario/', include('apps.inventario.urls')),
    path('mesas/', include('apps.mesas.urls')),
    path('ventas/', include('apps.ventas.urls')),
    path('caja/', include('apps.caja.urls')),
    path('creditos/', include('apps.creditos.urls')),
    path('reportes/', include('apps.reportes.urls')),
    path('licencia/', include('apps.licencias.urls')),
]
