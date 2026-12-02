"""
AttendSync URL Configuration
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('sys-admin/', admin.site.urls),
    path('auth/', include('accounts.urls')),
    path('academic/', include('academic.urls')),
    path('attendance/', include('attendance.urls')),
    path('benefits/', include('benefits.urls')),
    path('events/', include('events.urls')),
    path('medical/', include('medical.urls')),
    path('integrity/', include('integrity.urls')),
    path('reports/', include('reports.urls')),
    path('notifications/', include('notifications.urls')),
    path('', include('core.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

handler403 = 'core.views.custom_403_view'
handler404 = 'core.views.custom_404_view'
handler500 = 'core.views.custom_500_view'
