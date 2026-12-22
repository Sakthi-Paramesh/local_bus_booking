import json
from datetime import datetime, time, timedelta
from decimal import Decimal
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from bookings.models import Booking
from .models import Bus, Review, Route, Schedule


def get_cities():
    sources = Route.objects.filter(is_active=True).values_list('source', flat=True)
    destinations = Route.objects.filter(is_active=True).values_list('destination', flat=True)
    return sorted({c.strip() for c in list(sources) + list(destinations) if c and c.strip()})


def _filter_schedules(source, destination, date_obj, bus_type='', time_slot='', sort_by='time_asc'):
    qs = Schedule.objects.filter(
        route__source__icontains=source,
        route__destination__icontains=destination,
        travel_date=date_obj,
        is_active=True,
        available_seats__gt=0,
    ).select_related('bus', 'route').prefetch_related('route__stops').annotate(
        avg_rating=Avg('bus__reviews__rating'),
        review_count=Count('bus__reviews', distinct=True),
    )

    if bus_type:
        qs = qs.filter(bus__bus_type=bus_type)

    if time_slot == 'morning':
        qs = qs.filter(departure_time__lt=time(12, 0))
    elif time_slot == 'afternoon':
        qs = qs.filter(departure_time__gte=time(12, 0), departure_time__lt=time(17, 0))
    elif time_slot == 'evening':
        qs = qs.filter(departure_time__gte=time(17, 0))

    sort_map = {
        'time_asc': 'departure_time',
        'fare_asc': 'fare',
        'fare_desc': '-fare',
        'seats_desc': '-available_seats',
    }
    return qs.order_by(sort_map.get(sort_by, 'departure_time'))


def home(request):
    popular_routes = Route.objects.filter(is_active=True).order_by('id')[:6]
    return render(request, 'buses/home.html', {
        'popular_routes': popular_routes,
        'cities': get_cities(),
    })


def search(request):
    source = (request.GET.get('source') or '').strip()
    destination = (request.GET.get('destination') or '').strip()
    travel_date = (request.GET.get('travel_date') or '').strip()
    trip_type = (request.GET.get('trip_type') or 'oneway').strip()
    return_date = (request.GET.get('return_date') or '').strip()
    bus_type = (request.GET.get('bus_type') or '').strip()
    time_slot = (request.GET.get('time_slot') or '').strip()
    sort_by = (request.GET.get('sort') or 'time_asc').strip()

    schedules = []
    return_schedules = []
    all_routes = None

    if source and destination and travel_date:
        try:
            date_obj = datetime.strptime(travel_date, '%Y-%m-%d').date()
            schedules = _filter_schedules(source, destination, date_obj, bus_type, time_slot, sort_by)
        except ValueError:
            schedules = []

        if trip_type == 'round' and return_date:
            try:
                ret_date_obj = datetime.strptime(return_date, '%Y-%m-%d').date()
                return_schedules = _filter_schedules(destination, source, ret_date_obj, bus_type, time_slot, sort_by)
            except ValueError:
                return_schedules = []
    else:
        all_routes = Route.objects.filter(is_active=True)

    context = {
        'schedules': schedules,
        'return_schedules': return_schedules,
        'source': source,
        'destination': destination,
        'travel_date': travel_date,
        'trip_type': trip_type,
        'return_date': return_date,
        'bus_type': bus_type,
        'time_slot': time_slot,
        'sort_by': sort_by,
        'bus_types': [bt[0] for bt in Bus.BUS_TYPES],
        'cities': get_cities(),
        'all_routes': all_routes,
    }
    return render(request, 'buses/search.html', context)


def about(request):
    return render(request, 'buses/about.html')


def contact(request):
    return render(request, 'buses/contact.html')


def set_language_mode(request, lang_code):
    if lang_code in ('en', 'ta'):
        request.session['ui_lang'] = lang_code
        request.session.modified = True
    next_url = request.META.get('HTTP_REFERER') or '/'
    return redirect(next_url)


@login_required
def submit_review(request, booking_id):
    booking = get_object_or_404(Booking, id=booking_id, user=request.user)
    if request.method == 'POST':
        try:
            rating = int(request.POST.get('rating', 5))
        except (TypeError, ValueError):
            rating = 5
        rating = max(1, min(5, rating))
        comment = (request.POST.get('comment') or '').strip()

        if booking.status == 'CANCELLED':
            messages.error(request, 'Cannot review a cancelled booking.')
            return redirect('my_bookings')

        Review.objects.update_or_create(
            booking=booking,
            defaults={
                'user': request.user,
                'bus': booking.schedule.bus,
                'route': booking.schedule.route,
                'rating': rating,
                'comment': comment,
            },
        )
        messages.success(request, f'Thank you! You rated {booking.schedule.bus.bus_number} {rating}/5.')
    return redirect('my_bookings')


@staff_member_required
def admin_analytics(request):
    # Allow quick live bus status update from analytics dashboard
    if request.method == 'POST':
        schedule_id = request.POST.get('schedule_id')
        new_status = request.POST.get('status')
        delay_minutes = request.POST.get('delay_minutes') or 0
        if schedule_id and new_status in dict(Schedule.STATUS_CHOICES):
            sched = get_object_or_404(Schedule, id=schedule_id)
            sched.status = new_status
            try:
                sched.delay_minutes = max(0, int(delay_minutes)) if new_status == 'DELAYED' else 0
            except (TypeError, ValueError):
                sched.delay_minutes = 0
            sched.save(update_fields=['status', 'delay_minutes'])
            messages.success(request, f'Updated status for {sched.bus.bus_number} ({sched.departure_time.strftime("%H:%M")}) to {sched.status_display_badge}.')
        return redirect('admin_analytics')

    today = timezone.localdate()
    all_bookings = Booking.objects.all()
    active_bookings = all_bookings.exclude(status='CANCELLED')

    total_revenue = active_bookings.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    total_discount = active_bookings.aggregate(total=Sum('discount_amount'))['total'] or Decimal('0.00')
    today_bookings_count = all_bookings.filter(booking_date__date=today).count()
    today_travel_count = active_bookings.filter(travel_date=today).count()
    total_bookings_count = all_bookings.count()
    confirmed_count = all_bookings.filter(status='CONFIRMED').count()
    completed_count = all_bookings.filter(status='COMPLETED').count()
    cancelled_count = all_bookings.filter(status='CANCELLED').count()
    active_buses_count = Bus.objects.filter(is_active=True).count()
    avg_rating = Review.objects.aggregate(avg=Avg('rating'))['avg']

    # Occupancy across today's schedules
    today_schedules = Schedule.objects.filter(travel_date=today, is_active=True).select_related('bus', 'route')
    total_capacity = sum(s.bus.total_seats for s in today_schedules)
    total_available = sum(s.available_seats for s in today_schedules)
    total_booked_today = max(0, total_capacity - total_available)
    occupancy_pct = round((total_booked_today / total_capacity) * 100, 1) if total_capacity else 0.0

    # Route-wise bookings & revenue chart
    route_stats = list(
        active_bookings.values('schedule__route__source', 'schedule__route__destination')
        .annotate(bookings_count=Count('id'), revenue=Sum('amount'))
        .order_by('-bookings_count')[:8]
    )
    route_labels = [f"{r['schedule__route__source']} → {r['schedule__route__destination']}" for r in route_stats]
    route_counts = [r['bookings_count'] for r in route_stats]
    route_revenues = [float(r['revenue'] or 0) for r in route_stats]

    # Bus type breakdown chart
    bus_type_stats = list(
        Bus.objects.filter(is_active=True).values('bus_type').annotate(cnt=Count('id')).order_by('bus_type')
    )
    bus_type_labels = [b['bus_type'] for b in bus_type_stats]
    bus_type_counts = [b['cnt'] for b in bus_type_stats]

    # Live status breakdown across today's schedules
    status_stats = dict(
        today_schedules.values_list('status').annotate(cnt=Count('id'))
    )
    status_labels = ['On Time', 'Delayed', 'Departed', 'Cancelled']
    status_counts = [
        status_stats.get('ON_TIME', 0),
        status_stats.get('DELAYED', 0),
        status_stats.get('DEPARTED', 0),
        status_stats.get('CANCELLED', 0),
    ]

    # Last 7 days booking trend
    trend_labels = []
    trend_counts = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        trend_labels.append(d.strftime('%d %b'))
        trend_counts.append(all_bookings.filter(booking_date__date=d).count())

    context = {
        'today': today,
        'total_revenue': total_revenue,
        'total_discount': total_discount,
        'today_bookings_count': today_bookings_count,
        'today_travel_count': today_travel_count,
        'total_bookings_count': total_bookings_count,
        'confirmed_count': confirmed_count,
        'completed_count': completed_count,
        'cancelled_count': cancelled_count,
        'active_buses_count': active_buses_count,
        'occupancy_pct': occupancy_pct,
        'avg_rating': round(avg_rating, 1) if avg_rating else None,
        'review_count': Review.objects.count(),
        'today_schedules': today_schedules.order_by('departure_time')[:20],
        'status_choices': Schedule.STATUS_CHOICES,
        'route_labels_json': json.dumps(route_labels),
        'route_counts_json': json.dumps(route_counts),
        'route_revenues_json': json.dumps(route_revenues),
        'bus_type_labels_json': json.dumps(bus_type_labels),
        'bus_type_counts_json': json.dumps(bus_type_counts),
        'status_labels_json': json.dumps(status_labels),
        'status_counts_json': json.dumps(status_counts),
        'trend_labels_json': json.dumps(trend_labels),
        'trend_counts_json': json.dumps(trend_counts),
    }
    return render(request, 'buses/admin_analytics.html', context)
