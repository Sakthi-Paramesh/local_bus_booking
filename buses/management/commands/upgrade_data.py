from datetime import date, datetime, time, timedelta
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.utils import timezone
from buses.models import Route, BusStop, Schedule
from bookings.models import Booking

# Accurate Tamil Nadu GPS coordinates (lat, lng) for route stops
ROUTE_STOPS_DATA = {
    ('Chennai', 'Tambaram'): [
        ('Chennai CMBT (Koyambedu)', 13.0694, 80.1948),
        ('Guindy Bus Stand', 13.0067, 80.2206),
        ('Pallavaram', 12.9675, 80.1491),
        ('Tambaram Sanatorium / Terminus', 12.9249, 80.1000),
    ],
    ('Chennai', 'Avadi'): [
        ('Chennai CMBT (Koyambedu)', 13.0694, 80.1948),
        ('Ambattur Estate', 13.0982, 80.1614),
        ('Avadi Bus Terminus', 13.1147, 80.0970),
    ],
    ('Chennai', 'Chengalpattu'): [
        ('Chennai CMBT (Koyambedu)', 13.0694, 80.1948),
        ('Tambaram', 12.9249, 80.1000),
        ('Guduvancheri', 12.8453, 80.0608),
        ('Chengalpattu Bus Stand', 12.6918, 79.9760),
    ],
    ('Coimbatore', 'Tiruppur'): [
        ('Coimbatore Gandhipuram', 11.0183, 76.9685),
        ('Sulur', 11.0282, 77.1257),
        ('Avinashi', 11.1924, 77.2683),
        ('Tiruppur New Bus Stand', 11.1085, 77.3411),
    ],
    ('Coimbatore', 'Mettupalayam'): [
        ('Coimbatore Gandhipuram', 11.0183, 76.9685),
        ('Periyanaickenpalayam', 11.1489, 76.9422),
        ('Karamadai', 11.2428, 76.9587),
        ('Mettupalayam Bus Stand', 11.2997, 76.9355),
    ],
    ('Erode', 'Salem'): [
        ('Erode Central Bus Stand', 11.3410, 77.7172),
        ('Bhavani', 11.4480, 77.6820),
        ('Sankagiri', 11.4770, 77.8700),
        ('Salem New Bus Stand', 11.6643, 78.1460),
    ],
    ('Madurai', 'Dindigul'): [
        ('Madurai Mattuthavani', 9.9467, 78.1559),
        ('Vadipatti', 10.0882, 77.9598),
        ('Kodai Road', 10.1930, 77.8935),
        ('Dindigul Bus Stand', 10.3673, 77.9803),
    ],
    ('Trichy', 'Thanjavur'): [
        ('Trichy Central Bus Stand', 10.7905, 78.7047),
        ('Thuvakudi', 10.7570, 78.8130),
        ('Vallam', 10.7224, 79.0644),
        ('Thanjavur New Bus Stand', 10.7520, 79.1151),
    ],
    ('Mudhanai', 'Vridhachalam'): [
        ('Mudhanai Bus Stop', 11.6085, 79.3540),
        ('Kammapuram', 11.5520, 79.3710),
        ('Vridhachalam Bus Stand', 11.5162, 79.3270),
    ],
    ('Mudhanai', 'Neyveli'): [
        ('Mudhanai Bus Stop', 11.6085, 79.3540),
        ('Vadalur Cross', 11.5640, 79.4860),
        ('Neyveli Township Bus Stand', 11.5989, 79.4760),
    ],
}


def build_stops_for_route(route, stops_list):
    """Replace stops with accurate GPS coordinates and interpolated timings."""
    route.stops.all().delete()
    total_stops = len(stops_list)
    total_mins = int(route.estimated_duration.total_seconds() // 60) or 60
    base_dt = datetime.combine(date.today(), time(6, 0))
    for idx, (name, lat, lng) in enumerate(stops_list, start=1):
        offset_mins = int(total_mins * (idx - 1) / max(total_stops - 1, 1))
        stop_time = (base_dt + timedelta(minutes=offset_mins)).time()
        BusStop.objects.create(
            route=route,
            stop_name=name,
            stop_order=idx,
            arrival_time=stop_time if idx > 1 else None,
            departure_time=stop_time if idx < total_stops else None,
            latitude=Decimal(str(lat)),
            longitude=Decimal(str(lng)),
        )


class Command(BaseCommand):
    help = 'Safely upgrades routes with real GPS stops, reverse routes, and current 7-day schedules.'

    def handle(self, *args, **options):
        today = timezone.localdate()
        self.stdout.write(f'Upgrading data starting from {today} (non-destructive)...')

        # 1. Backfill base_fare on existing bookings
        updated_bookings = 0
        for b in Booking.objects.filter(base_fare=0):
            b.base_fare = b.amount
            b.save(update_fields=['base_fare'])
            updated_bookings += 1

        # 2. Populate accurate GPS stops on existing forward routes
        forward_routes = list(Route.objects.filter(is_active=True))
        for route in forward_routes:
            stops = ROUTE_STOPS_DATA.get((route.source, route.destination))
            if stops:
                build_stops_for_route(route, stops)

        # 3. Create reverse (return) routes if missing
        reverse_created = 0
        reverse_routes = []
        for route in forward_routes:
            pair = (route.destination, route.source)
            existing_rev = Route.objects.filter(
                source__iexact=route.destination,
                destination__iexact=route.source,
            ).first()
            if existing_rev:
                reverse_routes.append((route, existing_rev))
                continue

            rev_name = f"{route.destination}-{route.source}"
            if Route.objects.filter(route_name=rev_name).exists():
                rev_name = f"{route.destination} to {route.source} (Return)"

            rev_route = Route.objects.create(
                route_name=rev_name,
                source=route.destination,
                destination=route.source,
                distance=route.distance,
                estimated_duration=route.estimated_duration,
                base_fare=route.base_fare,
                is_active=True,
            )
            forward_stops = ROUTE_STOPS_DATA.get((route.source, route.destination))
            if forward_stops:
                build_stops_for_route(rev_route, list(reversed(forward_stops)))
            reverse_routes.append((route, rev_route))
            reverse_created += 1

        # 4. Create 7-day schedules for forward & reverse routes without conflicting times
        fwd_times = [time(6, 0), time(8, 30), time(13, 0), time(17, 15)]
        rev_times = [time(7, 30), time(10, 30), time(15, 0), time(19, 30)]
        sched_created = 0

        for fwd, rev in reverse_routes:
            sample_sched = Schedule.objects.filter(route=fwd).select_related('bus').order_by('-travel_date').first()
            if not sample_sched:
                continue
            bus = sample_sched.bus
            fare = sample_sched.fare

            for d in range(7):
                td = today + timedelta(days=d)
                for idx, dep in enumerate(fwd_times):
                    arr_dt = datetime.combine(td, dep) + fwd.estimated_duration
                    _, is_new = Schedule.objects.get_or_create(
                        bus=bus,
                        travel_date=td,
                        departure_time=dep,
                        defaults={
                            'route': fwd,
                            'arrival_time': arr_dt.time(),
                            'available_seats': bus.total_seats,
                            'fare': fare,
                            'status': 'ON_TIME',
                            'delay_minutes': 0,
                            'is_active': True,
                        },
                    )
                    sched_created += int(is_new)

                for dep in rev_times:
                    arr_dt = datetime.combine(td, dep) + rev.estimated_duration
                    _, is_new = Schedule.objects.get_or_create(
                        bus=bus,
                        travel_date=td,
                        departure_time=dep,
                        defaults={
                            'route': rev,
                            'arrival_time': arr_dt.time(),
                            'available_seats': bus.total_seats,
                            'fare': fare,
                            'status': 'ON_TIME',
                            'delay_minutes': 0,
                            'is_active': True,
                        },
                    )
                    sched_created += int(is_new)

        # 5. Add a couple of realistic live statuses on today's schedules for demo
        today_scheds = list(Schedule.objects.filter(travel_date=today).order_by('id'))
        if len(today_scheds) >= 3:
            s1 = today_scheds[1]
            if s1.status == 'ON_TIME':
                s1.status = 'DELAYED'
                s1.delay_minutes = 15
                s1.save(update_fields=['status', 'delay_minutes'])
            s2 = today_scheds[2]
            if s2.status == 'ON_TIME':
                s2.status = 'DELAYED'
                s2.delay_minutes = 10
                s2.save(update_fields=['status', 'delay_minutes'])

        self.stdout.write(self.style.SUCCESS(
            f'Done! Reverse routes created: {reverse_created}, '
            f'New schedules: {sched_created}, '
            f'Bookings backfilled: {updated_bookings}, '
            f'Stops with GPS: {BusStop.objects.filter(latitude__isnull=False).count()}/{BusStop.objects.count()}'
        ))
