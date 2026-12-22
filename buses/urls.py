from django.urls import path
from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('search/', views.search, name='search'),
    path('about/', views.about, name='about'),
    path('contact/', views.contact, name='contact'),
    path('set-lang/<str:lang_code>/', views.set_language_mode, name='set_language_mode'),
    path('review/<int:booking_id>/', views.submit_review, name='submit_review'),
    path('analytics/', views.admin_analytics, name='admin_analytics'),
]
