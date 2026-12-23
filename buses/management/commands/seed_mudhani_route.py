from datetime import date, datetime, time, timedelta
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.utils import timezone
from buses.models import Bus, Route, BusStop, BusFare, Schedule

# Exact 11 sequential stops requested for "Mudhani to Virudhachalam"
MUDHANI_VIRUDHACHALAM_STOPS = [
    ('Mudhani', time(7, 0), time(7, 0), 11.6085, 79.3540),
    ('Viruthagirikuppam', time(7, 6), time(7, 7), 11.5960, 79.3520),
    ('P.K. Viruthagirikuppam', time(7, 11), time(7, 12), 11.5865, 79.3490),
    ('Agaram', time(7, 16), time(7, 17), 11.5760, 79.3450),
    ('Railway Gate', time(7, 21), time(7, 22), 11.5655, 79.3415),
    ('Arasakuzhi', time(7, 26), time(7, 27), 11.5550, 79.3380),
    ('Sathamangalam', time(7, 31), time(7, 32), 11.5450, 79.3350),
    ('Puthukoorapettai', time(7, 37), time(7, 38), 11.5360, 79.3325),
    ('Periyar Nagar', time(7, 42), time(7, 43), 11.5280, 79.3300),
    ('Paalakarai', time(7, 46), time(7, 47), 11.5210, 79.3285),
    ('Virudhachalam Bus Stand', time(7, 50), None, 11.5162, 79.3270),
]


class Command(BaseCommand):
    help = 'Seeds the exact 11-stop Mudhani to Virudhachalam route with bus, timings, and fares.'

    def handle(self, *args, **options):
        bus, _ = Bus.objects.get_or_create(
            bus_number='TN-31-N-3333',
            defaults={
                'bus_name': 'Mudhani Local Town Bus',
                'bus_type': 'Ordinary',
                'total_seats': 50,
                'registration_number': 'TN-31-N-3333',
                'is_active': True,
            },
        )

        route, created = Route.objects.get_or_create(
            route_name='Mudhani to Virudhachalam',
            defaults={
                'source': 'Mudhani',
                'destination': 'Virudhachalam Bus Stand',
                'distance': Decimal('22.50'),
                'estimated_duration': timedelta(minutes=50),
                'base_fare': Decimal('20.00'),
                'is_active': True,
            },
        )
        if not created:
            route.source = 'Mudhani'
            route.destination = 'Virudhachalam Bus Stand'
            route.distance = Decimal('22.50')
            route.estimated_duration = timedelta(minutes=50)
            route.base_fare = Decimal('20.00')
            route.is_active = True
            route.save()

        # Replace stops in exact required sequence 1..11
        route.stops.all().delete()
        for seq, (name, arr, dep, lat, lng) in enumerate(MUDHANI_VIRUDHACHALAM_STOPS, start=1):
            BusStop.objects.create(
                route=route,
                stop_name=name,
                stop_order=seq,
                arrival_time=arr if seq > 1 else None,
                departure_time=dep,
                latitude=Decimal(str(lat)),
                longitude=Decimal(str(lng)),
            )

        # Seed stage-based fare details (demo data)
        route.fares.all().delete()
        fare_rows = [
            ('Ordinary', 'Mudhani', 'Agaram', '10.00', 'Demo stage fare'),
            ('Ordinary', 'Mudhani', 'Sathamangalam', '15.00', 'Demo stage fare'),
            ('Ordinary', 'Mudhani', 'Virudhachalam Bus Stand', '20.00', 'Full route fare'),
            ('Ordinary', 'Agaram', 'Paalakarai', '12.00', 'Intermediate stage fare'),
            ('Ordinary', 'Puthukoorapettai', 'Virudhachalam Bus Stand', '8.00', 'Short stage fare'),
        ]
        for btype, f_stop, t_stop, amt, note in fare_rows:
            BusFare.objects.create(
                route=route,
                bus_type=btype,
                from_stop=f_stop,
                to_stop=t_stop,
                fare_amount=Decimal(amt),
                notes=note,
            )

        # Seed 7-day schedules
        today = timezone.localdate()
        created_sched = 0
        for d in range(7):
            td = today + timedelta(days=d)
            for dep_t in [time(7, 0), time(9, 30), time(13, 15), time(17, 45)]:
                arr_dt = datetime.combine(td, dep_t) + route.estimated_duration
                _, is_new = Schedule.objects.get_or_create(
                    bus=bus,
                    travel_date=td,
                    departure_time=dep_t,
                    defaults={
                        'route': route,
                        'arrival_time': arr_dt.time(),
                        'available_seats': bus.total_seats,
                        'fare': route.base_fare,
                        'status': 'ON_TIME',
                        'delay_minutes': 0,
                        'crowding_status': ('EMPTY', 'MODERATE', 'CROWDED')[d % 3],
                        'is_active': True,
                    },
                )
                created_sched += int(is_new)

        self.stdout.write(self.style.SUCCESS(
            f'Seeded "{route.route_name}" with {route.stops.count()} exact sequential stops, '
            f'{route.fares.count()} fare stages, and {created_sched} new schedules!'
        ))
