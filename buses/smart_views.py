import heapq
import json
from collections import deque
from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import PassengerProfile
from .models import (
    Bus,
    BusStop,
    FavoriteRoute,
    FavoriteStop,
    NearbyHospital,
    RecentSearch,
    Review,
    Route,
    SafetyAlert,
    Schedule,
    ServiceAlert,
    StopReminder,
    UserFeedback,
)


def _get_cities():
    sources = Route.objects.filter(is_active=True).values_list('source', flat=True)
    destinations = Route.objects.filter(is_active=True).values_list('destination', flat=True)
    return sorted({c.strip() for c in list(sources) + list(destinations) if c and c.strip()})


def _build_graph():
    """Build directed adjacency list: source_lower -> list of Route objects."""
    graph = {}
    canonical = {}
    for r in Route.objects.filter(is_active=True).prefetch_related('stops'):
        sk = r.source.strip().lower()
        dk = r.destination.strip().lower()
        canonical.setdefault(sk, r.source.strip())
        canonical.setdefault(dk, r.destination.strip())
        graph.setdefault(sk, []).append(r)
    return graph, canonical


def _find_shortest_path(graph, start, goal):
    """Dijkstra shortest path by total distance (km)."""
    pq = [(0.0, start, [])]
    visited = set()
    while pq:
        dist, node, path = heapq.heappop(pq)
        if node == goal and path:
            return path
        if node in visited:
            continue
        visited.add(node)
        for route in graph.get(node, []):
            nxt = route.destination.strip().lower()
            if nxt not in visited:
                heapq.heappush(pq, (dist + float(route.distance), nxt, path + [route]))
    return None


def _find_least_transfer_path(graph, start, goal):
    """BFS shortest path by fewest route legs (transfers)."""
    q = deque([(start, [])])
    visited = {start}
    while q:
        node, path = q.popleft()
        for route in graph.get(node, []):
            nxt = route.destination.strip().lower()
            new_path = path + [route]
            if nxt == goal:
                return new_path
            if nxt not in visited:
                visited.add(nxt)
                q.append((nxt, new_path))
    return None


def _find_alternative_paths(graph, start, goal, max_paths=4, max_hops=4):
    """Find up to max_paths simple paths for alternative bus suggestions."""
    results = []
    q = deque([(start, [], {start})])
    while q and len(results) < max_paths * 3:
        node, path, seen = q.popleft()
        if len(path) >= max_hops:
            continue
        for route in graph.get(node, []):
            nxt = route.destination.strip().lower()
            if nxt in seen:
                continue
            new_path = path + [route]
            if nxt == goal:
                results.append(new_path)
            else:
                q.append((nxt, new_path, seen | {nxt}))
    results.sort(key=lambda p: (len(p), sum(float(r.distance) for r in p)))
    return results[:max_paths]


def _summarize_path(path, travel_date, label):
    """Attach distance, total fare, approximate duration (with 15m transfer buffer), and sample buses."""
    total_dist = sum(float(r.distance) for r in path)
    total_fare = sum(float(r.base_fare) for r in path)
    transfers = max(0, len(path) - 1)
    total_dur = timedelta()
    legs = []
    for r in path:
        total_dur += r.estimated_duration
        scheds = list(
            Schedule.objects.filter(route=r, travel_date=travel_date, is_active=True, available_seats__gt=0)
            .select_related('bus')
            .order_by('departure_time')[:3]
        )
        legs.append({'route': r, 'schedules': scheds})
    total_dur += timedelta(minutes=15 * transfers)
    hours, rem = divmod(int(total_dur.total_seconds()), 3600)
    minutes = rem // 60
    return {
        'label': label,
        'path_signature': tuple(r.id for r in path),
        'legs': legs,
        'transfers': transfers,
        'total_distance': round(total_dist, 1),
        'total_fare': round(total_fare, 2),
        'duration_text': f'{hours}h {minutes}m' if hours else f'{minutes}m',
        'transfer_buffer': transfers * 15,
    }


def smart_planner(request):
    source = (request.GET.get('source') or '').strip()
    destination = (request.GET.get('destination') or '').strip()
    today = timezone.localdate()
    date_str = (request.GET.get('travel_date') or today.isoformat()).strip()
    try:
        travel_date = timezone.datetime.strptime(date_str, '%Y-%m-%d').date()
    except ValueError:
        travel_date = today

    shortest_plan = None
    least_transfer_plan = None
    alternative_plans = []
    no_path = False

    if source and destination:
        if source.lower() == destination.lower():
            messages.warning(request, 'Source and destination cannot be the same.')
        else:
            graph, _ = _build_graph()
            s_key, d_key = source.lower(), destination.lower()
            shortest = _find_shortest_path(graph, s_key, d_key)
            least = _find_least_transfer_path(graph, s_key, d_key)
            alts = _find_alternative_paths(graph, s_key, d_key, max_paths=4)

            if not shortest and not least:
                no_path = True
            else:
                if shortest:
                    shortest_plan = _summarize_path(shortest, travel_date, 'Shortest Route')
                if least:
                    least_transfer_plan = _summarize_path(least, travel_date, 'Least Transfers')
                seen_sigs = set()
                for p in alts:
                    sig = tuple(r.id for r in p)
                    if sig not in seen_sigs:
                        seen_sigs.add(sig)
                        alternative_plans.append(_summarize_path(p, travel_date, f'Option {len(alternative_plans) + 1}'))

    return render(request, 'buses/smart_planner.html', {
        'cities': _get_cities(),
        'source': source,
        'destination': destination,
        'travel_date': travel_date.isoformat(),
        'shortest_plan': shortest_plan,
        'least_transfer_plan': least_transfer_plan,
        'alternative_plans': alternative_plans,
        'no_path': no_path,
    })


def stop_reminder(request):
    routes = list(Route.objects.filter(is_active=True).prefetch_related('stops').order_by('source', 'destination'))
    routes_payload = []
    for r in routes:
        stops_data = [
            {
                'id': st.id,
                'name': st.stop_name,
                'order': st.stop_order,
                'lat': float(st.latitude) if st.latitude is not None else None,
                'lng': float(st.longitude) if st.longitude is not None else None,
                'arr': st.arrival_time.strftime('%H:%M') if st.arrival_time else '',
                'dep': st.departure_time.strftime('%H:%M') if st.departure_time else '',
            }
            for st in r.stops.all()
        ]
        routes_payload.append({
            'id': r.id,
            'name': f'{r.source} → {r.destination}',
            'stops': stops_data,
        })

    if request.method == 'POST':
        if not request.user.is_authenticated:
            messages.warning(request, 'Please login to save reminders to your account.')
            return redirect('login')
        action = request.POST.get('action', 'create')
        if action == 'delete':
            rem = get_object_or_404(StopReminder, id=request.POST.get('reminder_id'), user=request.user)
            rem.delete()
            messages.success(request, 'Reminder removed.')
        else:
            route = get_object_or_404(Route, id=request.POST.get('route_id'))
            stop = get_object_or_404(BusStop, id=request.POST.get('stop_id'), route=route)
            try:
                dist = Decimal(request.POST.get('alert_distance_km') or '2.0')
            except Exception:
                dist = Decimal('2.0')
            StopReminder.objects.create(
                user=request.user,
                route=route,
                stop=stop,
                alert_distance_km=max(Decimal('0.5'), min(Decimal('20.0'), dist)),
                is_active=True,
            )
            messages.success(request, f'Reminder saved for {stop.stop_name} ({dist} km before stop)!')
        return redirect('stop_reminder')

    saved_reminders = []
    if request.user.is_authenticated:
        saved_reminders = list(
            StopReminder.objects.filter(user=request.user).select_related('route', 'stop')[:15]
        )

    return render(request, 'buses/stop_reminder.html', {
        'routes': routes,
        'routes_json': json.dumps(routes_payload),
        'saved_reminders': saved_reminders,
    })


def feedback_page(request):
    if request.method == 'POST':
        category = request.POST.get('category') or 'TIMING'
        if category not in dict(UserFeedback.CATEGORY_CHOICES):
            category = 'OTHER'
        subject = (request.POST.get('subject') or '').strip()
        message = (request.POST.get('message') or '').strip()
        contact_email = (request.POST.get('contact_email') or '').strip()
        route_id = request.POST.get('route_id') or None
        bus_id = request.POST.get('bus_id') or None

        if not subject or not message:
            messages.error(request, 'Please provide both a subject and details.')
            return redirect('feedback_page')

        UserFeedback.objects.create(
            user=request.user if request.user.is_authenticated else None,
            category=category,
            route=Route.objects.filter(id=route_id).first() if route_id else None,
            bus=Bus.objects.filter(id=bus_id).first() if bus_id else None,
            subject=subject,
            message=message,
            contact_email=contact_email or (request.user.email if request.user.is_authenticated else ''),
        )
        messages.success(request, 'Thank you! Your feedback/report has been submitted.')
        return redirect('feedback_page')

    recent_feedback = UserFeedback.objects.select_related('route', 'bus', 'user')[:15]
    recent_reviews = Review.objects.select_related('bus', 'route', 'user')[:10]
    return render(request, 'buses/feedback.html', {
        'categories': UserFeedback.CATEGORY_CHOICES,
        'routes': Route.objects.filter(is_active=True).order_by('source', 'destination'),
        'buses': Bus.objects.filter(is_active=True).order_by('bus_number'),
        'recent_feedback': recent_feedback,
        'recent_reviews': recent_reviews,
    })


def favorites_page(request):
    fav_routes = []
    fav_stops = []
    recent_searches = []
    if request.user.is_authenticated:
        fav_routes = list(FavoriteRoute.objects.filter(user=request.user).select_related('route'))
        fav_stops = list(FavoriteStop.objects.filter(user=request.user).select_related('stop__route'))
        recent_searches = list(RecentSearch.objects.filter(user=request.user)[:12])

    all_stops = BusStop.objects.select_related('route').order_by('route__source', 'stop_order')[:60]
    fav_stop_ids = {fs.stop_id for fs in fav_stops}
    return render(request, 'buses/favorites.html', {
        'fav_routes': fav_routes,
        'fav_stops': fav_stops,
        'recent_searches': recent_searches,
        'all_stops': all_stops,
        'fav_stop_ids': fav_stop_ids,
        'today_iso': timezone.localdate().isoformat(),
    })


@login_required
def toggle_favorite_route(request, route_id):
    if request.method == 'POST':
        route = get_object_or_404(Route, id=route_id)
        obj, created = FavoriteRoute.objects.get_or_create(user=request.user, route=route)
        if not created:
            obj.delete()
            messages.info(request, f'Removed {route.source} → {route.destination} from favorites.')
        else:
            messages.success(request, f'Saved {route.source} → {route.destination} to favorites!')
    return redirect(request.META.get('HTTP_REFERER') or 'favorites_page')


@login_required
def toggle_favorite_stop(request, stop_id):
    if request.method == 'POST':
        stop = get_object_or_404(BusStop, id=stop_id)
        obj, created = FavoriteStop.objects.get_or_create(user=request.user, stop=stop)
        if not created:
            obj.delete()
            messages.info(request, f'Removed {stop.stop_name} from favorite stops.')
        else:
            messages.success(request, f'Saved {stop.stop_name} to favorite stops!')
    return redirect(request.META.get('HTTP_REFERER') or 'favorites_page')


def service_alerts(request):
    if request.method == 'POST' and request.user.is_staff:
        action = request.POST.get('action', 'create')
        if action == 'resolve':
            alert = get_object_or_404(ServiceAlert, id=request.POST.get('alert_id'))
            alert.is_active = False
            alert.save(update_fields=['is_active'])
            messages.success(request, 'Alert marked inactive.')
        else:
            title = (request.POST.get('title') or '').strip()
            msg = (request.POST.get('message') or '').strip()
            severity = request.POST.get('severity') or 'INFO'
            route_id = request.POST.get('route_id') or None
            if title and msg:
                ServiceAlert.objects.create(
                    title=title,
                    message=msg,
                    severity=severity,
                    route=Route.objects.filter(id=route_id).first() if route_id else None,
                    is_active=True,
                )
                messages.success(request, 'Service alert published!')
        return redirect('service_alerts')

    today = timezone.localdate()
    alerts = ServiceAlert.objects.filter(is_active=True).select_related('route')
    affected_schedules = Schedule.objects.filter(
        travel_date=today,
        status__in=['DELAYED', 'CANCELLED'],
        is_active=True,
    ).select_related('bus', 'route').order_by('departure_time')

    return render(request, 'buses/alerts.html', {
        'alerts': alerts,
        'affected_schedules': affected_schedules,
        'routes': Route.objects.filter(is_active=True).order_by('source', 'destination'),
        'severities': ServiceAlert.SEVERITY_CHOICES,
        'today': today,
    })


def safety_sos(request):
    profile = None
    if request.user.is_authenticated:
        profile, _ = PassengerProfile.objects.get_or_create(
            user=request.user,
            defaults={'phone': ''},
        )
        if request.method == 'POST' and request.POST.get('action') == 'save_contact':
            profile.emergency_contact_name = (request.POST.get('emergency_contact_name') or '').strip()
            profile.emergency_contact_phone = (request.POST.get('emergency_contact_phone') or '').strip()
            profile.save(update_fields=['emergency_contact_name', 'emergency_contact_phone'])
            messages.success(request, 'Emergency contact updated!')
            return redirect('safety_sos')

    hospitals = list(NearbyHospital.objects.all())
    hospitals_payload = [
        {
            'name': h.name,
            'city': h.city,
            'address': h.address,
            'phone': h.phone,
            'lat': float(h.latitude),
            'lng': float(h.longitude),
            'govt': h.is_government,
        }
        for h in hospitals
    ]
    recent_sos = []
    if request.user.is_authenticated:
        recent_sos = list(SafetyAlert.objects.filter(user=request.user)[:5])

    helplines = [
        {'name': 'Women Helpline (TN)', 'number': '181', 'icon': 'bi-shield-fill-exclamation', 'color': 'danger'},
        {'name': 'Police Emergency', 'number': '100', 'icon': 'bi-telephone-fill', 'color': 'primary'},
        {'name': 'Ambulance / Medical', 'number': '108', 'icon': 'bi-hospital-fill', 'color': 'success'},
        {'name': 'National Emergency', 'number': '112', 'icon': 'bi-exclamation-triangle-fill', 'color': 'warning'},
        {'name': 'Childline', 'number': '1098', 'icon': 'bi-people-fill', 'color': 'info'},
    ]
    return render(request, 'buses/safety.html', {
        'profile': profile,
        'helplines': helplines,
        'hospitals': hospitals,
        'hospitals_json': json.dumps(hospitals_payload),
        'cities': sorted({h.city for h in hospitals}),
        'recent_sos': recent_sos,
    })


def trigger_sos(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'POST required'}, status=405)

    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        payload = request.POST

    lat = payload.get('lat')
    lng = payload.get('lng')
    note = (payload.get('note') or 'Emergency SOS triggered from GovBus app').strip()[:255]

    emergency_contact = ''
    if request.user.is_authenticated:
        prof = getattr(request.user, 'profile', None)
        if prof and prof.emergency_contact_phone:
            emergency_contact = f'{prof.emergency_contact_name} ({prof.emergency_contact_phone})'.strip()

    alert = SafetyAlert.objects.create(
        user=request.user if request.user.is_authenticated else None,
        emergency_contact=emergency_contact,
        latitude=Decimal(str(round(float(lat), 6))) if lat not in (None, '') else None,
        longitude=Decimal(str(round(float(lng), 6))) if lng not in (None, '') else None,
        note=note,
    )
    maps_url = f'https://maps.google.com/?q={lat},{lng}' if lat and lng else ''
    return JsonResponse({
        'ok': True,
        'alert_id': alert.id,
        'timestamp': timezone.localtime(alert.created_at).strftime('%d %b %Y %H:%M:%S'),
        'emergency_contact': emergency_contact,
        'maps_url': maps_url,
    })


def set_ui_mode(request, mode):
    if mode in ('normal', 'student', 'senior'):
        request.session['ui_mode'] = mode
        request.session.modified = True
        labels = {'normal': 'Normal Mode', 'student': 'Student Mode (25% concession highlighted)', 'senior': 'Senior Citizen Mode (large text & simple UI)'}
        messages.info(request, f'Switched to {labels[mode]}.')
    return redirect(request.META.get('HTTP_REFERER') or 'home')


def offline_mode(request):
    return render(request, 'buses/offline.html')


def offline_data_json(request):
    routes = []
    for r in Route.objects.filter(is_active=True).prefetch_related('stops'):
        routes.append({
            'id': r.id,
            'source': r.source,
            'destination': r.destination,
            'distance': float(r.distance),
            'duration': str(r.estimated_duration),
            'fare': float(r.base_fare),
            'stops': [st.stop_name for st in r.stops.all()],
        })

    favorites = []
    if request.user.is_authenticated:
        favorites = [
            f'{fr.route.source} → {fr.route.destination} (₹{fr.route.base_fare})'
            for fr in FavoriteRoute.objects.filter(user=request.user).select_related('route')
        ]

    return JsonResponse({
        'updated_at': timezone.localtime().strftime('%d %b %Y %H:%M'),
        'routes': routes,
        'favorites': favorites,
        'helplines': [
            {'name': 'Women Helpline', 'number': '181'},
            {'name': 'Police', 'number': '100'},
            {'name': 'Ambulance', 'number': '108'},
            {'name': 'National Emergency', 'number': '112'},
        ],
    })


def service_worker_js(request):
    js = r"""
const CACHE_NAME = 'govbus-offline-v1';
const PRECACHE_URLS = [
  '/',
  '/offline/',
  '/safety/',
  '/planner/',
  '/alerts/'
];

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(cache => cache.addAll(PRECACHE_URLS).catch(() => {}))
  );
  self.skipWaiting();
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', event => {
  if (event.request.method !== 'GET') return;
  event.respondWith(
    fetch(event.request)
      .then(response => {
        if (response && response.status === 200 && response.type === 'basic') {
          const clone = response.clone();
          caches.open(CACHE_NAME).then(cache => cache.put(event.request, clone));
        }
        return response;
      })
      .catch(() => caches.match(event.request).then(cached => cached || caches.match('/offline/')))
  );
});
"""
    return HttpResponse(js, content_type='application/javascript')
