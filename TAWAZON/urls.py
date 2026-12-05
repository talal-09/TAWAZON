"""
URL configuration for TAWAZON project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

urlpatterns = [
    # Send admin sign-in through the site login, which limits failed attempts.
    path('admin/login/', RedirectView.as_view(pattern_name='core:login', query_string=True)),
    path('admin/', admin.site.urls),
    path('', include('core.urls')),
    path('academics/', include('academics.urls')),
    path('optimizer/', include('optimizer.urls')),
]

handler403 = 'core.views.permission_denied'
handler404 = 'core.views.page_not_found'
