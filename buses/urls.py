from django.urls import path
from . import views, smart_views, route_views

urlpatterns = [
    path('', views.home, name='home'),
    path('search/', views.search, name='search'),
    path('about/', views.about, name='about'),
    path('contact/', views.contact, name='contact'),
    path('set-lang/<str:lang_code>/', views.set_language_mode, name='set_language_mode'),
    path('set-mode/<str:mode>/', smart_views.set_ui_mode, name='set_ui_mode'),
    path('review/<int:booking_id>/', views.submit_review, name='submit_review'),
    path('analytics/', views.admin_analytics, name='admin_analytics'),
    # Route Details Vertical Timeline & Dynamic Route/Stop Admin Manager
    path('routes/<int:route_id>/', route_views.route_detail, name='route_detail'),
    path('manage-routes/', route_views.manage_routes, name='manage_routes'),
    path('manage-routes/<int:route_id>/edit/', route_views.edit_route, name='edit_route'),
    path('manage-routes/<int:route_id>/stops/', route_views.manage_route_stops, name='manage_route_stops'),
    # Smart Transit Features
    path('planner/', smart_views.smart_planner, name='smart_planner'),
    path('stop-reminder/', smart_views.stop_reminder, name='stop_reminder'),
    path('feedback/', smart_views.feedback_page, name='feedback_page'),
    path('favorites/', smart_views.favorites_page, name='favorites_page'),
    path('favorites/route/<int:route_id>/toggle/', smart_views.toggle_favorite_route, name='toggle_favorite_route'),
    path('favorites/stop/<int:stop_id>/toggle/', smart_views.toggle_favorite_stop, name='toggle_favorite_stop'),
    path('alerts/', smart_views.service_alerts, name='service_alerts'),
    path('safety/', smart_views.safety_sos, name='safety_sos'),
    path('safety/sos/', smart_views.trigger_sos, name='trigger_sos'),
    path('offline/', smart_views.offline_mode, name='offline_mode'),
    path('api/offline-data/', smart_views.offline_data_json, name='offline_data_json'),
    path('sw.js', smart_views.service_worker_js, name='service_worker_js'),
]
