from datetime import date, datetime, time, timedelta
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.utils import timezone
from buses.models import Bus, Route, BusStop, Schedule, NearbyHospital, ServiceAlert

HOSPITALS_DATA = [
    ('Rajiv Gandhi Govt General Hospital', 'Chennai', 'Poonamallee High Rd, Park Town', '044-25305000', 13.0816, 80.2768),
    ('Govt Chromepet / Tambaram Hospital', 'Tambaram', 'GST Road, Chromepet', '044-22382828', 12.9516, 80.1462),
    ('Govt Hospital Avadi', 'Avadi', 'Avadi High Rd, Chennai', '108', 13.1149, 80.1021),
    ('Chengalpattu Govt Medical College Hospital', 'Chengalpattu', 'GST Road, Chengalpattu', '044-27431222', 12.6775, 79.9830),
    ('Coimbatore Medical College Hospital (CMCH)', 'Coimbatore', 'Trichy Rd, Coimbatore', '0422-2301393', 10.9963, 76.9686),
    ('Tiruppur Govt Medical College Hospital', 'Tiruppur', 'Dharapuram Rd, Tiruppur', '0421-2201440', 11.0970, 77.3446),
    ('Mettupalayam Govt Hospital', 'Mettupalayam', 'Ooty Main Rd, Mettupalayam', '108', 11.2981, 76.9390),
    ('Erode Govt Headquarters Hospital', 'Erode', 'EVN Road, Erode', '0424-2258525', 11.3422, 77.7282),
    ('Mohan Kumaramangalam Govt Medical College', 'Salem', 'Steel Plant Rd, Salem', '0427-2383313', 11.6537, 78.1518),
    ('Govt Rajaji Hospital', 'Madurai', 'Panagal Rd, Alwarpuram', '0452-2532535', 9.9278, 78.1363),
    ('Dindigul Govt Medical College Hospital', 'Dindigul', 'Collectorate Rd, Dindigul', '0451-2432220', 10.3624, 77.9718),
    ('MGM Govt Hospital Trichy', 'Trichy', 'Puthur, Tiruchirappalli', '0431-2771466', 10.8115, 78.6789),
    ('Thanjavur Medical College Hospital', 'Thanjavur', 'Medical College Rd, Thanjavur', '04362-240024', 10.7615, 79.1066),
    ('Vridhachalam Govt Headquarters Hospital', 'Vridhachalam', 'Cuddalore Main Rd, Vridhachalam', '04143-260322', 11.5194, 79.3292),
    ('NLC India General Hospital', 'Neyveli', 'Block 19, Neyveli Township', '04142-252360', 11.6134, 79.4865),
    ('Mudhanai Primary Health Centre (PHC)', 'Mudhanai', 'Main Road, Mudhanai', '108', 11.6095, 79.3575),
]

# Transfer connector routes so Smart Journey Planner can show multi-hop & alternative paths
CONNECTOR_ROUTES = [
    {
        'name': 'Tambaram-Chengalpattu', 'src': 'Tambaram', 'dest': 'Chengalpattu',
        'dist': 32, 'dur_mins': 55, 'fare': 35,
        'stops': [('Tambaram Terminus', 12.9249, 80.1000), ('Guduvancheri', 12.8453, 80.0608), ('Chengalpattu Bus Stand', 12.6918, 79.9760)],
    },
    {
        'name': 'Neyveli-Vridhachalam', 'src': 'Neyveli', 'dest': 'Vridhachalam',
        'dist': 26, 'dur_mins': 45, 'fare': 25,
        'stops': [('Neyveli Township', 11.5989, 79.4760), ('Vadalur', 11.5515, 79.5460), ('Vridhachalam Bus Stand', 11.5162, 79.3270)],
    },
    {
        'name': 'Vridhachalam-Neyveli', 'src': 'Vridhachalam', 'dest': 'Neyveli',
        'dist': 26, 'dur_mins': 45, 'fare': 25,
        'stops': [('Vridhachalam Bus Stand', 11.5162, 79.3270), ('Vadalur', 11.5515, 79.5460), ('Neyveli Township', 11.5989, 79.4760)],
    },
    {
        'name': 'Chennai-Trichy', 'src': 'Chennai', 'dest': 'Trichy',
        'dist': 330, 'dur_mins': 330, 'fare': 320,
        'stops': [('Chennai CMBT', 13.0694, 80.1948), ('Villupuram', 11.9401, 79.4861), ('Trichy Central', 10.7905, 78.7047)],
    },
    {
        'name': 'Trichy-Madurai', 'src': 'Trichy', 'dest': 'Madurai',
        'dist': 135, 'dur_mins': 150, 'fare': 150,
        'stops': [('Trichy Central', 10.7905, 78.7047), ('Melur', 10.0322, 78.3385), ('Madurai Mattuthavani', 9.9467, 78.1559)],
    },
    {
        'name': 'Salem-Coimbatore', 'src': 'Salem', 'dest': 'Coimbatore',
        'dist': 168, 'dur_mins': 195, 'fare': 185,
        'stops': [('Salem New Bus Stand', 11.6643, 78.1460), ('Erode Bypass', 11.3410, 77.7172), ('Coimbatore Gandhipuram', 11.0183, 76.9685)],
    },
    {
        'name': 'Erode-Coimbatore', 'src': 'Erode', 'dest': 'Coimbatore',
        'dist': 100, 'dur_mins': 125, 'fare': 110,
        'stops': [('Erode Central', 11.3410, 77.7172), ('Perundurai', 11.2756, 77.5877), ('Coimbatore Gandhipuram', 11.0183, 76.9685)],
    },
    {
        'name': 'Neyveli-Chennai', 'src': 'Neyveli', 'dest': 'Chennai',
        'dist': 210, 'dur_mins': 240, 'fare': 210,
        'stops': [('Neyveli Township', 11.5989, 79.4760), ('Panruti', 11.7745, 79.5529), ('Chennai CMBT', 13.0694, 80.1948)],
    },
]


class Command(BaseCommand):
    help = 'Seeds nearby hospitals, connector routes for smart planner, crowding statuses, and service alerts.'

    def handle(self, *args, **options):
        # 1. Seed hospitals
        h_created = 0
        for name, city, addr, phone, lat, lng in HOSPITALS_DATA:
            _, is_new = NearbyHospital.objects.get_or_create(
                name=name,
                city=city,
                defaults={
                    'address': addr,
                    'phone': phone,
                    'latitude': Decimal(str(lat)),
                    'longitude': Decimal(str(lng)),
                    'is_government': True,
                },
            )
            h_created += int(is_new)

        # 2. Seed connector routes (with stops & GPS)
        buses = list(Bus.objects.filter(is_active=True).order_by('id'))
        today = timezone.localdate()
        r_created = 0
        s_created = 0

        for idx, cr in enumerate(CONNECTOR_ROUTES):
            route = Route.objects.filter(source__iexact=cr['src'], destination__iexact=cr['dest']).first()
            if not route:
                route = Route.objects.create(
                    route_name=cr['name'],
                    source=cr['src'],
                    destination=cr['dest'],
                    distance=cr['dist'],
                    estimated_duration=timedelta(minutes=cr['dur_mins']),
                    base_fare=cr['fare'],
                    is_active=True,
                )
                r_created += 1

            if route.stops.count() == 0:
                base_dt = datetime.combine(date.today(), time(6, 0))
                total = len(cr['stops'])
                for si, (sname, lat, lng) in enumerate(cr['stops'], start=1):
                    offset = int(cr['dur_mins'] * (si - 1) / max(total - 1, 1))
                    t_val = (base_dt + timedelta(minutes=offset)).time()
                    BusStop.objects.create(
                        route=route,
                        stop_name=sname,
                        stop_order=si,
                        arrival_time=t_val if si > 1 else None,
                        departure_time=t_val if si < total else None,
                        latitude=Decimal(str(lat)),
                        longitude=Decimal(str(lng)),
                    )

            # Use a distinct bus/time slot that doesn't collide
            bus = buses[idx % len(buses)] if buses else None
            if bus:
                for d in range(7):
                    td = today + timedelta(days=d)
                    for dep in [time(6, 45), time(11, 30), time(16, 15)]:
                        arr_dt = datetime.combine(td, dep) + route.estimated_duration
                        _, is_new = Schedule.objects.get_or_create(
                            bus=bus,
                            travel_date=td,
                            departure_time=dep,
                            defaults={
                                'route': route,
                                'arrival_time': arr_dt.time(),
                                'available_seats': bus.total_seats,
                                'fare': route.base_fare,
                                'status': 'ON_TIME',
                                'delay_minutes': 0,
                                'crowding_status': ('EMPTY', 'MODERATE', 'CROWDED')[(d + idx) % 3],
                                'is_active': True,
                            },
                        )
                        s_created += int(is_new)

        # 3. Ensure varied crowding statuses on today's schedules
        today_qs = list(Schedule.objects.filter(travel_date=today).order_by('id'))
        pattern = ['EMPTY', 'MODERATE', 'CROWDED']
        for i, sch in enumerate(today_qs):
            target = pattern[i % 3]
            if sch.crowding_status != target:
                sch.crowding_status = target
                sch.save(update_fields=['crowding_status'])

        # 4. Seed demo service alerts if none exist
        a_created = 0
        if ServiceAlert.objects.count() == 0:
            chennai_route = Route.objects.filter(source='Chennai', destination='Tambaram').first()
            mudhanai_route = Route.objects.filter(source='Mudhanai', destination='Vridhachalam').first()
            ServiceAlert.objects.create(
                title='Minor Traffic Delay near Guindy Flyover',
                message='Chennai to Tambaram express buses may experience a 10–15 minute delay during peak hours.',
                severity='DELAY',
                route=chennai_route,
                is_active=True,
            )
            ServiceAlert.objects.create(
                title='Festival Special Services Active',
                message='Additional town & express trips are running on Mudhanai – Vridhachalam – Neyveli corridors.',
                severity='INFO',
                route=mudhanai_route,
                is_active=True,
            )
            a_created = 2

        self.stdout.write(self.style.SUCCESS(
            f'Smart features seeded! Hospitals added: {h_created}, '
            f'Connector routes added: {r_created}, New schedules: {s_created}, Alerts added: {a_created}'
        ))
