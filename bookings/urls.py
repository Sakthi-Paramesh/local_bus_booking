from django.urls import path
from . import views

urlpatterns = [
    path('select-seat/<int:schedule_id>/', views.select_seat, name='select_seat'),
    path('confirm/', views.confirm_booking, name='confirm_booking'),
    path('payment/', views.payment_page, name='payment_page'),
    path('payment/verify/', views.payment_verify, name='payment_verify'),
    path('my-bookings/', views.my_bookings, name='my_bookings'),
    path('ticket/<int:ticket_id>/', views.ticket_view, name='ticket_view'),
    path('ticket/<int:ticket_id>/pdf/', views.ticket_pdf, name='ticket_pdf'),
    path('verify/', views.verify_ticket, name='verify_ticket'),
    path('cancel/<int:booking_id>/', views.cancel_booking, name='cancel_booking'),
]
