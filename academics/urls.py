from django.urls import path

from . import data_views, views


app_name = 'academics'

urlpatterns = [
    path('', views.home, name='home'),
    path('terms/', data_views.term_list, name='terms'),
    path('terms/new/', data_views.term_form, name='term_create'),
    path('terms/<int:term_id>/edit/', data_views.term_form, name='term_edit'),
    path('terms/<int:term_id>/delete/', data_views.term_delete, name='term_delete'),
    path('courses/', data_views.course_list, name='courses'),
    path('courses/new/', data_views.course_form, name='course_create'),
    path('courses/<int:course_id>/edit/', data_views.course_form, name='course_edit'),
    path('courses/<int:course_id>/delete/', data_views.course_delete, name='course_delete'),
    path('sections/', data_views.section_list, name='sections'),
    path('sections/new/', data_views.section_form, name='section_create'),
    path('sections/<int:section_id>/edit/', data_views.section_form, name='section_edit'),
    path('sections/<int:section_id>/delete/', data_views.section_delete, name='section_delete'),
    path('students/', data_views.student_list, name='students'),
    path('students/new/', data_views.student_form, name='student_create'),
    path('students/<int:student_id>/', data_views.student_detail, name='student_detail'),
    path('students/<int:student_id>/edit/', data_views.student_form, name='student_edit'),
    path('students/<int:student_id>/delete/', data_views.student_delete, name='student_delete'),
    path('requests/', data_views.request_list, name='requests'),
    path('requests/new/', data_views.request_create, name='request_create'),
    path('requests/<int:request_id>/delete/', data_views.request_delete, name='request_delete'),
    path('import/', data_views.import_data, name='import'),
    path('import/template/<slug:kind>.csv', data_views.import_template, name='import_template'),
]
