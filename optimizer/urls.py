from django.urls import path

from . import views


app_name = 'optimizer'

urlpatterns = [
    path('', views.home, name='home'),
    path('runs/<int:run_id>/apply/', views.apply_result, name='apply'),
    path('runs/<int:run_id>/report/', views.run_report, name='report'),
    path('applications/<int:application_id>/undo/', views.undo_result, name='undo'),
    path('export/<int:run_id>/', views.export_csv, name='export_csv'),
]
