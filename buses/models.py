from django.db import models
from django.contrib.auth.models import User
from django.core.validators import MinValueValidator, MaxValueValidator


class Bus(models.Model):
    BUS_TYPES = (
        ('Ordinary', 'Ordinary'),
        ('Express', 'Express'),
        ('Deluxe', 'Deluxe'),
        ('AC', 'AC'),
    )
    bus_number = models.CharField(max_length=20, unique=True)
    bus_name = models.CharField(max_length=100)
    bus_type = models.CharField(max_length=20, choices=BUS_TYPES, default='Ordinary')
    total_seats = models.PositiveIntegerField(default=40)
    registration_number = models.CharField(max_length=30)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.bus_number} - {self.bus_name} ({self.bus_type})"

    class Meta:
        verbose_name_plural = "Buses"


class Route(models.Model):
    route_name = models.CharField(max_length=100, unique=True)
    source = models.CharField(max_length=100)
    destination = models.CharField(max_length=100)
    distance = models.DecimalField(max_digits=6, decimal_places=2, help_text="Distance in km")
    estimated_duration = models.DurationField(help_text="Format: HH:MM:SS")
    base_fare = models.DecimalField(max_digits=6, decimal_places=2)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True, null=True)

    def __str__(self):
        return self.route_name

    @property
    def stops_count(self):
        return self.stops.count()


class BusStop(models.Model):
    route = models.ForeignKey(Route, on_delete=models.CASCADE, related_name='stops')
    stop_name = models.CharField(max_length=100)
    stop_order = models.PositiveIntegerField()
    arrival_time = models.TimeField(null=True, blank=True)
    departure_time = models.TimeField(null=True, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    class Meta:
        ordering = ['route', 'stop_order']
        unique_together = ('route', 'stop_order')

    def __str__(self):
        return f"{self.route.route_name} - {self.stop_name}"


class Schedule(models.Model):
    STATUS_CHOICES = (
        ('ON_TIME', 'On Time'),
        ('DELAYED', 'Delayed'),
        ('DEPARTED', 'Departed'),
        ('CANCELLED', 'Cancelled'),
    )
    CROWDING_CHOICES = (
        ('EMPTY', 'Empty'),
        ('MODERATE', 'Moderate'),
        ('CROWDED', 'Crowded'),
    )

    bus = models.ForeignKey(Bus, on_delete=models.CASCADE, related_name='schedules')
    route = models.ForeignKey(Route, on_delete=models.CASCADE, related_name='schedules')
    travel_date = models.DateField()
    departure_time = models.TimeField()
    arrival_time = models.TimeField()
    available_seats = models.PositiveIntegerField()
    fare = models.DecimalField(max_digits=6, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='ON_TIME')
    delay_minutes = models.PositiveIntegerField(default=0)
    crowding_status = models.CharField(max_length=20, choices=CROWDING_CHOICES, default='MODERATE')
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['travel_date', 'departure_time']
        unique_together = ('bus', 'travel_date', 'departure_time')

    def __str__(self):
        return f"{self.route.source} to {self.route.destination} on {self.travel_date} ({self.bus.bus_number})"

    @property
    def status_display_badge(self):
        if self.status == 'DELAYED' and self.delay_minutes:
            return f"Delayed {self.delay_minutes}m"
        return self.get_status_display()

    @property
    def computed_crowding(self):
        if self.crowding_status in ('EMPTY', 'MODERATE', 'CROWDED'):
            return self.crowding_status
        if not self.bus.total_seats:
            return 'MODERATE'
        occ = (self.bus.total_seats - self.available_seats) / self.bus.total_seats
        if occ < 0.35:
            return 'EMPTY'
        if occ < 0.75:
            return 'MODERATE'
        return 'CROWDED'


class Review(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='bus_reviews')
    bus = models.ForeignKey(Bus, on_delete=models.CASCADE, related_name='reviews')
    route = models.ForeignKey(Route, on_delete=models.CASCADE, related_name='reviews')
    booking = models.OneToOneField(
        'bookings.Booking',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='review',
    )
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.bus.bus_number} - {self.rating}/5 by {self.user.username}"


class FavoriteRoute(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='favorite_routes')
    route = models.ForeignKey(Route, on_delete=models.CASCADE, related_name='favorited_by')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'route')
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user.username} ❤ {self.route.route_name}"


class FavoriteStop(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='favorite_stops')
    stop = models.ForeignKey(BusStop, on_delete=models.CASCADE, related_name='favorited_by')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'stop')
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user.username} ★ {self.stop.stop_name}"


class RecentSearch(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='recent_searches')
    source = models.CharField(max_length=100)
    destination = models.CharField(max_length=100)
    travel_date = models.DateField(null=True, blank=True)
    searched_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-searched_at']

    def __str__(self):
        return f"{self.source} → {self.destination} ({self.user.username})"


class StopReminder(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='stop_reminders')
    route = models.ForeignKey(Route, on_delete=models.CASCADE, related_name='reminders')
    stop = models.ForeignKey(BusStop, on_delete=models.CASCADE, related_name='reminders')
    alert_distance_km = models.DecimalField(max_digits=4, decimal_places=1, default=2.0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Reminder: {self.stop.stop_name} ({self.alert_distance_km} km)"


class UserFeedback(models.Model):
    CATEGORY_CHOICES = (
        ('TIMING', 'Incorrect Bus Timing'),
        ('MISSING_ROUTE', 'Missing Bus Route'),
        ('SERVICE', 'Bus Service / Cleanliness'),
        ('OTHER', 'General Suggestion'),
    )
    STATUS_CHOICES = (
        ('OPEN', 'Open'),
        ('IN_REVIEW', 'In Review'),
        ('RESOLVED', 'Resolved'),
    )

    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='feedback_items')
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default='TIMING')
    route = models.ForeignKey(Route, on_delete=models.SET_NULL, null=True, blank=True, related_name='feedback_items')
    bus = models.ForeignKey(Bus, on_delete=models.SET_NULL, null=True, blank=True, related_name='feedback_items')
    subject = models.CharField(max_length=150)
    message = models.TextField()
    contact_email = models.EmailField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='OPEN')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.get_category_display()}] {self.subject}"


class ServiceAlert(models.Model):
    SEVERITY_CHOICES = (
        ('INFO', 'Information'),
        ('DELAY', 'Bus Delay'),
        ('CANCELLED', 'Service Cancelled'),
        ('DIVERSION', 'Route Diversion'),
    )

    title = models.CharField(max_length=150)
    message = models.TextField()
    severity = models.CharField(max_length=20, choices=SEVERITY_CHOICES, default='INFO')
    route = models.ForeignKey(Route, on_delete=models.SET_NULL, null=True, blank=True, related_name='alerts')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.severity}] {self.title}"


class SafetyAlert(models.Model):
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='safety_alerts')
    emergency_contact = models.CharField(max_length=100, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"SOS Alert #{self.id} at {self.created_at:%Y-%m-%d %H:%M}"


class NearbyHospital(models.Model):
    name = models.CharField(max_length=150)
    city = models.CharField(max_length=100)
    address = models.CharField(max_length=255, blank=True)
    phone = models.CharField(max_length=30, default='108')
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    is_government = models.BooleanField(default=True)

    class Meta:
        ordering = ['city', 'name']

    def __str__(self):
        return f"{self.name} ({self.city})"


class BusFare(models.Model):
    route = models.ForeignKey(Route, on_delete=models.CASCADE, related_name='fares')
    bus_type = models.CharField(max_length=20, choices=Bus.BUS_TYPES, default='Ordinary')
    from_stop = models.CharField(max_length=100, blank=True)
    to_stop = models.CharField(max_length=100, blank=True)
    fare_amount = models.DecimalField(max_digits=6, decimal_places=2)
    notes = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ['route', 'fare_amount']

    def __str__(self):
        segment = f"{self.from_stop} → {self.to_stop}" if self.from_stop and self.to_stop else "Full Route"
        return f"{self.route.route_name} ({self.bus_type}, {segment}): ₹{self.fare_amount}"
