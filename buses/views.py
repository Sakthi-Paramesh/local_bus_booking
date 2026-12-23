import json
from datetime import datetime, time, timedelta
from decimal import Decimal
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from bookings.models import Booking
from .models import Bus, BusStop, FavoriteRoute, RecentSearch, Review, Route, Schedule, UserFeedback


def get_cities():
    sources = Route.objects.filter(is_active=True).values_list('source', flat=True)
    destinations = Route.objects.filter(is_active=True).values_list('destination', flat=True)
    stops = BusStop.objects.filter(route__is_active=True).values_list('stop_name', flat=True)
    return sorted({c.strip() for c in list(sources) + list(destinations) + list(stops) if c and c.strip()})


def _find_matching_routes(source, destination):
    """Find active routes where source appears BEFORE destination (either endpoint or intermediate stop)."""
    s_low = source.lower()
    d_low = destination.lower()
    matched = []
    for route in Route.objects.filter(is_active=True).prefetch_related('stops'):
        stops = list(route.stops.order_by('stop_order'))
        if stops:
            src_idx = next((i for i, st in enumerate(stops) if s_low in st.stop_name.lower()), None)
            dst_idx = next((i for i, st in enumerate(stops) if d_low in st.stop_name.lower()), None)
            if src_idx is not None and dst_idx is not None and src_idx < dst_idx:
                matched.append((route, stops[src_idx], stops[dst_idx], stops[src_idx:dst_idx + 1]))
                continue
        if s_low in route.source.lower() and d_low in route.destination.lower():
            matched.append((route, None, None, stops))
    return matched


def _filter_schedules_by_routes(route_ids, date_obj, bus_type='', time_slot='', sort_by='time_asc'):
    qs = Schedule.objects.filter(
        route_id__in=route_ids,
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
    active_routes = Route.objects.filter(is_active=True).prefetch_related('stops')
    popular_routes = active_routes.order_by('id')[:6]
    recent_routes = active_routes.order_by('-id')[:6]
    all_routes = active_routes.order_by('source', 'destination')[:12]

    fav_route_ids = set()
    if request.user.is_authenticated:
        fav_route_ids = set(
            FavoriteRoute.objects.filter(user=request.user).values_list('route_id', flat=True)
        )
    return render(request, 'buses/home.html', {
        'popular_routes': popular_routes,
        'recent_routes': recent_routes,
        'all_routes': all_routes,
        'total_routes_count': active_routes.count(),
        'total_stops_count': BusStop.objects.filter(route__is_active=True).count(),
        'total_buses_count': Bus.objects.filter(is_active=True).count(),
        'cities': get_cities(),
        'fav_route_ids': fav_route_ids,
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
    matched_routes = []
    all_routes = None

    fav_route_ids = set()
    if request.user.is_authenticated:
        fav_route_ids = set(
            FavoriteRoute.objects.filter(user=request.user).values_list('route_id', flat=True)
        )

    if source and destination:
        if not travel_date:
            travel_date = timezone.localdate().isoformat()
        matched_routes = _find_matching_routes(source, destination)
        matched_ids = [item[0].id for item in matched_routes]

        try:
            date_obj = datetime.strptime(travel_date, '%Y-%m-%d').date()
            if matched_ids:
                schedules = _filter_schedules_by_routes(matched_ids, date_obj, bus_type, time_slot, sort_by)
            if request.user.is_authenticated:
                existing = RecentSearch.objects.filter(
                    user=request.user, source__iexact=source, destination__iexact=destination
                ).first()
                if existing:
                    existing.travel_date = date_obj
                    existing.save(update_fields=['travel_date', 'searched_at'])
                else:
                    RecentSearch.objects.create(
                        user=request.user, source=source, destination=destination, travel_date=date_obj
                    )
        except ValueError:
            schedules = []

        if trip_type == 'round' and return_date:
            try:
                ret_date_obj = datetime.strptime(return_date, '%Y-%m-%d').date()
                rev_matches = _find_matching_routes(destination, source)
                rev_ids = [item[0].id for item in rev_matches]
                if rev_ids:
                    return_schedules = _filter_schedules_by_routes(rev_ids, ret_date_obj, bus_type, time_slot, sort_by)
            except ValueError:
                return_schedules = []
    else:
        all_routes = Route.objects.filter(is_active=True).prefetch_related('stops')

    context = {
        'schedules': schedules,
        'return_schedules': return_schedules,
        'matched_routes': matched_routes,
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
        'fav_route_ids': fav_route_ids,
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
    return redirect(request.META.get('HTTP_REFERER') or '/')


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
    if request.method == 'POST':
        schedule_id = request.POST.get('schedule_id')
        new_status = request.POST.get('status')
        new_crowd = request.POST.get('crowding_status')
        delay_minutes = request.POST.get('delay_minutes') or 0
        if schedule_id and new_status in dict(Schedule.STATUS_CHOICES):
            sched = get_object_or_404(Schedule, id=schedule_id)
            sched.status = new_status
            if new_crowd in dict(Schedule.CROWDING_CHOICES):
                sched.crowding_status = new_crowd
            try:
                sched.delay_minutes = max(0, int(delay_minutes)) if new_status == 'DELAYED' else 0
            except (TypeError, ValueError):
                sched.delay_minutes = 0
            sched.save(update_fields=['status', 'delay_minutes', 'crowding_status'])
            messages.success(
                request,
                f'Updated {sched.bus.bus_number} ({sched.departure_time.strftime("%H:%M")}) '
                f'→ {sched.status_display_badge} | {sched.get_crowding_status_display()}.'
            )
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
    open_feedback_count = UserFeedback.objects.filter(status='OPEN').count()

    today_schedules = Schedule.objects.filter(travel_date=today, is_active=True).select_related('bus', 'route')
    total_capacity = sum(s.bus.total_seats for s in today_schedules)
    total_available = sum(s.available_seats for s in today_schedules)
    total_booked_today = max(0, total_capacity - total_available)
    occupancy_pct = round((total_booked_today / total_capacity) * 100, 1) if total_capacity else 0.0

    route_stats = list(
        active_bookings.values('schedule__route__source', 'schedule__route__destination')
        .annotate(bookings_count=Count('id'), revenue=Sum('amount'))
        .order_by('-bookings_count')[:8]
    )
    route_labels = [f"{r['schedule__route__source']} → {r['schedule__route__destination']}" for r in route_stats]
    route_counts = [r['bookings_count'] for r in route_stats]
    route_revenues = [float(r['revenue'] or 0) for r in route_stats]

    bus_type_stats = list(
        Bus.objects.filter(is_active=True).values('bus_type').annotate(cnt=Count('id')).order_by('bus_type')
    )
    bus_type_labels = [b['bus_type'] for b in bus_type_stats]
    bus_type_counts = [b['cnt'] for b in bus_type_stats]

    status_stats = dict(today_schedules.values_list('status').annotate(cnt=Count('id')))
    status_labels = ['On Time', 'Delayed', 'Departed', 'Cancelled']
    status_counts = [
        status_stats.get('ON_TIME', 0),
        status_stats.get('DELAYED', 0),
        status_stats.get('DEPARTED', 0),
        status_stats.get('CANCELLED', 0),
    ]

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
        'open_feedback_count': open_feedback_count,
        'today_schedules': today_schedules.order_by('departure_time')[:20],
        'status_choices': Schedule.STATUS_CHOICES,
        'crowding_choices': Schedule.CROWDING_CHOICES,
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
