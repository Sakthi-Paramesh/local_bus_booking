from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import transaction
from django.db.models import Max
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .forms import BusFareForm, BusForm, BusStopForm, RouteForm, ScheduleForm
from .models import Bus, BusFare, BusStop, FavoriteRoute, Route, Schedule


def _renumber_stops(route):
    """Ensure stops for a route have contiguous sequence numbers 1..N."""
    stops = list(route.stops.order_by('stop_order', 'id'))
    with transaction.atomic():
        for idx, s in enumerate(stops, start=1):
            s.stop_order = 10000 + idx
            s.save(update_fields=['stop_order'])
        for idx, s in enumerate(stops, start=1):
            s.stop_order = idx
            s.save(update_fields=['stop_order'])


def route_detail(request, route_id):
    """Vertical timeline Route Details page showing exact sequential stops, timings, buses, and fares."""
    route = get_object_or_404(Route.objects.prefetch_related('stops', 'fares'), id=route_id)
    stops = list(route.stops.order_by('stop_order'))
    today = timezone.localdate()
    upcoming_schedules = (
        Schedule.objects.filter(route=route, travel_date__gte=today, is_active=True)
        .select_related('bus')
        .order_by('travel_date', 'departure_time')[:12]
    )
    fares = list(route.fares.all())
    is_favorite = False
    if request.user.is_authenticated:
        is_favorite = FavoriteRoute.objects.filter(user=request.user, route=route).exists()

    highlight_from = (request.GET.get('from') or '').strip().lower()
    highlight_to = (request.GET.get('to') or '').strip().lower()

    stops_json_ready = [
        {
            'name': s.stop_name,
            'order': s.stop_order,
            'lat': float(s.latitude) if s.latitude is not None else None,
            'lng': float(s.longitude) if s.longitude is not None else None,
            'arr': s.arrival_time.strftime('%H:%M') if s.arrival_time else '',
            'dep': s.departure_time.strftime('%H:%M') if s.departure_time else '',
        }
        for s in stops
    ]
    import json
    return render(request, 'buses/route_detail.html', {
        'route': route,
        'stops': stops,
        'stops_json': json.dumps(stops_json_ready),
        'upcoming_schedules': upcoming_schedules,
        'fares': fares,
        'is_favorite': is_favorite,
        'highlight_from': highlight_from,
        'highlight_to': highlight_to,
        'today_iso': today.isoformat(),
    })


@staff_member_required
def manage_routes(request):
    """Dynamic Admin Route & Bus Management Dashboard."""
    route_form = RouteForm()
    bus_form = BusForm()

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'create_route':
            route_form = RouteForm(request.POST)
            if route_form.is_valid():
                new_route = route_form.save()
                messages.success(
                    request,
                    f'Route "{new_route.route_name}" created! Now add intermediate stops in sequence.'
                )
                return redirect('manage_route_stops', route_id=new_route.id)
        elif action == 'create_bus':
            bus_form = BusForm(request.POST)
            if bus_form.is_valid():
                new_bus = bus_form.save()
                messages.success(request, f'Bus {new_bus.bus_number} added successfully!')
                return redirect('manage_routes')
        elif action == 'toggle_route':
            rt = get_object_or_404(Route, id=request.POST.get('route_id'))
            rt.is_active = not rt.is_active
            rt.save(update_fields=['is_active'])
            state = 'Enabled' if rt.is_active else 'Disabled'
            messages.info(request, f'Route "{rt.route_name}" {state}.')
            return redirect('manage_routes')
        elif action == 'delete_route':
            rt = get_object_or_404(Route, id=request.POST.get('route_id'))
            name = rt.route_name
            rt.delete()
            messages.success(request, f'Route "{name}" deleted.')
            return redirect('manage_routes')

    routes = Route.objects.all().prefetch_related('stops', 'schedules').order_by('-id')
    buses = Bus.objects.all().order_by('-id')
    return render(request, 'buses/manage_routes.html', {
        'routes': routes,
        'buses': buses,
        'route_form': route_form,
        'bus_form': bus_form,
        'total_stops': BusStop.objects.count(),
    })


@staff_member_required
def edit_route(request, route_id):
    route = get_object_or_404(Route, id=route_id)
    if request.method == 'POST':
        form = RouteForm(request.POST, instance=route)
        if form.is_valid():
            form.save()
            messages.success(request, f'Updated route "{route.route_name}".')
            return redirect('manage_routes')
    else:
        form = RouteForm(instance=route)
    return render(request, 'buses/edit_route.html', {'route': route, 'form': form})


@staff_member_required
def manage_route_stops(request, route_id):
    """Add, edit, delete, and reorder stops + add schedules and fares for a route."""
    route = get_object_or_404(Route, id=route_id)
    next_seq = (route.stops.aggregate(m=Max('stop_order'))['m'] or 0) + 1
    stop_form = BusStopForm(initial={'stop_order': next_seq})
    schedule_form = ScheduleForm(initial={'travel_date': timezone.localdate(), 'fare': route.base_fare})
    fare_form = BusFareForm(initial={'fare_amount': route.base_fare})

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'add_stop':
            stop_form = BusStopForm(request.POST)
            if stop_form.is_valid():
                desired_order = stop_form.cleaned_data['stop_order']
                with transaction.atomic():
                    # Shift existing stops at/after desired_order safely
                    to_shift = list(route.stops.filter(stop_order__gte=desired_order).order_by('-stop_order'))
                    for s in to_shift:
                        s.stop_order += 10000
                        s.save(update_fields=['stop_order'])
                    new_stop = stop_form.save(commit=False)
                    new_stop.route = route
                    new_stop.stop_order = desired_order
                    new_stop.save()
                    _renumber_stops(route)
                messages.success(request, f'Added stop "{new_stop.stop_name}"!')
                return redirect('manage_route_stops', route_id=route.id)

        elif action == 'edit_stop':
            stop = get_object_or_404(BusStop, id=request.POST.get('stop_id'), route=route)
            stop.stop_name = (request.POST.get('stop_name') or stop.stop_name).strip()
            stop.arrival_time = request.POST.get('arrival_time') or None
            stop.departure_time = request.POST.get('departure_time') or None
            try:
                new_order = int(request.POST.get('stop_order') or stop.stop_order)
            except ValueError:
                new_order = stop.stop_order
            with transaction.atomic():
                stop.stop_order = 99999
                stop.save()
                others = list(route.stops.exclude(id=stop.id).order_by('stop_order', 'id'))
                insert_idx = max(0, min(len(others), new_order - 1))
                others.insert(insert_idx, stop)
                for idx, s in enumerate(others, start=1):
                    s.stop_order = 10000 + idx
                    s.save(update_fields=['stop_order'])
                for idx, s in enumerate(others, start=1):
                    s.stop_order = idx
                    s.save(update_fields=['stop_order'])
            messages.success(request, f'Updated stop "{stop.stop_name}".')
            return redirect('manage_route_stops', route_id=route.id)

        elif action in ('move_up', 'move_down'):
            stop = get_object_or_404(BusStop, id=request.POST.get('stop_id'), route=route)
            stops_list = list(route.stops.order_by('stop_order', 'id'))
            idx = next((i for i, s in enumerate(stops_list) if s.id == stop.id), None)
            if idx is not None:
                target_idx = idx - 1 if action == 'move_up' else idx + 1
                if 0 <= target_idx < len(stops_list):
                    stops_list[idx], stops_list[target_idx] = stops_list[target_idx], stops_list[idx]
                    with transaction.atomic():
                        for i, s in enumerate(stops_list, start=1):
                            s.stop_order = 10000 + i
                            s.save(update_fields=['stop_order'])
                        for i, s in enumerate(stops_list, start=1):
                            s.stop_order = i
                            s.save(update_fields=['stop_order'])
                    messages.success(request, f'Reordered "{stop.stop_name}".')
            return redirect('manage_route_stops', route_id=route.id)

        elif action == 'delete_stop':
            stop = get_object_or_404(BusStop, id=request.POST.get('stop_id'), route=route)
            sname = stop.stop_name
            stop.delete()
            _renumber_stops(route)
            messages.success(request, f'Deleted stop "{sname}".')
            return redirect('manage_route_stops', route_id=route.id)

        elif action == 'add_schedule':
            schedule_form = ScheduleForm(request.POST)
            if schedule_form.is_valid():
                sch = schedule_form.save(commit=False)
                sch.route = route
                sch.available_seats = sch.bus.total_seats
                sch.save()
                messages.success(request, f'Added schedule {sch.bus.bus_number} at {sch.departure_time}.')
                return redirect('manage_route_stops', route_id=route.id)

        elif action == 'delete_schedule':
            sch = get_object_or_404(Schedule, id=request.POST.get('schedule_id'), route=route)
            sch.delete()
            messages.success(request, 'Schedule removed.')
            return redirect('manage_route_stops', route_id=route.id)

        elif action == 'add_fare':
            fare_form = BusFareForm(request.POST)
            if fare_form.is_valid():
                fare_obj = fare_form.save(commit=False)
                fare_obj.route = route
                fare_obj.save()
                messages.success(request, f'Added fare ₹{fare_obj.fare_amount}.')
                return redirect('manage_route_stops', route_id=route.id)

        elif action == 'delete_fare':
            f = get_object_or_404(BusFare, id=request.POST.get('fare_id'), route=route)
            f.delete()
            messages.success(request, 'Fare removed.')
            return redirect('manage_route_stops', route_id=route.id)

    stops = list(route.stops.order_by('stop_order'))
    schedules = route.schedules.select_related('bus').order_by('-travel_date', 'departure_time')[:20]
    fares = list(route.fares.all())
    return render(request, 'buses/manage_stops.html', {
        'route': route,
        'stops': stops,
        'schedules': schedules,
        'fares': fares,
        'stop_form': stop_form,
        'schedule_form': schedule_form,
        'fare_form': fare_form,
    })
