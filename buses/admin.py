from django.contrib import admin
from .models import (
    Bus, Route, BusStop, BusFare, Schedule, Review,
    FavoriteRoute, FavoriteStop, RecentSearch, StopReminder,
    UserFeedback, ServiceAlert, SafetyAlert, NearbyHospital,
)


@admin.register(Bus)
class BusAdmin(admin.ModelAdmin):
    list_display = ('bus_number', 'bus_name', 'bus_type', 'total_seats', 'is_active')
    list_filter = ('bus_type', 'is_active')
    search_fields = ('bus_number', 'bus_name')


@admin.register(Route)
class RouteAdmin(admin.ModelAdmin):
    list_display = ('route_name', 'source', 'destination', 'base_fare', 'is_active')
    search_fields = ('route_name', 'source', 'destination')
    list_filter = ('is_active',)


@admin.register(BusStop)
class BusStopAdmin(admin.ModelAdmin):
    list_display = ('route', 'stop_name', 'stop_order', 'arrival_time', 'departure_time', 'latitude', 'longitude')
    search_fields = ('stop_name', 'route__route_name')
    list_filter = ('route',)


@admin.register(Schedule)
class ScheduleAdmin(admin.ModelAdmin):
    list_display = (
        'bus', 'route', 'travel_date', 'departure_time',
        'available_seats', 'fare', 'status', 'delay_minutes', 'crowding_status', 'is_active',
    )
    list_filter = ('status', 'crowding_status', 'travel_date', 'is_active', 'route')
    list_editable = ('status', 'delay_minutes', 'crowding_status')
    search_fields = ('bus__bus_number', 'route__route_name')


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ('bus', 'route', 'user', 'rating', 'created_at')
    list_filter = ('rating', 'created_at')
    search_fields = ('bus__bus_number', 'user__username', 'comment')


@admin.register(FavoriteRoute)
class FavoriteRouteAdmin(admin.ModelAdmin):
    list_display = ('user', 'route', 'created_at')
    search_fields = ('user__username', 'route__route_name')


@admin.register(FavoriteStop)
class FavoriteStopAdmin(admin.ModelAdmin):
    list_display = ('user', 'stop', 'created_at')
    search_fields = ('user__username', 'stop__stop_name')


@admin.register(RecentSearch)
class RecentSearchAdmin(admin.ModelAdmin):
    list_display = ('user', 'source', 'destination', 'travel_date', 'searched_at')
    search_fields = ('user__username', 'source', 'destination')


@admin.register(StopReminder)
class StopReminderAdmin(admin.ModelAdmin):
    list_display = ('user', 'route', 'stop', 'alert_distance_km', 'is_active', 'created_at')
    list_filter = ('is_active',)


@admin.register(UserFeedback)
class UserFeedbackAdmin(admin.ModelAdmin):
    list_display = ('subject', 'category', 'route', 'user', 'status', 'created_at')
    list_filter = ('category', 'status', 'created_at')
    list_editable = ('status',)
    search_fields = ('subject', 'message', 'user__username')


@admin.register(ServiceAlert)
class ServiceAlertAdmin(admin.ModelAdmin):
    list_display = ('title', 'severity', 'route', 'is_active', 'created_at')
    list_filter = ('severity', 'is_active')
    list_editable = ('is_active',)


@admin.register(SafetyAlert)
class SafetyAlertAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'emergency_contact', 'latitude', 'longitude', 'created_at')
    list_filter = ('created_at',)


@admin.register(NearbyHospital)
class NearbyHospitalAdmin(admin.ModelAdmin):
    list_display = ('name', 'city', 'phone', 'is_government')
    list_filter = ('city', 'is_government')
    search_fields = ('name', 'city')


@admin.register(BusFare)
class BusFareAdmin(admin.ModelAdmin):
    list_display = ('route', 'bus_type', 'from_stop', 'to_stop', 'fare_amount')
    list_filter = ('bus_type', 'route')
    search_fields = ('route__route_name', 'from_stop', 'to_stop')
