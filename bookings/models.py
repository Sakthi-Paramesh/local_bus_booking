from django.db import models
from django.db.models import Q
from django.contrib.auth.models import User
from buses.models import Schedule
import uuid


class Booking(models.Model):
    STATUS_CHOICES = (
        ('CONFIRMED', 'Confirmed'),
        ('CANCELLED', 'Cancelled'),
        ('COMPLETED', 'Completed'),
    )
    CONCESSION_CHOICES = (
        ('GENERAL', 'General (No Discount)'),
        ('STUDENT', 'Student (25% Off)'),
        ('SENIOR', 'Senior Citizen (25% Off)'),
    )

    booking_id = models.CharField(max_length=20, unique=True, blank=True)
    booking_group = models.CharField(max_length=24, blank=True, default='')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='bookings')
    schedule = models.ForeignKey(Schedule, on_delete=models.CASCADE, related_name='bookings')
    seat_number = models.PositiveIntegerField()
    passenger_name = models.CharField(max_length=100)
    passenger_phone = models.CharField(max_length=15)
    concession_type = models.CharField(max_length=20, choices=CONCESSION_CHOICES, default='GENERAL')
    base_fare = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    booking_date = models.DateTimeField(auto_now_add=True)
    travel_date = models.DateField()
    amount = models.DecimalField(max_digits=8, decimal_places=2)
    payment_id = models.CharField(max_length=100, blank=True, default='')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='CONFIRMED')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-booking_date']
        # Prevent double booking of the same seat while allowing multiple cancellations
        constraints = [
            models.UniqueConstraint(
                fields=['schedule', 'seat_number'],
                condition=Q(status__in=['CONFIRMED', 'COMPLETED']),
                name='unique_active_seat_booking',
            )
        ]

    def __str__(self):
        return f"{self.booking_id} - {self.passenger_name}"

    def save(self, *args, **kwargs):
        if not self.booking_id:
            unique_id = str(uuid.uuid4().hex[:8]).upper()
            self.booking_id = f"GB{unique_id}"
        super().save(*args, **kwargs)


class Ticket(models.Model):
    booking = models.OneToOneField(Booking, on_delete=models.CASCADE, related_name='ticket')
    ticket_number = models.CharField(max_length=30, unique=True, blank=True)
    qr_code = models.ImageField(upload_to='qrcodes/', blank=True, null=True)
    issued_at = models.DateTimeField(auto_now_add=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='verified_tickets',
    )

    def __str__(self):
        return self.ticket_number

    def save(self, *args, **kwargs):
        if not self.ticket_number:
            self.ticket_number = f"TKT-{self.booking.booking_id}"
        super().save(*args, **kwargs)
